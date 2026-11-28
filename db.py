"""Shared SQLite connection setup for the API and the monitoring worker.

Both modules open their own long-lived connection, so both must apply the same
pragmas:

- ``journal_mode=WAL`` lets readers continue while a writer commits, which is
  what keeps the SWE sweep, a document upload and a dashboard poll from
  blocking each other.
- ``busy_timeout`` makes a writer wait for the lock instead of failing at once
  with "database is locked". Background sweeps and tenant requests can overlap
  for several seconds while an audit call is in flight.
- ``synchronous=NORMAL`` is the safe companion to WAL: durable across process
  crashes, and far cheaper than the default ``FULL`` on every commit.

The connection is opened with ``check_same_thread=False`` because each module
guards it with its own lock and uses it from FastAPI's threadpool.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

BUSY_TIMEOUT_MS = 5000
CONNECT_TIMEOUT_SECONDS = 30.0


def connect(
    path: str | Path,
    *,
    foreign_keys: bool = False,
    timeout: float = CONNECT_TIMEOUT_SECONDS,
) -> sqlite3.Connection:
    """Open a WAL-mode connection with a busy timeout already applied."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target), check_same_thread=False, timeout=timeout)
    conn.row_factory = sqlite3.Row
    # Applied before any schema work so migration DDL also waits, not fails.
    conn.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = NORMAL")
    if foreign_keys:
        conn.execute("PRAGMA foreign_keys = ON")
    return conn


def journal_mode(conn: sqlite3.Connection) -> str:
    """The connection's current journal mode, lower-case (``wal`` when healthy)."""
    row = conn.execute("PRAGMA journal_mode").fetchone()
    return str(row[0] if row else "").lower()


def busy_timeout(conn: sqlite3.Connection) -> int:
    """The lock wait in milliseconds, as SQLite reports it."""
    row = conn.execute("PRAGMA busy_timeout").fetchone()
    return int(row[0] if row else 0)
