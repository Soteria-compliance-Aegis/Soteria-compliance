"""Tenant identity for the API, derived from the presented API key.

One deployment can serve several clients: each client gets its own key in
``AEGIS_API_KEY`` (comma-separated), and the key's hash becomes the tenant id
written on every row. Rows created before tenancy existed carry ``local-dev``,
which is also the tenant used when no key is configured in local development.

The current tenant lives in a context variable set by the request middleware,
so the query helpers stay readable while every read, update and delete is
scoped by ownership rather than by anything the client supplied.
"""

from __future__ import annotations

import contextlib
import contextvars
import hashlib
from typing import Iterator

LOCAL_TENANT = "local-dev"

_current: contextvars.ContextVar[str] = contextvars.ContextVar(
    "aegis_tenant", default=LOCAL_TENANT
)


def tenant_for_key(key: str) -> str:
    """A stable tenant id for one API key, with no way back to the key itself."""
    cleaned = (key or "").strip()
    if not cleaned:
        return LOCAL_TENANT
    return hashlib.sha256(cleaned.encode("utf-8")).hexdigest()[:16]


def current_tenant() -> str:
    """The tenant serving this request (``local-dev`` outside one)."""
    return _current.get()


def set_tenant(tenant: str) -> contextvars.Token[str]:
    return _current.set(tenant or LOCAL_TENANT)


def reset_tenant(token: contextvars.Token[str]) -> None:
    _current.reset(token)


@contextlib.contextmanager
def tenant_scope(tenant: str) -> Iterator[str]:
    """Run a block as ``tenant`` and always restore the previous context.

    Background audits and sweeps run on a thread with no request context, so
    they enter this explicitly; nothing can inherit a stale tenant from the
    thread that queued the work.
    """
    handle = set_tenant(tenant)
    try:
        yield tenant or LOCAL_TENANT
    finally:
        reset_tenant(handle)
