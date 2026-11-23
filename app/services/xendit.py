"""
==============================================================================
MODULE: app/services/xendit.py
DESCRIPTION: Isolated Xendit Invoices API v2 client for WashWise GCash
             checkout sessions. Handles PHP GCash-only invoice creation,
             fractional-weight laundry item formatting, server-side status
             verification, safe JSON parsing, and clean error handling
             without leaking API keys.
==============================================================================
"""

import logging
import os
import re
import secrets
import time
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

import requests
from flask import current_app, has_app_context

logger = logging.getLogger(__name__)

XENDIT_API_BASE = "https://api.xendit.co"
XENDIT_CONNECT_TIMEOUT_SECONDS = 5
XENDIT_TIMEOUT_SECONDS = 15
_REQUEST_TIMEOUT = (XENDIT_CONNECT_TIMEOUT_SECONDS, XENDIT_TIMEOUT_SECONDS)

DEFAULT_INVOICE_DURATION_SECONDS = 1800  # 30 minutes before unpaid link expires
PAID_INVOICE_STATUSES = frozenset({"PAID", "SETTLED"})
INVOICE_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{8,100}$")
CENT = Decimal("0.01")


class XenditError(Exception):
    """Raised when Xendit configuration, network, or API validation fails."""


def _get_secret_key() -> str:
    """
    Retrieves XENDIT_SECRET_KEY from Flask app config or environment variables.
    """
    key = ""
    if has_app_context():
        key = str(current_app.config.get("XENDIT_SECRET_KEY") or "")
    if not key:
        key = str(os.getenv("XENDIT_SECRET_KEY") or "")
    return key.strip()


def is_xendit_configured() -> bool:
    """Returns True if a non-empty Xendit secret key is loaded."""
    return bool(_get_secret_key())


def _to_peso_float(raw_amount) -> float:
    """Converts a Decimal/numeric value into an exact 2-decimal Peso float."""
    try:
        dec = Decimal(str(raw_amount)).quantize(CENT, rounding=ROUND_HALF_UP)
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise XenditError("Invalid payment amount for Xendit invoice.") from exc

    if not dec.is_finite() or dec <= Decimal("0.00"):
        raise XenditError("Payment amount must be greater than PHP 0.00.")

    return float(dec)


def _format_line_items(items: list[dict] | None) -> list[dict]:
    """
    Normalizes WashWise order items into Xendit Invoice API line items.
    Uses quantity=1 with the quantity/unit embedded in the name so fractional
    laundry weights (e.g., 3.5 kg) never violate Xendit's integer quantity rule.
    """
    if not items:
        return []

    formatted: list[dict] = []
    for item in items:
        service_name = str(item.get("service_name") or "Laundry Service").strip()
        qty_text = str(item.get("quantity") or "").strip()
        unit_label = str(item.get("unit_label") or "").strip()

        label = service_name
        if qty_text:
            suffix = f"{qty_text} {unit_label}".strip()
            label = f"{service_name} ({suffix})"

        try:
            subtotal_dec = Decimal(str(item.get("subtotal") or "0")).quantize(
                CENT, rounding=ROUND_HALF_UP
            )
        except (InvalidOperation, TypeError, ValueError):
            continue

        if subtotal_dec <= Decimal("0.00"):
            continue

        formatted.append(
            {
                "name": label[:250],
                "quantity": 1,
                "price": float(subtotal_dec),
                "category": "Laundry Service",
            }
        )

    return formatted


def _extract_error_message(response: requests.Response) -> str:
    """Extracts a concise, safe error message from a failed Xendit HTTP response."""
    try:
        payload = response.json()
        if isinstance(payload, dict):
            msg = payload.get("message") or payload.get("error_code")
            if msg:
                return str(msg)
    except ValueError:
        pass
    return f"HTTP {response.status_code}"


def _parse_json_object(response: requests.Response, action_label: str) -> dict:
    """
    Safely decodes a Xendit JSON object response so proxy or captive-portal
    HTML pages raise a clean XenditError instead of an unhandled ValueError.
    """
    try:
        data = response.json()
    except ValueError as exc:
        logger.error(
            "[XENDIT] Non-JSON response during %s (HTTP %s).",
            action_label,
            response.status_code,
        )
        raise XenditError(
            "Received an unexpected response from Xendit. Please try again or use Manual GCash."
        ) from exc

    if not isinstance(data, dict):
        logger.error("[XENDIT] Malformed JSON payload during %s.", action_label)
        raise XenditError("Xendit returned an unexpected response format.")

    return data


