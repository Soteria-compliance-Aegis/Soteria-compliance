"""Phase 2 hardening: SQLite contention, background tenant scope and throttles.

Everything here runs offline against throwaway databases. Background audits are
stubbed, and target pages are stubbed at ``monitoring._fetch_target_text``, so
no Groq key or network access is needed.
"""

import os
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

os.environ.setdefault(
    "AEGIS_DB", str(Path(tempfile.mkdtemp(prefix="aegis-concurrency-tests-")) / "aegis.db")
)

import pytest  # noqa: E402
from fastapi import HTTPException  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import auditor  # noqa: E402
import db  # noqa: E402
import diff_engine  # noqa: E402
import guard  # noqa: E402
import monitoring  # noqa: E402
import server  # noqa: E402
import tenancy  # noqa: E402

TENANT_A = "tenant-a"
TENANT_B = "tenant-b"
TENANT_A_HEADERS = {"Authorization": "Bearer key-tenant-a"}
TENANT_B_HEADERS = {"Authorization": "Bearer key-tenant-b"}


@pytest.fixture()
def client(tmp_path, monkeypatch):
    """A TestClient over a throwaway database, restored afterwards."""
    original_path = server.DB_PATH
    with server._lock:
        original_conn = server._conn
        server._conn = None
    server.DB_PATH = tmp_path / "concurrency.db"
    monkeypatch.setenv("AEGIS_ENV", "dev")
    monkeypatch.setenv("AEGIS_API_KEY", "key-tenant-a,key-tenant-b")
    try:
        yield TestClient(server.app)
    finally:
        with server._lock:
            if server._conn is not None:
                server._conn.close()
            server._conn = original_conn
        server.DB_PATH = original_path


@pytest.fixture()
def monitoring_db(tmp_path):
    """Point the monitoring module at its own database, then restore it."""
    with monitoring._lock:
        original_path = monitoring.DB_PATH
        original_conn = monitoring._conn
        monitoring._conn = None
    monitoring.configure_db(tmp_path / "monitoring.db")
    try:
        yield monitoring.DB_PATH
    finally:
        with monitoring._lock:
            if monitoring._conn is not None:
                monitoring._conn.close()
                monitoring._conn = None
        monitoring.DB_PATH = original_path
        monitoring._conn = original_conn


def _insert_document(tenant: str, document_id: str) -> None:
    with server._lock:
        server._db().execute(
            "INSERT INTO documents (id, tenant_id, name, file_type, size_bytes, chars,"
            " created_at, status, source, text) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                document_id,
                tenant,
                "policy.txt",
                "txt",
                512,
                200,
                server._now(),
                "queued",
                "policy.txt (upload)",
                "We collect account data to run the service. " * 10,
            ),
        )
        server._db().commit()


# --------------------------------------------------------------------------- #
# WAL mode and lock waiting
# --------------------------------------------------------------------------- #


def test_api_connection_uses_wal_and_busy_timeout(client):
    with server._lock:
        conn = server._db()
        assert db.journal_mode(conn) == "wal"
        assert db.busy_timeout(conn) == db.BUSY_TIMEOUT_MS


def test_monitoring_connection_uses_wal_and_busy_timeout(monitoring_db):
    with monitoring._lock:
        conn = monitoring._db()
        assert db.journal_mode(conn) == "wal"
        assert db.busy_timeout(conn) == db.BUSY_TIMEOUT_MS


def test_wal_survives_a_second_process_connection(client):
    """A second connection can write while the API connection is open."""
    with server._lock:
        server._db()  # create schema and switch the file to WAL
    other = db.connect(server.DB_PATH)
    try:
        other.execute(
            "INSERT INTO documents (id, tenant_id, name, file_type, size_bytes, chars,"
            " created_at, status, source, text) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                "external-write",
                "external",
                "policy.txt",
                "txt",
                1,
                1,
                server._now(),
                "queued",
                "policy.txt",
                "text",
            ),
        )
        other.commit()
        assert other.execute(
            "SELECT COUNT(*) FROM documents WHERE id = 'external-write'"
        ).fetchone()[0] == 1
        assert db.journal_mode(other) == "wal"
    finally:
        other.close()


# --------------------------------------------------------------------------- #
# Concurrent multi-tenant writes
# --------------------------------------------------------------------------- #


