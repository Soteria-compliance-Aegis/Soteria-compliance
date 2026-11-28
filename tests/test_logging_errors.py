"""Phase 3: structured JSON logging, security events and the error envelope.

Records are captured with ``logs.set_sink`` so assertions do not depend on the
stdout formatter, and every database call uses a throwaway file.
"""

import json
import os
import sys
import tempfile
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

os.environ.setdefault(
    "AEGIS_DB", str(Path(tempfile.mkdtemp(prefix="aegis-phase3-tests-")) / "aegis.db")
)

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import logs  # noqa: E402
import server  # noqa: E402
import tenancy  # noqa: E402

KEY = "key-phase3"
HEADERS = {"Authorization": f"Bearer {KEY}"}


@pytest.fixture()
def records():
    """Capture structured records instead of writing them to stdout."""
    captured: list[dict] = []
    logs.set_sink(captured.append)
    try:
        yield captured
    finally:
        logs.set_sink(None)


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("AEGIS_ENV", "dev")
    monkeypatch.setenv("AEGIS_API_KEY", KEY)
    original_path = server.DB_PATH
    with server._lock:
        original_conn = server._conn
        server._conn = None
    server.DB_PATH = tmp_path / "phase3.db"
    try:
        yield TestClient(server.app)
    finally:
        with server._lock:
            if server._conn is not None:
                server._conn.close()
            server._conn = original_conn
        server.DB_PATH = original_path


def _events(records: list[dict], name: str) -> list[dict]:
    return [record for record in records if record["event"] == name]


def test_every_record_is_json_serializable(records):
    record = logs.emit("unit_event", tenant_id="tenant-1", endpoint="/x", status_code=200, note="ok")
    assert json.loads(json.dumps(record))["note"] == "ok"
    assert records[-1] is record


def test_request_log_carries_timestamp_tenant_endpoint_status(client, records):
    response = client.get("/api/documents", headers=HEADERS)
    assert response.status_code == 200

    logged = _events(records, "http_request")
    assert logged, "no http_request record was emitted"
    record = logged[-1]
    assert record["endpoint"] == "/api/documents"
    assert record["status_code"] == 200
    assert record["tenant_id"] == tenancy.tenant_for_key(KEY)
    assert record["method"] == "GET"
    assert record["duration_ms"] >= 0
    # The timestamp is real ISO-8601 UTC, not a free-form string.
    parsed = datetime.fromisoformat(record["timestamp"].replace("Z", "+00:00"))
    assert parsed.tzinfo is not None
    assert response.headers["X-Request-ID"] == record["request_id"]


def test_unauthorized_attempt_is_a_security_event(client, records):
    response = client.get("/api/documents")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"

    logged = _events(records, "auth_rejected")
    assert logged, "a 401 was not logged as a security event"
    record = logged[-1]
    assert record["status_code"] == 401
    assert record["endpoint"] == "/api/documents"
    assert record["tenant_id"] == "anonymous"
    assert record["reason"] == "missing_token"
    # The attempt also appears in the access log with its final status.
    assert any(
        item["event"] == "http_request" and item["status_code"] == 401 for item in records
    )


def test_wrong_key_is_logged_as_invalid_token(client, records):
    response = client.get("/api/documents", headers={"Authorization": "Bearer nope"})
    assert response.status_code == 401
    assert _events(records, "auth_rejected")[-1]["reason"] == "invalid_token"


def test_http_errors_use_one_envelope(client):
    response = client.get("/api/documents/does-not-exist", headers=HEADERS)
    assert response.status_code == 404
    body = response.json()
    assert body["detail"] == "No such document."
    assert body["error"]["code"] == "not_found"
    assert body["error"]["status"] == 404
    assert body["error"]["requestId"] == response.headers["X-Request-ID"]


def test_validation_errors_are_readable(client):
    response = client.post("/api/documents", headers=HEADERS)
    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == "invalid_input"
    assert isinstance(body["detail"], list) and body["detail"]
    assert "msg" in body["detail"][0]


