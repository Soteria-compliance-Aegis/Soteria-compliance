"""Phase 1 hardening: bearer auth, tenant isolation and webhook SSRF guards.

Everything here runs offline. Target URLs use a literal public IP so the SSRF
validator never needs DNS, and documents are inserted straight into SQLite so
no Groq key is required.
"""

import os
import sqlite3
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# Same rule as the other suites: never touch a developer's real database.
os.environ.setdefault(
    "AEGIS_DB", str(Path(tempfile.mkdtemp(prefix="aegis-auth-tests-")) / "aegis.db")
)

import pytest  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import fetcher  # noqa: E402
import monitoring  # noqa: E402
import server  # noqa: E402
import tenancy  # noqa: E402

TENANT_A = {"Authorization": "Bearer key-tenant-a"}
TENANT_B = {"Authorization": "Bearer key-tenant-b"}

PUBLIC_PAGE = "https://1.1.1.1/privacy"


@pytest.fixture()
def client(tmp_path):
    """A TestClient over a throwaway database, restored afterwards."""
    original_path = server.DB_PATH
    with server._lock:
        original_conn = server._conn
        server._conn = None
    server.DB_PATH = tmp_path / "auth.db"
    try:
        yield TestClient(server.app)
    finally:
        with server._lock:
            if server._conn is not None:
                server._conn.close()
            server._conn = original_conn
        server.DB_PATH = original_path


def _seed_document(tenant: str, document_id: str = "doc-tenant-a") -> None:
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
                "2026-11-27T00:00:00+00:00",
                "ready",
                "policy.txt (upload)",
                "We collect account data to run the service. " * 10,
            ),
        )
        server._db().commit()


def test_api_requires_a_key_when_one_is_configured(client, monkeypatch):
    monkeypatch.setenv("AEGIS_ENV", "dev")
    monkeypatch.setenv("AEGIS_API_KEY", "key-tenant-a")

    assert client.get("/api/documents").status_code == 401
    assert client.get("/api/documents", headers={"Authorization": "Bearer wrong"}).status_code == 401
    assert client.get("/api/documents", headers={"Authorization": "key-tenant-a"}).status_code == 401

    assert client.get("/api/documents", headers=TENANT_A).status_code == 200
    assert client.get("/api/documents", headers={"X-API-Key": "key-tenant-a"}).status_code == 200

    # The probe stays open for container health checks.
    assert client.get("/api/health").status_code == 200


def test_dev_without_a_key_serves_the_local_tenant(client, monkeypatch):
    monkeypatch.setenv("AEGIS_ENV", "dev")
    monkeypatch.setenv("AEGIS_API_KEY", "")
    assert client.get("/api/documents").status_code == 200


def test_prod_refuses_to_start_without_a_key(monkeypatch):
    monkeypatch.setenv("AEGIS_ENV", "prod")
    monkeypatch.setenv("AEGIS_API_KEY", "")
    with pytest.raises(RuntimeError):
        server._check_startup_secrets()


def test_prod_health_leaks_nothing(client, monkeypatch):
    monkeypatch.setenv("AEGIS_ENV", "prod")
    monkeypatch.setenv("AEGIS_API_KEY", "")
    assert client.get("/api/health").json() == {"ok": True}


def test_tenants_cannot_list_read_or_delete_each_others_documents(client, monkeypatch):
    monkeypatch.setenv("AEGIS_ENV", "dev")
    monkeypatch.setenv("AEGIS_API_KEY", "key-tenant-a,key-tenant-b")
    _seed_document(tenancy.tenant_for_key("key-tenant-a"))

    assert [item["id"] for item in client.get("/api/documents", headers=TENANT_A).json()["documents"]] == [
        "doc-tenant-a"
    ]
    assert client.get("/api/documents", headers=TENANT_B).json()["documents"] == []

    # Reading, re-auditing, downloading or deleting another tenant's document
    # is a 404: the id exists, but it is not this tenant's to touch.
    assert client.get("/api/documents/doc-tenant-a", headers=TENANT_B).status_code == 404
    assert client.post("/api/documents/doc-tenant-a/audit", headers=TENANT_B).status_code == 404
    assert client.get("/api/documents/doc-tenant-a/report", headers=TENANT_B).status_code == 404
    assert client.delete("/api/documents/doc-tenant-a", headers=TENANT_B).status_code == 404

    assert client.get("/api/documents/doc-tenant-a", headers=TENANT_A).status_code == 200


