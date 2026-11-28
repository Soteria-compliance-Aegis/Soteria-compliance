"""Structured JSON logging for the API, background workers and security events.

Every line the server writes is one JSON object, so a log shipper (Vector,
Loki, CloudWatch) can index it without a regex parser. The fields the
production runbook depends on are always present on request and security
events:

- ``timestamp`` — UTC, ISO-8601 with milliseconds;
- ``level`` — ``debug``/``info``/``warning``/``error``;
- ``event`` — a stable name such as ``http_request`` or ``webhook_blocked``;
- ``tenant_id`` — the key-derived tenant (``anonymous`` before auth resolves);
- ``endpoint`` — the request path or job name;
- ``status_code`` — the HTTP status, or the status the event corresponds to.

``emit`` writes to stdout through the standard ``logging`` module. Tests can
call :func:`set_sink` to capture records instead, which keeps assertions
independent of log formatting and of the live stdout stream.

The module has no imports from the rest of Aegis on purpose: every engine
module can log without creating an import cycle.
"""

from __future__ import annotations

import json
import logging
import os
import sys
from datetime import datetime, timezone
from typing import Any, Callable

LOGGER_NAME = "aegis"
DEFAULT_LEVEL = "info"

_LEVELS: dict[str, int] = {
    "debug": logging.DEBUG,
    "info": logging.INFO,
    "warning": logging.WARNING,
    "error": logging.ERROR,
}

# Set by tests (and by anything that wants to redirect the stream). When it is
# None, records go through the ``aegis`` logger to stdout.
_sink: Callable[[dict[str, Any]], None] | None = None
_handler_ready = False


def set_sink(sink: Callable[[dict[str, Any]], None] | None) -> None:
    """Capture records in ``sink`` instead of writing them to stdout.

    Pass ``None`` to restore normal logging. Callers own resetting it.
    """
    global _sink
    _sink = sink


def _log_level() -> int:
    name = (os.getenv("AEGIS_LOG_LEVEL") or DEFAULT_LEVEL).strip().lower()
    return _LEVELS.get(name, logging.INFO)


def _ensure_handler() -> logging.Logger:
    """Install one stdout handler, never a second on reload or re-import."""
    global _handler_ready
    logger = logging.getLogger(LOGGER_NAME)
    if not _handler_ready:
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(logging.Formatter("%(message)s"))
        logger.handlers = [handler]
        logger.propagate = False
        _handler_ready = True
    logger.setLevel(_log_level())
    return logger


def _timestamp() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def emit(
    event: str,
    *,
    level: str = "info",
    tenant_id: str | None = None,
    endpoint: str | None = None,
    status_code: int | None = None,
    **fields: Any,
) -> dict[str, Any]:
    """Write one structured record and return it (handy in tests).

    ``None`` optional fields are omitted so an engine warning does not carry
    empty keys; request and security events always pass real values.
    """
    normalized_level = level if level in _LEVELS else "info"
    record: dict[str, Any] = {
        "timestamp": _timestamp(),
        "level": normalized_level,
        "event": event,
    }
    if tenant_id is not None:
        record["tenant_id"] = tenant_id
    if endpoint is not None:
        record["endpoint"] = endpoint
    if status_code is not None:
        record["status_code"] = status_code
    for key, value in fields.items():
        if value is not None:
            record[key] = value

    if _sink is not None:
        _sink(record)
        return record

    logger = _ensure_handler()
    logger.log(
        _LEVELS[normalized_level],
        json.dumps(record, ensure_ascii=False, default=str),
    )
    return record


def request(
    *,
    endpoint: str,
    method: str,
    status_code: int,
    tenant_id: str,
    duration_ms: float,
    client: str | None = None,
    request_id: str | None = None,
) -> dict[str, Any]:
    """One API request, with the fields the access-log dashboard expects."""
    return emit(
        "http_request",
        endpoint=endpoint,
        tenant_id=tenant_id,
        status_code=status_code,
        method=method,
        duration_ms=round(duration_ms, 1),
        client=client,
        request_id=request_id,
    )


def security(
    event: str,
    *,
    endpoint: str,
    status_code: int,
    tenant_id: str | None = None,
    level: str = "warning",
    **fields: Any,
) -> dict[str, Any]:
    """A refused or suspicious action: bad key, blocked webhook, SSRF attempt."""
    return emit(
        event,
        level=level,
        endpoint=endpoint,
        status_code=status_code,
        tenant_id=tenant_id or "anonymous",
        **fields,
    )