def create_gcash_invoice(
    *,
    order_number: str,
    amount,
    success_redirect_url: str,
    failure_redirect_url: str,
    customer_name: str = "",
    customer_phone: str = "",
    items: list[dict] | None = None,
    description: str = "",
) -> dict:
    """
    Creates a PHP Xendit Hosted Invoice strictly locked to GCash.

    Returns:
        dict: Normalized metadata containing invoice_id, external_id,
              invoice_url, status, amount, and expiry_date.
    """
    secret_key = _get_secret_key()
    if not secret_key:
        raise XenditError(
            "Xendit is not configured yet. Please add XENDIT_SECRET_KEY to .env."
        )

    clean_order_num = str(order_number or "").strip()
    if not clean_order_num:
        raise XenditError("Order number is required to create a Xendit invoice.")

    peso_amount = _to_peso_float(amount)

    # Timestamp + random hex prevents external_id collisions on rapid retries
    external_id = f"WW-{clean_order_num}-{int(time.time())}-{secrets.token_hex(2)}"

    payload: dict = {
        "external_id": external_id,
        "amount": peso_amount,
        "currency": "PHP",
        "payment_methods": ["GCASH"],
        "invoice_duration": DEFAULT_INVOICE_DURATION_SECONDS,
        "description": (
            description.strip()
            if description
            else f"BM's Laundry Shop — Order {clean_order_num}"
        ),
        "success_redirect_url": success_redirect_url,
        "failure_redirect_url": failure_redirect_url,
    }

    # Attach optional customer details if available
    customer_obj: dict = {}
    if customer_name and customer_name.strip():
        customer_obj["given_names"] = customer_name.strip()[:100]
    if customer_phone and customer_phone.strip():
        customer_obj["mobile_number"] = customer_phone.strip()[:30]
    if customer_obj:
        payload["customer"] = customer_obj

    line_items = _format_line_items(items)
    if line_items:
        payload["items"] = line_items

    try:
        response = requests.post(
            f"{XENDIT_API_BASE}/v2/invoices",
            auth=(secret_key, ""),
            json=payload,
            headers={
                "Accept": "application/json",
                "Content-Type": "application/json",
            },
            timeout=_REQUEST_TIMEOUT,
        )
    except requests.Timeout as exc:
        logger.error("[XENDIT] Invoice creation timed out for %s", clean_order_num)
        raise XenditError(
            "Connection to Xendit timed out. Please try again or use Manual GCash."
        ) from exc
    except requests.RequestException as exc:
        logger.error("[XENDIT] Network error creating invoice for %s: %s", clean_order_num, exc)
        raise XenditError(
            "Unable to reach Xendit right now. Check your internet or use Manual GCash."
        ) from exc

    if not response.ok:
        err_msg = _extract_error_message(response)
        logger.error(
            "[XENDIT] Invoice creation rejected (%s) for %s: %s",
            response.status_code,
            clean_order_num,
            err_msg,
        )
        raise XenditError(f"Xendit rejected the checkout request: {err_msg}")

    data = _parse_json_object(response, "invoice creation")
    invoice_id = str(data.get("id") or "").strip()
    invoice_url = str(data.get("invoice_url") or "").strip()

    if not invoice_id or not invoice_url or not invoice_url.startswith("https://"):
        raise XenditError("Xendit returned an incomplete or unsafe invoice response.")

    return {
        "invoice_id": invoice_id,
        "external_id": str(data.get("external_id") or external_id),
        "invoice_url": invoice_url,
        "status": str(data.get("status") or "PENDING").upper(),
        "amount": data.get("amount", peso_amount),
        "expiry_date": str(data.get("expiry_date") or ""),
    }


def get_invoice(invoice_id: str) -> dict:
    """
    Fetches the authoritative status of a Xendit invoice directly from Xendit's
    API for server-side payment verification.

    Returns:
        dict: Normalized invoice details including boolean `is_paid`.
    """
    secret_key = _get_secret_key()
    if not secret_key:
        raise XenditError("Xendit secret key is not configured.")

    clean_id = str(invoice_id or "").strip()
    if not INVOICE_ID_PATTERN.match(clean_id):
        raise XenditError("Invalid Xendit invoice ID format.")

    try:
        response = requests.get(
            f"{XENDIT_API_BASE}/v2/invoices/{clean_id}",
            auth=(secret_key, ""),
            headers={"Accept": "application/json"},
            timeout=_REQUEST_TIMEOUT,
        )
    except requests.Timeout as exc:
        logger.error("[XENDIT] Verification timed out for invoice %s", clean_id)
        raise XenditError("Timed out while verifying payment with Xendit.") from exc
    except requests.RequestException as exc:
        logger.error("[XENDIT] Network error verifying invoice %s: %s", clean_id, exc)
        raise XenditError("Could not reach Xendit to verify payment status.") from exc

    if not response.ok:
        err_msg = _extract_error_message(response)
        logger.error(
            "[XENDIT] Verification failed (%s) for invoice %s: %s",
            response.status_code,
            clean_id,
            err_msg,
        )
        raise XenditError(f"Could not verify Xendit invoice: {err_msg}")

    data = _parse_json_object(response, "invoice verification")
    status = str(data.get("status") or "").strip().upper()

    return {
        "invoice_id": str(data.get("id") or clean_id),
        "external_id": str(data.get("external_id") or ""),
        "status": status,
        "is_paid": status in PAID_INVOICE_STATUSES,
        "amount": data.get("amount"),
        "paid_amount": data.get("paid_amount"),
        "payment_method": str(data.get("payment_method") or "EWALLET").upper(),
        "payment_channel": str(data.get("payment_channel") or "GCASH").upper(),
        "paid_at": str(data.get("paid_at") or ""),
    }