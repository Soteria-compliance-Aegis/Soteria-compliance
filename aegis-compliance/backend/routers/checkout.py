"""Razorpay Standard Checkout for the admin: create an order, verify the payment.

Neither path is under a public prefix and both require a signed-in user. Orders
are stored in ``payments`` with the order id in ``link_id`` and no ``short_url``.
"""

from __future__ import annotations

import secrets
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Body, Depends, HTTPException

from .. import db, notify, payments, razorpay
from ..deps import current_user

router = APIRouter(prefix="/api", tags=["checkout"], dependencies=[Depends(current_user)])

CURRENCIES = ("INR", "USD")
MIN_AMOUNT = 100  # smallest unit: 100 paise / 100 cents
MAX_AMOUNT = 100_000_000


def _text(payload: dict[str, Any], key: str, limit: int, default: str = "") -> str:
    value = payload.get(key)
    return (value.strip()[:limit] if isinstance(value, str) else "") or default


@router.post("/create-order")
def create_order(payload: dict[str, Any] = Body(...), user: dict[str, Any] = Depends(current_user)) -> dict[str, Any]:
    amount, currency = payload.get("amount"), payload.get("currency", "INR")
    if type(amount) is not int or not MIN_AMOUNT <= amount <= MAX_AMOUNT:
        raise HTTPException(400, f"amount must be a whole number from {MIN_AMOUNT} to {MAX_AMOUNT} (paise or cents).")
    if currency not in CURRENCIES:
        raise HTTPException(400, "currency must be INR or USD.")
    if not razorpay.configured():
        raise HTTPException(500, "Razorpay keys are not set on the server.")
    receipt = _text(payload, "receipt", 40, f"sot-{secrets.token_hex(8)}")
    try:
        order = razorpay.create_order({"amount": amount, "currency": currency, "receipt": receipt})
    except razorpay.RazorpayError as exc:
        raise HTTPException(401 if exc.status == 401 else 500, str(exc)) from exc
    now = db.now_iso()
    db.insert(
        "INSERT INTO payments (created_at, updated_at, lead_id, user_id, customer_name, customer_email,"
        " description, currency, amount, status, link_id, short_url, mode)"
        " VALUES (?, ?, NULL, ?, ?, ?, ?, ?, ?, 'created', ?, '', ?)",
        (now, now, user["id"], _text(payload, "customer_name", 120, "Checkout"),
         _text(payload, "customer_email", 254), _text(payload, "description", 500, receipt),
         currency, amount, order["id"], razorpay.mode()),
    )
    return {"order_id": order["id"], "amount": amount, "currency": currency, "key_id": razorpay.key_id()}


@router.post("/verify-payment")
def verify_payment(background: BackgroundTasks, payload: dict[str, Any] = Body(...)) -> dict[str, Any]:
    order_id, payment_id, signature = (
        _text(payload, key, 200) for key in ("razorpay_order_id", "razorpay_payment_id", "razorpay_signature")
    )
    if not (order_id and payment_id and signature):
        raise HTTPException(400, "razorpay_order_id, razorpay_payment_id and razorpay_signature are required.")
    row = db.fetchone("SELECT * FROM payments WHERE link_id = ? AND short_url = ''", (order_id,))
    if row is None or not razorpay.valid_payment_signature(order_id, payment_id, signature):
        raise HTTPException(400, "Payment verification failed.")
    paid = payments.apply_link_state({"id": order_id, "status": "paid", "amount_paid": row["amount"]})
    if paid:
        background.add_task(notify.notify_payment, paid)
    return {"success": True, "order_id": order_id, "payment_id": payment_id}
