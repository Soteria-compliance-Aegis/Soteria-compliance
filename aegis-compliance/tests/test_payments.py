"""Razorpay payment links: admin API and webhook. Offline; the API is faked."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_backend import Sink, make_client, signed_in  # noqa: E402  (sets up a temp DB)

from backend import db, notify, razorpay  # noqa: E402

SECRET = "whsec-test"
ORDER = {"customer_name": "Ada", "customer_email": "Ada@Example.com", "description": "Core audit",
         "currency": "USD", "amount": "1499.99"}
SENT: list[dict] = []


def _setup():
    os.environ.update(RAZORPAY_KEY_ID="rzp_test_x", RAZORPAY_KEY_SECRET="s", RAZORPAY_WEBHOOK_SECRET=SECRET,
                      SLACK_WEBHOOK_URL="https://hooks.example/x")
    client = signed_in()
    db.execute("DELETE FROM payments")
    SENT.clear()

    def create(payload):
        SENT.append(payload)
        n = len(SENT)
        return {"id": f"plink_{n}", "short_url": f"https://rzp.io/i/{n}", "status": "created"}

    razorpay.create_link = create
    razorpay.cancel_link = lambda link_id: {"id": link_id, "status": "cancelled"}
    razorpay.fetch_link = lambda link_id: {"id": link_id, "status": "paid", "amount_paid": 149999}
    sink = Sink()
    notify._post_json = sink
    return client, sink


def _hook(client, status, link_id="plink_1", signature=None):
    body = json.dumps({"event": f"payment_link.{status}", "payload": {"payment_link": {"entity": {
        "id": link_id, "status": status, "amount_paid": 149999 if status == "paid" else 0}}}}).encode()
    signature = signature or hmac.new(SECRET.encode(), body, hashlib.sha256).hexdigest()
    return client.post("/api/public/razorpay/webhook", content=body, headers={"X-Razorpay-Signature": signature})


def _status(client):
    return client.get("/api/admin/payments").json()["payments"][0]["status"]


def test_admin_routes_need_a_session():
    _setup()
    anon = make_client()
    assert anon.get("/api/admin/payments").status_code == 401
    assert anon.post("/api/admin/payments", json=ORDER).status_code == 401


def test_create_converts_to_minor_units_and_validates():
    client, _ = _setup()
    made = client.post("/api/admin/payments", json=ORDER)
    assert made.status_code == 201, made.text
    assert SENT[0]["amount"] == 149999 and SENT[0]["customer"]["email"] == "ada@example.com"
    assert len(SENT[0]["reference_id"]) <= 40
    for bad in ({"amount": "0.5"}, {"amount": "10.001"}, {"currency": "EUR"}, {"customer_email": "no"}):
        assert client.post("/api/admin/payments", json={**ORDER, **bad}).status_code == 422, bad
    assert client.post("/api/admin/payments", json={**ORDER, "lead_id": 999}).status_code == 404
    assert len(SENT) == 1


def test_webhook_checks_signature_and_alerts_once():
    client, sink = _setup()
    client.post("/api/admin/payments", json=ORDER)
    assert _hook(client, "paid", signature="0" * 64).status_code == 400
    assert _status(client) == "created"
    assert _hook(client, "paid").status_code == 200
    assert _hook(client, "paid").status_code == 200
    assert _hook(client, "expired").status_code == 200  # late event must not undo paid
    assert _status(client) == "paid"
    assert len(sink.calls) == 1 and "1,499.99" in sink.calls[0][1]["text"]
    assert _hook(client, "paid", link_id="plink_unknown").status_code == 200


def test_cancel_refresh_and_unconfigured():
    client, _ = _setup()
    pid = client.post("/api/admin/payments", json=ORDER).json()["id"]
    assert client.post(f"/api/admin/payments/{pid}/cancel").json()["status"] == "cancelled"
    assert client.post(f"/api/admin/payments/{pid}/cancel").status_code == 409
    assert client.post(f"/api/admin/payments/{pid}/refresh").json()["status"] == "paid"
    for key in ("RAZORPAY_KEY_ID", "RAZORPAY_KEY_SECRET", "RAZORPAY_WEBHOOK_SECRET"):
        os.environ.pop(key)
    assert client.post("/api/admin/payments", json=ORDER).status_code == 503
    assert _hook(client, "paid").status_code == 503


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
