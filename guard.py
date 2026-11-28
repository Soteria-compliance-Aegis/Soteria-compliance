"""Per-tenant concurrency slots and rate limits for resource-heavy endpoints.

Every tenant gets its own budget, so one client running a stack of footprint
diffs or red-team scans cannot occupy the server's threadpool and starve
another client's dashboard. Two independent limits apply:

- ``max_concurrent`` caps how many of that tenant's requests may be inside the
  endpoint at once. A second request is refused immediately (429) rather than
  queued, so it cannot pile up more work behind a slow model call.
- ``per_minute`` is a token bucket that caps the request rate, with ``burst``
  allowing a short flurry before the steady rate applies.

The guard is a FastAPI dependency: it acquires when the request starts and
releases in ``finally`` even if the handler raises. State is in-process, which
matches the deployment: one server process owns one SQLite file.
"""

from __future__ import annotations

import math
import threading
import time
from dataclasses import dataclass
from typing import Iterator

from fastapi import HTTPException

import tenancy


@dataclass(frozen=True)
class Limits:
    max_concurrent: int
    per_minute: int
    burst: int = 1


class _TenantState:
    """One tenant's in-flight count and token bucket. Guarded by ``lock``."""

    __slots__ = ("running", "tokens", "updated_at", "lock")

    def __init__(self, burst: int) -> None:
        self.running = 0
        self.tokens = float(max(burst, 1))
        self.updated_at = time.monotonic()
        self.lock = threading.Lock()


class TenantThrottle:
    """Concurrency and rate limits for one endpoint kind, per tenant."""

    def __init__(self, limits: Limits, name: str = "endpoint") -> None:
        self.limits = limits
        self.name = name
        self._states: dict[str, _TenantState] = {}
        self._lock = threading.Lock()

    def _state(self, tenant: str) -> _TenantState:
        with self._lock:
            state = self._states.get(tenant)
            if state is None:
                state = _TenantState(self.limits.burst)
                self._states[tenant] = state
            return state

    def acquire(self, tenant: str | None = None) -> None:
        """Take one slot, or raise ``HTTPException(429)`` without waiting."""
        scope = tenant or tenancy.current_tenant()
        state = self._state(scope)
        with state.lock:
            now = time.monotonic()
            rate = self.limits.per_minute / 60.0
            state.tokens = min(
                float(max(self.limits.burst, 1)),
                state.tokens + (now - state.updated_at) * rate,
            )
            state.updated_at = now

            if state.running >= self.limits.max_concurrent:
                raise self._too_many(
                    "Another request of this kind is already running for this tenant.",
                    retry_after=1,
                )
            if state.tokens < 1.0:
                wait = math.ceil((1.0 - state.tokens) / rate) if rate > 0 else 60
                raise self._too_many(
                    "Too many requests of this kind for this tenant. Retry shortly.",
                    retry_after=max(wait, 1),
                )

            state.tokens -= 1.0
            state.running += 1

    def release(self, tenant: str | None = None) -> None:
        state = self._state(tenant or tenancy.current_tenant())
        with state.lock:
            state.running = max(0, state.running - 1)

    def _too_many(self, detail: str, *, retry_after: int) -> HTTPException:
        return HTTPException(
            429,
            f"{detail} ({self.name})",
            headers={"Retry-After": str(retry_after)},
        )


# One budget per resource-heavy endpoint. Reads, the dashboard and the health
# probe are deliberately unguarded: they are cheap and must stay responsive
# even while a tenant's audit is running.
THROTTLES: dict[str, TenantThrottle] = {
    "diff": TenantThrottle(Limits(max_concurrent=1, per_minute=10, burst=2), "footprint audit"),
    "redteam": TenantThrottle(Limits(max_concurrent=1, per_minute=6, burst=1), "red-team scan"),
    "brief": TenantThrottle(Limits(max_concurrent=2, per_minute=20, burst=3), "mini-audit"),
    "fetch": TenantThrottle(Limits(max_concurrent=2, per_minute=30, burst=5), "source fetch"),
    "sweep": TenantThrottle(Limits(max_concurrent=1, per_minute=4, burst=1), "monitoring sweep"),
}


def guard(kind: str):
    """A FastAPI dependency holding one ``kind`` slot for the request's tenant.

    The throttle is resolved on every request rather than captured at import,
    so a test (or an operator tuning a limit) can swap the entry in
    ``THROTTLES`` and have it take effect immediately.
    """

    def dependency() -> Iterator[None]:
        throttle = THROTTLES[kind]
        throttle.acquire()
        try:
            yield
        finally:
            throttle.release()

    dependency.__name__ = f"guard_{kind}"
    return dependency