def test_tenants_cannot_list_sweep_or_delete_each_others_targets(client, monkeypatch):
    monkeypatch.setenv("AEGIS_ENV", "dev")
    monkeypatch.setenv("AEGIS_API_KEY", "key-tenant-a,key-tenant-b")

    created = client.post(
        "/api/monitoring/targets",
        json={"clientName": "Acme", "url": PUBLIC_PAGE, "label": "Privacy Policy"},
        headers=TENANT_A,
    )
    assert created.status_code == 201, created.text
    target_id = created.json()["id"]

    assert [item["id"] for item in client.get("/api/monitoring/targets", headers=TENANT_A).json()["targets"]] == [
        target_id
    ]
    assert client.get("/api/monitoring/targets", headers=TENANT_B).json()["targets"] == []
    assert client.get("/api/monitoring/history", headers=TENANT_B).json()["snapshots"] == []

    # Sweeping checks ownership before it fetches anything, so no page is hit.
    assert client.post(f"/api/monitoring/targets/{target_id}/sweep", headers=TENANT_B).status_code == 404
    assert client.delete(f"/api/monitoring/targets/{target_id}", headers=TENANT_B).status_code == 404
    assert client.delete(f"/api/monitoring/targets/{target_id}?purge=true", headers=TENANT_B).status_code == 404

    # A sweep touches only the caller's estate.
    digest_b = client.post("/api/monitoring/sweep-all", headers=TENANT_B)
    assert digest_b.status_code == 200
    assert digest_b.json()["targetsChecked"] == 0


@pytest.mark.parametrize(
    "webhook",
    [
        "http://127.0.0.1:8000/hook",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.5/hook",
        "http://localhost/hook",
    ],
)
def test_private_webhooks_are_rejected(client, monkeypatch, webhook):
    monkeypatch.setenv("AEGIS_ENV", "dev")
    monkeypatch.setenv("AEGIS_API_KEY", "key-tenant-a")

    response = client.post(
        "/api/monitoring/targets",
        json={
            "clientName": "Acme",
            "url": PUBLIC_PAGE,
            "label": "Privacy Policy",
            "alertWebhookUrl": webhook,
        },
        headers=TENANT_A,
    )
    assert response.status_code == 400, response.text
    assert "webhook" in response.json()["detail"].lower()


def test_public_webhook_is_still_accepted(client, monkeypatch):
    monkeypatch.setenv("AEGIS_ENV", "dev")
    monkeypatch.setenv("AEGIS_API_KEY", "key-tenant-a")

    response = client.post(
        "/api/monitoring/targets",
        json={
            "clientName": "Acme",
            "url": PUBLIC_PAGE,
            "label": "Privacy Policy",
            "alertWebhookUrl": "https://8.8.8.8/hooks/aegis",
        },
        headers=TENANT_A,
    )
    assert response.status_code == 201, response.text
    assert response.json()["alertWebhookUrl"] == "https://8.8.8.8/hooks/aegis"


@pytest.mark.parametrize(
    "webhook", ["http://127.0.0.1:8000/hook", "http://169.254.169.254/latest/meta-data/"]
)
def test_alert_send_revalidates_and_never_posts(monkeypatch, webhook):
    calls = []
    monkeypatch.setattr(
        monitoring.requests, "post", lambda *args, **kwargs: calls.append((args, kwargs))
    )
    monitoring._post_alert(webhook, {"event": "aegis.drift_detected"})
    assert calls == []