def test_concurrent_multi_tenant_writes_keep_rows_separate(client):
    tenants = [TENANT_A, TENANT_B, "tenant-c", "tenant-d"]
    writes_per_worker = 15
    workers_per_tenant = 2

    def worker(tenant: str, worker_id: int) -> None:
        with tenancy.tenant_scope(tenant):
            for index in range(writes_per_worker):
                _insert_document(tenant, f"{tenant}-{worker_id}-{index}")
            # Every read inside this thread's scope sees only this tenant.
            seen = {row["tenant_id"] for row in server._rows()}
            assert seen == {tenant}

    tasks = [(tenant, worker_id) for tenant in tenants for worker_id in range(workers_per_tenant)]
    with ThreadPoolExecutor(max_workers=len(tasks)) as pool:
        futures = [pool.submit(worker, tenant, worker_id) for tenant, worker_id in tasks]
        for future in futures:
            future.result()  # re-raises a locked-database error, if any

    with server._lock:
        totals = dict(
            server._db()
            .execute("SELECT tenant_id, COUNT(*) FROM documents GROUP BY tenant_id")
            .fetchall()
        )
    expected = writes_per_worker * workers_per_tenant
    assert totals == {tenant: expected for tenant in tenants}
    assert tenancy.current_tenant() == tenancy.LOCAL_TENANT


def test_a_writer_waits_instead_of_failing_while_another_holds_a_transaction(client):
    """The busy timeout turns lock contention into a wait, not an exception."""
    with server._lock:
        server._db()
    first = db.connect(server.DB_PATH)
    second = db.connect(server.DB_PATH)
    try:
        first.execute("BEGIN IMMEDIATE")
        first.execute(
            "INSERT INTO documents (id, tenant_id, name, file_type, size_bytes, chars,"
            " created_at, status, source, text) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            ("holding", "external", "policy.txt", "txt", 1, 1, server._now(), "queued", "s", "t"),
        )

        def release_soon() -> None:
            time.sleep(0.3)
            first.commit()

        releaser = threading.Thread(target=release_soon)
        releaser.start()
        started = time.monotonic()
        second.execute(
            "INSERT INTO documents (id, tenant_id, name, file_type, size_bytes, chars,"
            " created_at, status, source, text) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            ("waited", "external", "policy.txt", "txt", 1, 1, server._now(), "queued", "s", "t"),
        )
        second.commit()
        elapsed = time.monotonic() - started
        releaser.join()

        assert elapsed >= 0.2  # it actually waited for the first writer
        assert second.execute(
            "SELECT COUNT(*) FROM documents WHERE id IN ('holding', 'waited')"
        ).fetchone()[0] == 2
    finally:
        first.close()
        second.close()


# --------------------------------------------------------------------------- #
# Background work stays inside its tenant
# --------------------------------------------------------------------------- #


def test_background_audit_writes_to_its_tenant_and_restores_context(client, monkeypatch):
    monkeypatch.setattr(auditor, "audit_document", lambda text, source: [])
    _insert_document(TENANT_A, "doc-a")
    _insert_document(TENANT_B, "doc-b")

    # No request context: the thread starts as local-dev, as a queued task does.
    assert tenancy.current_tenant() == tenancy.LOCAL_TENANT
    server._run_audit("doc-a", "policy text", "policy.txt (upload)", TENANT_A)

    with server._lock:
        rows = {
            row["id"]: row["status"]
            for row in server._db().execute("SELECT id, status FROM documents").fetchall()
        }
    assert rows == {"doc-a": "ready", "doc-b": "queued"}
    assert tenancy.current_tenant() == tenancy.LOCAL_TENANT

    # And the audit cannot reach a row owned by another tenant.
    server._run_audit("doc-b", "policy text", "policy.txt (upload)", TENANT_A)
    with server._lock:
        status = server._db().execute(
            "SELECT status FROM documents WHERE id = 'doc-b'"
        ).fetchone()[0]
    assert status == "queued"