def test_blocked_webhook_is_logged(client, records):
    response = client.post(
        "/api/monitoring/targets",
        headers=HEADERS,
        json={
            "clientName": "Example Co",
            "url": "https://1.1.1.1/",
            "label": "Privacy policy",
            "alertWebhookUrl": "http://127.0.0.1:9000/hook",
        },
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_request"

    logged = _events(records, "webhook_blocked")
    assert logged, "the SSRF refusal was not logged"
    record = logged[-1]
    assert record["status_code"] == 400
    assert record["endpoint"] == "/api/monitoring/targets"
    assert record["code"] == "blocked_host"
    assert record["tenant_id"] == tenancy.tenant_for_key(KEY)


def test_unhandled_exception_is_clean_in_prod(client, records, monkeypatch):
    def explode():
        raise RuntimeError("secret stack detail")

    monkeypatch.setattr(server, "_health_payload", explode)
    monkeypatch.setenv("AEGIS_ENV", "prod")

    with TestClient(server.app, raise_server_exceptions=False) as prod_client:
        response = prod_client.get("/api/config", headers=HEADERS)

    assert response.status_code == 500
    body = response.json()
    assert body["error"]["code"] == "internal_error"
    assert body["detail"].startswith("Internal server error. Reference ")
    assert "secret stack detail" not in response.text
    assert "RuntimeError" not in response.text

    logged = _events(records, "unhandled_exception")
    assert logged, "the traceback was not logged server-side"
    assert logged[-1]["error_type"] == "RuntimeError"
    assert "secret stack detail" in logged[-1]["trace"]


def test_sweep_jobs_are_tenant_scoped(client, monkeypatch, records):
    monkeypatch.setenv("AEGIS_API_KEY", "key-a,key-b")
    tenant_a = tenancy.tenant_for_key("key-a")
    tenant_b = tenancy.tenant_for_key("key-b")
    with server._sweep_jobs_lock:
        server._sweep_jobs["job-tenant-a"] = {
            "tenant": tenant_a,
            "status": "completed",
            "digest": {"summary": "a's private digest"},
            "error": None,
        }
    try:
        own = client.get(
            "/api/monitoring/sweep-all/job-tenant-a",
            headers={"Authorization": "Bearer key-a"},
        )
        assert own.status_code == 200
        assert "tenant" not in own.json()

        other = client.get(
            "/api/monitoring/sweep-all/job-tenant-a",
            headers={"Authorization": "Bearer key-b"},
        )
        assert other.status_code == 404
        assert "private digest" not in other.text
    finally:
        with server._sweep_jobs_lock:
            server._sweep_jobs.pop("job-tenant-a", None)


def test_alert_thread_keeps_the_sweeping_tenant(records):
    """A webhook thread starts with no context; it must not log as local-dev."""
    import monitoring

    monitoring._post_alert_in_tenant("http://127.0.0.1:9000/hook", {}, "tenant-z")
    assert records[-1]["event"] == "webhook_blocked"
    assert records[-1]["tenant_id"] == "tenant-z"


def test_upstream_errors_are_masked_in_prod(client, monkeypatch, records):
    def explode(*args, **kwargs):
        raise RuntimeError("provider said: invalid api key sk-live")

    monkeypatch.setattr(server.auditor, "generate_brief", explode)
    payload = {"company": "Example", "homepage": "a" * 60, "privacy": "b" * 60}

    monkeypatch.setenv("AEGIS_ENV", "prod")
    prod = client.post("/api/brief", headers=HEADERS, json=payload)
    assert prod.status_code == 502
    assert "sk-live" not in prod.text
    assert "RuntimeError" not in prod.text
    assert prod.json()["error"]["code"] == "upstream_error"

    monkeypatch.setenv("AEGIS_ENV", "dev")
    dev = client.post("/api/brief", headers=HEADERS, json=payload)
    assert dev.status_code == 502
    assert "RuntimeError" in dev.text

    logged = _events(records, "upstream_failure")
    assert logged and logged[-1]["tenant_id"] == tenancy.tenant_for_key(KEY)


def test_unhandled_exception_keeps_detail_in_dev(client, monkeypatch):
    def explode():
        raise ValueError("helpful local detail")

    monkeypatch.setattr(server, "_health_payload", explode)
    monkeypatch.setenv("AEGIS_ENV", "dev")

    with TestClient(server.app, raise_server_exceptions=False) as dev_client:
        response = dev_client.get("/api/config", headers=HEADERS)

    assert response.status_code == 500
    assert "helpful local detail" in response.json()["detail"]
