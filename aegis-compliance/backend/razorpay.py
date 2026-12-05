"""Minimal Razorpay Payment Links client and webhook signature check (stdlib only)."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import urllib.error
import urllib.request
from typing import Any

log = logging.getLogger("soteria")

API_BASE = "https://api.razorpay.com/v1"
TIMEOUT_SECONDS = 15


class RazorpayError(RuntimeError):
    """A failed API call; the message is safe to show to a signed-in admin."""

    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


def _env(name: str) -> str:
    return (os.getenv(name) or "").strip()


def configured() -> bool:
    return bool(_env("RAZORPAY_KEY_ID") and _env("RAZORPAY_KEY_SECRET"))


def webhook_configured() -> bool:
    return bool(_env("RAZORPAY_WEBHOOK_SECRET"))


def mode() -> str | None:
    if not configured():
        return None
    return "test" if _env("RAZORPAY_KEY_ID").startswith("rzp_test_") else "live"


def _request(method: str, path: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    if not configured():
        raise RazorpayError("Razorpay keys are not set on the server.")
    token = base64.b64encode(f"{_env('RAZORPAY_KEY_ID')}:{_env('RAZORPAY_KEY_SECRET')}".encode()).decode()
    request = urllib.request.Request(
        f"{API_BASE}{path}",
        data=None if payload is None else json.dumps(payload).encode("utf-8"),
        headers={"Authorization": f"Basic {token}", "Content-Type": "application/json"},
        method=method,
    )
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:  # noqa: S310 - fixed https host
            return json.loads(response.read())
    except urllib.error.HTTPError as exc:
        try:
            reason = str(json.loads(exc.read())["error"]["description"])
        except Exception:  # noqa: BLE001
            reason = f"HTTP {exc.code}"
        log.warning("Razorpay %s %s failed (HTTP %s)", method, path, exc.code)
        raise RazorpayError(f"Razorpay: {reason[:300]}", exc.code) from exc
    except (OSError, ValueError) as exc:
        log.warning("Razorpay %s %s failed (%s)", method, path, type(exc).__name__)
        raise RazorpayError(
            "Could not get a reply from Razorpay. Check the Razorpay dashboard before retrying."
        ) from exc


def create_link(payload: dict[str, Any]) -> dict[str, Any]:
    return _request("POST", "/payment_links", payload)


def fetch_link(link_id: str) -> dict[str, Any]:
    return _request("GET", f"/payment_links/{link_id}")


def cancel_link(link_id: str) -> dict[str, Any]:
    return _request("POST", f"/payment_links/{link_id}/cancel")


def key_id() -> str:
    """The public key id; safe to hand to Checkout. The secret never leaves the server."""
    return _env("RAZORPAY_KEY_ID")


def create_order(payload: dict[str, Any]) -> dict[str, Any]:
    return _request("POST", "/orders", payload)


def valid_payment_signature(order_id: str, payment_id: str, signature: str) -> bool:
    secret = _env("RAZORPAY_KEY_SECRET")
    if not secret or not signature:
        return False
    expected = hmac.new(secret.encode("utf-8"), f"{order_id}|{payment_id}".encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected.encode(), signature.encode("utf-8", "replace"))


def valid_signature(body: bytes, signature: str) -> bool:
    secret = _env("RAZORPAY_WEBHOOK_SECRET")
    if not secret or not signature:
        return False
    expected = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected.encode(), signature.encode("utf-8", "replace"))
