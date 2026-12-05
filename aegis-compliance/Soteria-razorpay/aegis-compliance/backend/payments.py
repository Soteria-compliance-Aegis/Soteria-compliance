"""Applying Razorpay link state to the local ``payments`` table."""

from __future__ import annotations

from typing import Any

from . import db


def apply_link_state(link: dict[str, Any]) -> dict[str, Any] | None:
    """Update the stored row from a Razorpay payment-link entity.

    Safe against repeated and out-of-order deliveries: ``paid`` is final, and
    ``expired`` / ``cancelled`` only replace an open link. Returns the row only
    when this call changed its status, so alerts fire exactly once.
    """
    link_id, status = link.get("id"), link.get("status")
    if not link_id or status not in ("paid", "expired", "cancelled"):
        return None
    if status == "paid":
        changed = db.execute(
            "UPDATE payments SET status = 'paid', amount_paid = ?, updated_at = ?"
            " WHERE link_id = ? AND status <> 'paid'",
            (int(link.get("amount_paid") or 0), db.now_iso(), link_id),
        )
    else:
        changed = db.execute(
            "UPDATE payments SET status = ?, updated_at = ? WHERE link_id = ? AND status = 'created'",
            (status, db.now_iso(), link_id),
        )
    if not changed:
        return None
    row = db.fetchone("SELECT * FROM payments WHERE link_id = ?", (link_id,))
    if row:
        db.execute(
            "INSERT INTO activity (at, user_id, action, subject, detail) VALUES (?, NULL, ?, ?, ?)",
            (db.now_iso(), f"payment.{status}", row["customer_name"][:200],
             f"{money(row['amount'], row['currency'])}: {row['description']}"[:500]),
        )
    return row


def money(minor: int, currency: str) -> str:
    return f"{currency} {minor / 100:,.2f}"