def test_alert_send_refuses_redirects(monkeypatch):
    monkeypatch.setattr(fetcher, "_addresses", lambda host: [fetcher.ipaddress.ip_address("8.8.8.8")])
    captured = {}

    def fake_post(url, **kwargs):
        captured["url"] = url
        captured.update(kwargs)

    monkeypatch.setattr(monitoring.requests, "post", fake_post)
    monitoring._post_alert("https://hooks.example.com/aegis", {"event": "aegis.drift_detected"})
    assert captured["url"] == "https://hooks.example.com/aegis"
    assert captured["allow_redirects"] is False


def test_tenant_columns_and_indexes_exist(client):
    with server._lock:
        db = server._db()
        for table in ("documents", "briefs", "diffs", "redteam_runs", "artifacts"):
            columns = {row[1] for row in db.execute(f"PRAGMA table_info({table})")}
            assert "tenant_id" in columns, table
        indexes = {row[1] for row in db.execute("PRAGMA index_list(documents)")}
        assert "idx_documents_tenant" in indexes


def test_monitoring_schema_is_tenant_scoped(tmp_path):
    with sqlite3.connect(tmp_path / "monitoring-schema.db") as conn:
        conn.executescript(monitoring._SCHEMA)
        for table in ("monitored_targets", "monitoring_snapshots"):
            columns = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
            assert "tenant_id" in columns, table


# --------------------------------------------------------------------------- #
# CORS allow-list
# --------------------------------------------------------------------------- #


def _cors_options() -> dict:
    """The options the CORSMiddleware was built with at import time."""
    entry = next(
        item for item in server.app.user_middleware if item.cls is CORSMiddleware
    )
    return entry.kwargs


def test_allowed_origins_defaults_to_local_dev(monkeypatch):
    monkeypatch.delenv("ALLOWED_ORIGINS", raising=False)

    assert server.allowed_origins() == list(server.DEFAULT_ALLOWED_ORIGINS)
    assert "*" not in server.allowed_origins()


def test_allowed_origins_parses_env_and_refuses_a_wildcard(monkeypatch):
    monkeypatch.setenv(
        "ALLOWED_ORIGINS",
        " https://app.soteria.ai/ , http://localhost:5173 , * ",
    )

    assert server.allowed_origins() == [
        "https://app.soteria.ai",
        "http://localhost:5173",
    ]


def test_cors_middleware_is_outermost_and_never_a_wildcard():
    assert server.app.user_middleware[0].cls is CORSMiddleware
    options = _cors_options()

    assert options["allow_origins"] == server.allowed_origins()
    assert "*" not in options["allow_origins"]
    assert "Authorization" in options["allow_headers"]
    assert "X-API-Key" in options["allow_headers"]
    assert options["allow_credentials"] is False


def test_cors_preflight_is_answered_before_auth(client, monkeypatch):
    monkeypatch.setenv("AEGIS_ENV", "dev")
    monkeypatch.setenv("AEGIS_API_KEY", "key-tenant-a")
    origin = _cors_options()["allow_origins"][0]

    response = client.options(
        "/api/documents",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "authorization",
        },
    )

    # No token is sent: the preflight must not be rejected by auth.
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == origin
    assert "authorization" in response.headers["access-control-allow-headers"].lower()


def test_cors_headers_survive_an_auth_rejection(client, monkeypatch):
    monkeypatch.setenv("AEGIS_ENV", "dev")
    monkeypatch.setenv("AEGIS_API_KEY", "key-tenant-a")
    origin = _cors_options()["allow_origins"][0]

    response = client.get("/api/documents", headers={"Origin": origin})

    assert response.status_code == 401
    assert response.headers["access-control-allow-origin"] == origin


def test_unknown_origins_are_not_echoed(client):
    response = client.get(
        "/api/health", headers={"Origin": "https://evil.example"}
    )

    assert "access-control-allow-origin" not in response.headers
