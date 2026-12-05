"""Standard Checkout: create order and verify signature. Offline."""

from __future__ import annotations

import hashlib
import hmac
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from test_backend import make_client  # noqa: E402
from test_payments import _setup  # noqa: E402

from backend import razorpay  # noqa: E402


def _sign(order, payment):
    return hmac.new(b"s", f"{order}|{payment}".encode(), hashlib.sha256).hexdigest()


def test_checkout_flow():
    client, sink = _setup()
    razorpay.create_order = lambda p: {"id": "order_1"}
    assert client.post("/api/create-order", json={"amount": 99}).status_code == 400
    made = client.post("/api/create-order", json={"amount": 100})
    assert made.json() == {"order_id": "order_1", "amount": 100, "currency": "INR", "key_id": "rzp_test_x"}
    body = {"razorpay_order_id": "order_1", "razorpay_payment_id": "pay_1"}
    assert client.post("/api/verify-payment", json=body).status_code == 400
    assert client.post("/api/verify-payment", json={**body, "razorpay_signature": "0" * 64}).status_code == 400
    assert client.get("/api/admin/payments").json()["payments"][0]["status"] == "created"
    good = {**body, "razorpay_signature": _sign("order_1", "pay_1")}
    assert client.post("/api/verify-payment", json=good).json()["success"] is True
    assert client.post("/api/verify-payment", json=good).status_code == 200
    assert client.get("/api/admin/payments").json()["payments"][0]["status"] == "paid"
    assert len(sink.calls) == 1


def test_errors_and_session():
    client, _ = _setup()

    def refuse(_):
        raise razorpay.RazorpayError("Razorpay: Authentication failed", 401)

    razorpay.create_order = refuse
    assert client.post("/api/create-order", json={"amount": 500}).status_code == 401
    anon = make_client()
    assert anon.post("/api/create-order", json={"amount": 500}).status_code == 401
    assert anon.post("/api/verify-payment", json={}).status_code == 401