def test_sweep_runs_only_for_its_tenant(monitoring_db, monkeypatch):
    target_a = monitoring.create_target(
        client_name="Alpha", url="https://1.1.1.1/privacy", tenant_id=TENANT_A
    )
    target_b = monitoring.create_target(
        client_name="Beta", url="https://1.1.1.2/privacy", tenant_id=TENANT_B
    )
    monkeypatch.setattr(
        monitoring, "_fetch_target_text", lambda url, label: f"page for {url}"
    )

    def fake_audit(text: str, source: str):
        return [{"status": "Pass", "severity": "Low", "remediation_plan": {}}], None

    digest = monitoring.sweep_all(audit=fake_audit, notify=False, tenant_id=TENANT_A)
    assert digest["targetsChecked"] == 1

    assert monitoring.get_target(target_a["id"], TENANT_A)["lastCheckedAt"] is not None
    assert monitoring.get_target(target_b["id"], TENANT_B)["lastCheckedAt"] is None
    assert len(monitoring.history(tenant_id=TENANT_A)) == 1
    assert monitoring.history(tenant_id=TENANT_B) == []


def test_sweep_job_thread_isolates_documents_by_tenant(client, monitoring_db, monkeypatch):
    """The async sweep job persists audited pages with the queued tenant."""
    monkeypatch.setattr(
        monitoring, "_fetch_target_text", lambda url, label: "A page about data handling."
    )
    target_a = monitoring.create_target(
        client_name="Alpha", url="https://1.1.1.1/privacy", tenant_id=TENANT_A
    )
    target_b = monitoring.create_target(
        client_name="Beta", url="https://1.1.1.2/privacy", tenant_id=TENANT_B
    )
    monkeypatch.setattr(auditor, "audit_document", lambda text, source: [])

    server._execute_sweep_job("job-a", TENANT_A)

    with server._lock:
        by_tenant = dict(
            server._db()
            .execute("SELECT tenant_id, COUNT(*) FROM documents GROUP BY tenant_id")
            .fetchall()
        )
    assert by_tenant == {TENANT_A: 1}

    # The other tenant's target was not fetched or marked by this job.
    assert monitoring.get_target(target_b["id"], TENANT_B)["lastCheckedAt"] is None
    assert monitoring.get_target(target_a["id"], TENANT_A)["lastCheckedAt"] is not None
    assert tenancy.current_tenant() == tenancy.LOCAL_TENANT


# --------------------------------------------------------------------------- #
# Per-tenant throttles
# --------------------------------------------------------------------------- #


def test_tenant_throttle_refuses_a_second_concurrent_slot():
    throttle = guard.TenantThrottle(guard.Limits(max_concurrent=1, per_minute=60, burst=5), "test")
    throttle.acquire(TENANT_A)
    with pytest.raises(HTTPException) as caught:
        throttle.acquire(TENANT_A)
    assert caught.value.status_code == 429
    assert caught.value.headers["Retry-After"] == "1"

    throttle.release(TENANT_A)
    throttle.acquire(TENANT_A)  # the slot is free again
    throttle.release(TENANT_A)


def test_tenant_throttle_rate_limit_is_per_tenant():
    throttle = guard.TenantThrottle(guard.Limits(max_concurrent=2, per_minute=1, burst=1), "test")
    throttle.acquire(TENANT_A)
    throttle.release(TENANT_A)
    with pytest.raises(HTTPException) as caught:
        throttle.acquire(TENANT_A)
    assert caught.value.status_code == 429
    assert int(caught.value.headers["Retry-After"]) >= 1

    # A different tenant has its own bucket, so it is unaffected.
    throttle.acquire(TENANT_B)
    throttle.release(TENANT_B)


def test_heavy_endpoint_returns_429_per_tenant(client, monkeypatch):
    """The diff route is wired to the guard, and one tenant cannot spend another's budget."""
    monkeypatch.setitem(
        guard.THROTTLES,
        "diff",
        guard.TenantThrottle(guard.Limits(max_concurrent=1, per_minute=1, burst=1), "test diff"),
    )
    monkeypatch.setattr(
        diff_engine,
        "generate_diff",
        lambda *args, **kwargs: {"summary": "stub", "counts": {"critical": 0, "high": 0}},
    )
    payload = {
        "company": "Alpha",
        "claims": "We are 100% unbiased and fully compliant with every law. " * 2,
        "policy": "We collect account data and use it to run the service. " * 2,
    }

    assert client.post("/api/diffs", json=payload, headers=TENANT_A_HEADERS).status_code == 201
    limited = client.post("/api/diffs", json=payload, headers=TENANT_A_HEADERS)
    assert limited.status_code == 429
    assert limited.headers["Retry-After"]

    # Tenant B still has a full bucket.
    assert client.post("/api/diffs", json=payload, headers=TENANT_B_HEADERS).status_code == 201
