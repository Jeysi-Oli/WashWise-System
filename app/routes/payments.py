"""
==============================================================================
MODULE: app/routes/payments.py
DESCRIPTION: Payment processing for Cash, Manual GCash, and Automated Xendit
             GCash Checkout using exact Decimal math, row-level locking
             against double payments, Smart Order Lifecycle (auto-completing
             'ready' orders while preserving washing status on advance
             payments), duplicate reference guards, persistent pending Xendit
             invoice tracking, server-side Xendit verification, itemized
             E-Receipt snapshots, Shop GCash QR lookup, HMAC-signed public
             mobile E-Receipt route (/receipt/<order_number>), and audit logs.
==============================================================================
"""

import hashlib
import hmac
import json
import logging
import os
import time
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

import mysql.connector
from flask import (
    Blueprint,
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from app.db import get_db_cursor
from app.pricing import is_minimum_charge_applied
from app.services.xendit import (
    XenditError,
    create_gcash_invoice,
    get_invoice,
    is_xendit_configured,
)
from app.utils import login_required

logger = logging.getLogger(__name__)

bp = Blueprint("payments", __name__)

ALLOWED_PAYMENT_METHODS = frozenset({"cash", "gcash"})
BLOCKED_ORDER_STATUSES = frozenset({"cancelled", "voided"})
MAX_TENDERED_AMOUNT = Decimal("1000000.00")
MAX_REFERENCE_LENGTH = 100
XENDIT_PENDING_KEY_PREFIX = "xendit_pending_order_"
CENT = Decimal("0.01")


def _get_client_ip() -> str:
    """Returns the client IP address for security audit logging."""
    return (request.remote_addr or "127.0.0.1").strip()[:45]


def _format_qty(value) -> str:
    """Formats a numeric quantity without unnecessary trailing zeroes (e.g., 2.00 -> '2')."""
    try:
        dec = Decimal(str(value or 0))
    except InvalidOperation:
        return "0"

    if not dec.is_finite():
        return "0"

    normalized = dec.normalize()
    if normalized == Decimal("0"):
        return "0"
    return format(normalized, "f")


def _parse_money(raw_value, fallback: Decimal | None = None) -> Decimal | None:
    """
    Parses a monetary string into a finite, 2-decimal-place Decimal.

    Returns:
        Decimal | None: Quantized Decimal if valid and within bounds, else None.
    """
    cleaned = str(raw_value if raw_value is not None else "").strip()
    if not cleaned:
        return fallback

    # Strip optional peso symbols or thousand commas typed/pasted by staff
    cleaned = cleaned.replace("₱", "").replace(",", "").strip()
    if not cleaned:
        return fallback

    try:
        parsed = Decimal(cleaned)
    except InvalidOperation:
        return None

    if not parsed.is_finite() or parsed < Decimal("0") or parsed > MAX_TENDERED_AMOUNT:
        return None

    return parsed.quantize(CENT, rounding=ROUND_HALF_UP)


def _mask_phone(raw_phone: str) -> str:
    """Masks the middle digits of a phone number for customer privacy on public receipts."""
    cleaned = (raw_phone or "").strip()
    if not cleaned:
        return "—"
    if len(cleaned) < 7:
        return cleaned
    return f"{cleaned[:4]}****{cleaned[-3:]}"


def _generate_receipt_signature(order_number: str, payment_id: int) -> str:
    """
    Generates a 16-char HMAC-SHA256 verification token bound to both the
    order_number and payment_id so public receipt URLs cannot be guessed or forged.
    """
    secret_raw = str(current_app.config.get("SECRET_KEY") or "").strip()
    if not secret_raw:
        raise RuntimeError("SECRET_KEY must be configured to sign E-Receipt URLs.")

    payload = f"ww-rcpt:{(order_number or '').strip()}:{int(payment_id)}".encode("utf-8")
    digest = hmac.new(secret_raw.encode("utf-8"), payload, hashlib.sha256).hexdigest()
    return digest[:16]


def _verify_receipt_signature(order_number: str, payment_id: int, provided_sig: str) -> bool:
    """Performs a timing-safe comparison against the expected receipt HMAC token."""
    if not provided_sig:
        return False
    expected = _generate_receipt_signature(order_number, payment_id)
    return hmac.compare_digest(
        expected.encode("utf-8"),
        provided_sig.strip().encode("utf-8"),
    )


def _resolve_public_base_url() -> str:
    """
    Resolves the external base URL for QR receipt and checkout redirect links.
    Uses PUBLIC_BASE_URL if configured (production/LAN override), otherwise
    falls back to the current request host URL.
    """
    configured = (
        str(current_app.config.get("PUBLIC_BASE_URL") or "")
        or os.getenv("PUBLIC_BASE_URL", "")
    ).strip().rstrip("/")
    if configured:
        return configured
    return request.url_root.rstrip("/")


def _resolve_shop_gcash_qr_url(cursor) -> str | None:
    """
    Looks up the owner-uploaded Shop GCash QR filename in system_settings and
    verifies the image exists strictly inside static/images/qr/.
    """
    try:
        cursor.execute(
            """
            SELECT setting_value
            FROM system_settings
            WHERE setting_key = 'gcash_qr_path'
            LIMIT 1
            """
        )
        row = cursor.fetchone()
    except Exception as exc:
        logger.warning("[PAYMENTS] Could not query gcash_qr_path setting: %s", exc)
        return None

    raw_val = (row.get("setting_value") or "").strip() if row else ""
    if not raw_val:
        return None

    safe_name = os.path.basename(raw_val)
    if not safe_name or safe_name in (".", ".."):
        return None

    qr_dir = os.path.realpath(os.path.join(current_app.static_folder, "images", "qr"))
    candidate_path = os.path.realpath(os.path.join(qr_dir, safe_name))
    try:
        if os.path.commonpath([qr_dir, candidate_path]) != qr_dir:
            return None
    except ValueError:
        return None

    if os.path.isfile(candidate_path):
        return url_for("static", filename=f"images/qr/{safe_name}")

    return None


def _log_audit(
    action: str,
    status: str = "success",
    details: str = "",
    entity_id=None,
) -> None:
    """Records payment collection events in the audit_log table."""
    actor_id = session.get("user_id")
    ip = _get_client_ip()
    ua = (
        request.user_agent.string[:255]
        if request.user_agent and request.user_agent.string
        else None
    )

    try:
        with get_db_cursor(commit=True) as cursor:
            cursor.execute(
                """
                INSERT INTO audit_log
                (user_id, action, entity_type, entity_id, ip_address, user_agent, new_values)
                VALUES (%s, %s, 'payments', %s, %s, %s, %s)
                """,
                (
                    actor_id,
                    action[:50],
                    entity_id,
                    ip,
                    ua,
                    json.dumps({"status": status, "details": details}),
                ),
            )
    except Exception as exc:
        logger.error("[AUDIT LOG] Failed to record payment action '%s': %s", action, exc)


def _pending_xendit_setting_key(order_id: int) -> str:
    """Returns the canonical system_settings key for a pending Xendit invoice."""
    return f"{XENDIT_PENDING_KEY_PREFIX}{int(order_id)}"


def _remember_pending_xendit_invoice(order_id: int, invoice_id: str) -> None:
    """
    Persists the latest pending Xendit invoice_id in MySQL (survives logout or
    browser switches) and mirrors it in the staff session for fast lookup.
    """
    setting_key = _pending_xendit_setting_key(order_id)
    setting_val = json.dumps(
        {
            "invoice_id": invoice_id,
            "created_at": int(time.time()),
        }
    )
    try:
        with get_db_cursor(commit=True) as cursor:
            cursor.execute(
                """
                INSERT INTO system_settings (setting_key, setting_value)
                VALUES (%s, %s)
                ON DUPLICATE KEY UPDATE setting_value = VALUES(setting_value)
                """,
                (setting_key, setting_val),
            )
    except Exception as exc:
        logger.warning(
            "[XENDIT] Could not persist pending invoice for order_id=%s: %s",
            order_id,
            exc,
        )

    pending_map = dict(session.get("xendit_pending_invoices") or {})
    if len(pending_map) >= 15:
        oldest_key = next(iter(pending_map))
        pending_map.pop(oldest_key, None)
    pending_map[str(order_id)] = invoice_id
    session["xendit_pending_invoices"] = pending_map
    session.modified = True


def _get_pending_xendit_invoice(order_id: int) -> str:
    """
    Retrieves a pending Xendit invoice_id for an order, checking the staff
    session first and falling back to the persisted system_settings record.
    """
    pending_map = session.get("xendit_pending_invoices") or {}
    session_inv = str(pending_map.get(str(order_id)) or "").strip()
    if session_inv:
        return session_inv

    setting_key = _pending_xendit_setting_key(order_id)
    try:
        with get_db_cursor() as cursor:
            cursor.execute(
                """
                SELECT setting_value
                FROM system_settings
                WHERE setting_key = %s
                LIMIT 1
                """,
                (setting_key,),
            )
            row = cursor.fetchone()
    except Exception as exc:
        logger.warning(
            "[XENDIT] Could not load persisted pending invoice for order_id=%s: %s",
            order_id,
            exc,
        )
        return ""

    raw_val = (row.get("setting_value") or "").strip() if row else ""
    if not raw_val:
        return ""

    try:
        parsed = json.loads(raw_val)
        if isinstance(parsed, dict):
            return str(parsed.get("invoice_id") or "").strip()
    except (ValueError, TypeError):
        return raw_val
    return ""


def _clear_pending_xendit_invoice(order_id: int) -> None:
    """Removes a completed/cancelled order from both session and persisted storage."""
    pending_map = dict(session.get("xendit_pending_invoices") or {})
    if str(order_id) in pending_map:
        pending_map.pop(str(order_id), None)
        session["xendit_pending_invoices"] = pending_map
        session.modified = True

    setting_key = _pending_xendit_setting_key(order_id)
    try:
        with get_db_cursor(commit=True) as cursor:
            cursor.execute(
                "DELETE FROM system_settings WHERE setting_key = %s",
                (setting_key,),
            )
    except Exception as exc:
        logger.warning(
            "[XENDIT] Could not clear persisted pending invoice for order_id=%s: %s",
            order_id,
            exc,
        )


def _finalize_xendit_payment(order_id: int, invoice_id: str) -> dict:
    """
    Verifies a Xendit invoice directly with Xendit's API and, if PAID/SETTLED,
    records it in MySQL using row-level locking, exact Decimal math, and
    Smart Order Lifecycle.

    Network calls run OUTSIDE the database transaction so MySQL locks are
    never held during external HTTP latency.
    """
    # Step 1: Authoritative server-side lookup on Xendit
    invoice = get_invoice(invoice_id)
    if not invoice["is_paid"]:
        return {
            "ok": True,
            "paid": False,
            "status": invoice["status"],
            "message": (
                f"Xendit payment is currently {invoice['status']}. "
                "Please complete the GCash checkout first, then verify again."
            ),
        }

    received_by = session.get("user_id")
    created_payment_id = None
    order_number = ""
    exact_amount = Decimal("0.00")
    auto_completed = False
    remaining_status = ""

    # Step 2: Lock the order row, enforce idempotency, and commit atomically
    try:
        with get_db_cursor(commit=True) as cursor:
            cursor.execute(
                """
                SELECT order_id, order_number, total_amount, status
                FROM orders
                WHERE order_id = %s
                LIMIT 1
                FOR UPDATE
                """,
                (order_id,),
            )
            order = cursor.fetchone()
            if not order:
                return {"ok": False, "paid": False, "message": "Order not found."}

            order_number = order["order_number"]
            current_status = (order.get("status") or "").strip().lower()

            if current_status in BLOCKED_ORDER_STATUSES:
                return {
                    "ok": False,
                    "paid": False,
                    "message": "Cannot record payment for a cancelled or voided order.",
                }

            # Verify the Xendit invoice actually belongs to this order (anti-spoofing)
            expected_prefix = f"WW-{order_number}-"
            if not str(invoice.get("external_id") or "").startswith(expected_prefix):
                logger.warning(
                    "[XENDIT] External ID mismatch: expected prefix '%s', got '%s'",
                    expected_prefix,
                    invoice.get("external_id"),
                )
                return {
                    "ok": False,
                    "paid": False,
                    "message": "Xendit invoice does not match the selected order.",
                }

            exact_amount = Decimal(str(order["total_amount"])).quantize(
                CENT, rounding=ROUND_HALF_UP
            )
            if exact_amount <= Decimal("0.00"):
                return {
                    "ok": False,
                    "paid": False,
                    "message": "Order total must be greater than PHP 0.00 to record payment.",
                }

            # Verify paid amount matches or covers the exact order total
            paid_raw = invoice.get("paid_amount")
            if paid_raw is None:
                paid_raw = invoice.get("amount")
            paid_dec = _parse_money(paid_raw)
            if paid_dec is None or paid_dec < exact_amount:
                return {
                    "ok": False,
                    "paid": False,
                    "message": "Verified Xendit paid amount does not cover the order total.",
                }

            # Idempotency guard under row lock: succeed cleanly if already paid
            cursor.execute(
                """
                SELECT payment_id
                FROM payments
                WHERE order_id = %s AND payment_status = 'paid'
                LIMIT 1
                """,
                (order_id,),
            )
            existing_order_pay = cursor.fetchone()
            if existing_order_pay:
                _clear_pending_xendit_invoice(order_id)
                return {
                    "ok": True,
                    "paid": True,
                    "already_recorded": True,
                    "order_number": order_number,
                    "amount": exact_amount,
                    "message": f"Order {order_number} is already recorded as PAID.",
                }

            # Guard against reusing the same Xendit invoice ID on another order
            verified_ref = invoice["invoice_id"][:MAX_REFERENCE_LENGTH]
            cursor.execute(
                """
                SELECT payment_id
                FROM payments
                WHERE payment_status = 'paid'
                  AND transaction_reference = %s
                LIMIT 1
                """,
                (verified_ref,),
            )
            if cursor.fetchone():
                return {
                    "ok": False,
                    "paid": False,
                    "message": "This Xendit invoice was already linked to another payment.",
                }

            cursor.execute(
                """
                INSERT INTO payments
                (order_id, received_by, amount, payment_method,
                 payment_provider, transaction_reference,
                 payment_status, paid_at)
                VALUES (%s, %s, %s, 'gcash', 'xendit', %s, 'paid', NOW())
                """,
                (
                    order_id,
                    received_by,
                    exact_amount,
                    verified_ref,
                ),
            )
            created_payment_id = cursor.lastrowid

            # Apply Smart Order Lifecycle
            if current_status == "ready":
                cursor.execute(
                    """
                    UPDATE orders
                    SET status = 'completed', claimed_at = NOW()
                    WHERE order_id = %s
                    """,
                    (order_id,),
                )
                auto_completed = True
            else:
                remaining_status = current_status
    except mysql.connector.IntegrityError as exc:
        logger.warning(
            "[XENDIT] Integrity conflict recording payment for order_id=%s: %s",
            order_id,
            exc,
        )
        if exc.errno == 1062:
            return {
                "ok": False,
                "paid": False,
                "message": "This Xendit invoice was already recorded for a payment.",
            }
        return {
            "ok": False,
            "paid": False,
            "message": "Could not record Xendit payment due to a database conflict.",
        }

    _clear_pending_xendit_invoice(order_id)

    lifecycle_note = (
        "Order auto-completed on pickup"
        if auto_completed
        else f"Advance payment recorded (order remains {remaining_status.upper()})"
    )
    _log_audit(
        action="Xendit Payment Recorded",
        details=(
            f"PAY-{created_payment_id} for {order_number}: "
            f"PHP {exact_amount:.2f} via GCASH (XENDIT) | Invoice: {invoice['invoice_id']}. "
            f"{lifecycle_note}."
        ),
        entity_id=created_payment_id,
    )

    if auto_completed:
        success_msg = (
            f"GCash payment of ₱{exact_amount:,.2f} verified via Xendit for "
            f"{order_number} (Marked COMPLETED)!"
        )
    else:
        status_label = remaining_status.upper() or "ACTIVE"
        success_msg = (
            f"Advance GCash payment of ₱{exact_amount:,.2f} verified via Xendit for "
            f"{order_number}! Order stays {status_label} until ready."
        )

    return {
        "ok": True,
        "paid": True,
        "already_recorded": False,
        "payment_id": created_payment_id,
        "order_number": order_number,
        "amount": exact_amount,
        "auto_completed": auto_completed,
        "message": success_msg,
    }


@bp.route("/payments", methods=["GET", "POST"])
@login_required
def payments():
    """
    GET:  Lists unpaid active orders, recent payment history enriched with
          batch-fetched itemized line details and HMAC-signed public receipt
          URLs, Xendit availability flag, and optional Shop GCash QR URL.
    POST: Processes Manual Cash & Manual GCash payments using row-level
          locking, exact Decimal math, duplicate GCash reference guards,
          Smart Lifecycle updates, and security audit logging.
    """
    if request.method == "POST":
        try:
            order_id = int(request.form.get("order_id", ""))
        except (TypeError, ValueError):
            flash("Please select a valid order to pay.", "error")
            return redirect(url_for("payments.payments"))

        payment_method = (request.form.get("payment_method") or "").strip().lower()
        if payment_method not in ALLOWED_PAYMENT_METHODS:
            flash("Please select Cash or GCash as the payment method.", "error")
            return redirect(url_for("payments.payments"))

        raw_ref = (request.form.get("transaction_reference") or "").strip()
        if payment_method == "gcash":
            if not raw_ref:
                flash("Please enter the GCash reference number.", "error")
                return redirect(url_for("payments.payments"))
            if len(raw_ref) > MAX_REFERENCE_LENGTH:
                flash(
                    f"GCash reference number must not exceed {MAX_REFERENCE_LENGTH} characters.",
                    "error",
                )
                return redirect(url_for("payments.payments"))
            transaction_reference = raw_ref
        else:
            # Always keep reference empty for Cash transactions
            transaction_reference = None

        received_by = session.get("user_id")
        created_payment_id = None
        order_number = ""
        exact_amount = Decimal("0.00")
        change_due = Decimal("0.00")
        auto_completed = False
        remaining_status = ""

        try:
            with get_db_cursor(commit=True) as cursor:
                # Lock target order row to prevent concurrent double payments
                cursor.execute(
                    """
                    SELECT order_id, order_number, total_amount, status
                    FROM orders
                    WHERE order_id = %s
                    LIMIT 1
                    FOR UPDATE
                    """,
                    (order_id,),
                )
                order = cursor.fetchone()

                if not order:
                    flash("Order not found.", "error")
                    return redirect(url_for("payments.payments"))

                order_number = order["order_number"]
                current_status = (order.get("status") or "").strip().lower()

                if current_status in BLOCKED_ORDER_STATUSES:
                    flash("Cannot process payment for a cancelled or voided order.", "error")
                    return redirect(url_for("payments.payments"))

                cursor.execute(
                    """
                    SELECT payment_id
                    FROM payments
                    WHERE order_id = %s AND payment_status = 'paid'
                    LIMIT 1
                    """,
                    (order_id,),
                )
                if cursor.fetchone():
                    flash(f"Order {order_number} has already been paid.", "error")
                    return redirect(url_for("payments.payments"))

                # Prevent accidental or fraudulent reuse of an existing GCash reference number
                if payment_method == "gcash" and transaction_reference:
                    cursor.execute(
                        """
                        SELECT p.payment_id, o.order_number
                        FROM payments p
                        JOIN orders o ON p.order_id = o.order_id
                        WHERE p.payment_status = 'paid'
                          AND LOWER(p.payment_method) = 'gcash'
                          AND LOWER(TRIM(p.transaction_reference)) = LOWER(%s)
                        LIMIT 1
                        """,
                        (transaction_reference,),
                    )
                    dup_ref = cursor.fetchone()
                    if dup_ref:
                        flash(
                            f"GCash reference '{transaction_reference}' was already used "
                            f"for order {dup_ref['order_number']}. Please verify the receipt.",
                            "error",
                        )
                        return redirect(url_for("payments.payments"))

                exact_amount = Decimal(str(order["total_amount"])).quantize(
                    CENT, rounding=ROUND_HALF_UP
                )
                if exact_amount <= Decimal("0.00"):
                    flash(
                        "Order total must be greater than ₱0.00 to record payment.",
                        "error",
                    )
                    return redirect(url_for("payments.payments"))

                # Validate Amount Received using exact finite Decimal arithmetic
                raw_received = request.form.get("amount_tendered", "")
                amount_received = _parse_money(raw_received, fallback=exact_amount)
                if amount_received is None:
                    flash("Please enter a valid amount received.", "error")
                    return redirect(url_for("payments.payments"))

                if amount_received < exact_amount:
                    flash(
                        f"Amount received (₱{amount_received:,.2f}) is less than the "
                        f"order total (₱{exact_amount:,.2f}).",
                        "error",
                    )
                    return redirect(url_for("payments.payments"))

                change_due = (amount_received - exact_amount).quantize(
                    CENT, rounding=ROUND_HALF_UP
                )

                # Record the exact order price in payments.amount for 100% accurate Sales Analytics
                cursor.execute(
                    """
                    INSERT INTO payments
                    (order_id, received_by, amount, payment_method,
                     payment_provider, transaction_reference,
                     payment_status, paid_at)
                    VALUES (%s, %s, %s, %s, 'manual', %s, 'paid', NOW())
                    """,
                    (
                        order_id,
                        received_by,
                        exact_amount,
                        payment_method,
                        transaction_reference,
                    ),
                )
                created_payment_id = cursor.lastrowid

                # Smart Lifecycle:
                # - If order is already 'ready', paying claims & completes it automatically.
                # - If 'pending' or 'in process', keep washing status intact (advance payment).
                if current_status == "ready":
                    cursor.execute(
                        """
                        UPDATE orders
                        SET status = 'completed', claimed_at = NOW()
                        WHERE order_id = %s
                        """,
                        (order_id,),
                    )
                    auto_completed = True
                else:
                    remaining_status = current_status
        except mysql.connector.IntegrityError as exc:
            logger.warning(
                "[PAYMENTS] Integrity error recording manual payment for order_id=%s: %s",
                order_id,
                exc,
            )
            if exc.errno == 1062 and transaction_reference:
                flash(
                    f"Reference number '{transaction_reference}' has already been recorded. "
                    "Please verify the receipt.",
                    "error",
                )
            else:
                flash(
                    "Could not record payment due to a database conflict. Please refresh and try again.",
                    "error",
                )
            return redirect(url_for("payments.payments"))

        # Clear any stale pending Xendit checkout if the order was settled manually
        _clear_pending_xendit_invoice(order_id)

        ref_audit = f" | Ref: {transaction_reference}" if transaction_reference else ""
        lifecycle_note = (
            "Order auto-completed on pickup"
            if auto_completed
            else f"Advance payment recorded (order remains {remaining_status.upper()})"
        )
        _log_audit(
            action="Payment Recorded",
            details=(
                f"PAY-{created_payment_id} for {order_number}: "
                f"PHP {exact_amount:.2f} via {payment_method.upper()}{ref_audit}. "
                f"{lifecycle_note}."
            ),
            entity_id=created_payment_id,
        )

        if auto_completed:
            if payment_method == "cash" and change_due > Decimal("0.00"):
                flash(
                    f"Payment confirmed for {order_number} (Marked COMPLETED)! "
                    f"Change: ₱{change_due:,.2f}.",
                    "success",
                )
            else:
                flash(
                    f"Payment of ₱{exact_amount:,.2f} confirmed for {order_number} "
                    "(Marked COMPLETED)!",
                    "success",
                )
        else:
            status_label = remaining_status.upper() or "ACTIVE"
            if payment_method == "cash" and change_due > Decimal("0.00"):
                flash(
                    f"Advance payment confirmed for {order_number}! "
                    f"Order stays {status_label} until ready. Change: ₱{change_due:,.2f}.",
                    "success",
                )
            else:
                flash(
                    f"Advance payment of ₱{exact_amount:,.2f} confirmed for {order_number}! "
                    f"Order stays {status_label} until ready.",
                    "success",
                )

        return redirect(url_for("payments.payments"))

    # --- GET: Fetch Unpaid Orders, Enriched Paid Payment History & Shop GCash QR ---
    public_base_url = _resolve_public_base_url()

    with get_db_cursor() as cursor:
        cursor.execute(
            """
            SELECT
                o.order_id,
                o.order_number,
                o.total_amount,
                o.status AS order_status,
                c.first_name,
                c.last_name
            FROM orders o
            JOIN customers c ON o.customer_id = c.customer_id
            WHERE o.status IN ('pending', 'in process', 'ready')
              AND NOT EXISTS (
                  SELECT 1 FROM payments p
                  WHERE p.order_id = o.order_id AND p.payment_status = 'paid'
              )
            ORDER BY o.created_at ASC
            """
        )
        pending_orders = cursor.fetchall()

        cursor.execute(
            """
            SELECT
                p.payment_id,
                p.order_id,
                p.amount,
                p.payment_method,
                p.payment_provider,
                p.transaction_reference,
                p.payment_status,
                p.paid_at,
                o.order_number,
                o.total_weight_kg,
                o.status AS order_status,
                c.first_name,
                c.last_name,
                c.contact_number,
                u.first_name AS cashier_fname,
                u.last_name AS cashier_lname
            FROM payments p
            JOIN orders o     ON p.order_id    = o.order_id
            JOIN customers c  ON o.customer_id = c.customer_id
            LEFT JOIN users u ON p.received_by = u.user_id
            WHERE p.payment_status = 'paid'
            ORDER BY p.paid_at DESC
            LIMIT 200
            """
        )
        payments_list = cursor.fetchall()

        # Batch-load itemized services for all fetched payments (ONLY_FULL_GROUP_BY safe)
        items_by_order: dict[int, list[dict]] = {}
        if payments_list:
            paid_order_ids = list({row["order_id"] for row in payments_list})
            placeholders = ", ".join(["%s"] * len(paid_order_ids))
            cursor.execute(
                f"""
                SELECT
                    oi.order_id,
                    oi.service_name,
                    oi.quantity,
                    oi.unit_type,
                    oi.rate_applied,
                    oi.subtotal,
                    COALESCE(s.unit_label, oi.unit_type, 'kg') AS unit_label
                FROM order_items oi
                LEFT JOIN services s ON oi.service_id = s.service_id
                WHERE oi.order_id IN ({placeholders})
                ORDER BY oi.order_id DESC, oi.service_name ASC
                """,
                tuple(paid_order_ids),
            )
            for item in cursor.fetchall():
                items_by_order.setdefault(item["order_id"], []).append(item)

        for payment in payments_list:
            order_items = items_by_order.get(payment["order_id"], [])
            if order_items:
                serialized_items = [
                    {
                        "service_name": it["service_name"],
                        "quantity": _format_qty(it["quantity"]),
                        "unit_label": it.get("unit_label") or "kg",
                        "rate": f"{Decimal(str(it['rate_applied'] or 0)):.2f}",
                        "subtotal": f"{Decimal(str(it['subtotal'] or 0)):.2f}",
                        "min_charge_applied": is_minimum_charge_applied(
                            it["quantity"], it["rate_applied"], it["subtotal"]
                        ),
                    }
                    for it in order_items
                ]
                payment["service_name"] = ", ".join(
                    it["service_name"] for it in order_items
                )
                payment["qty_summary"] = " + ".join(
                    f"{_format_qty(it['quantity'])} {it.get('unit_label') or 'kg'}"
                    for it in order_items
                )
            else:
                fallback_qty = _format_qty(payment.get("total_weight_kg"))
                fallback_sub = f"{Decimal(str(payment.get('amount') or 0)):.2f}"
                serialized_items = [
                    {
                        "service_name": "Laundry Service",
                        "quantity": fallback_qty,
                        "unit_label": "kg",
                        "rate": fallback_sub,
                        "subtotal": fallback_sub,
                    }
                ]
                payment["service_name"] = "Laundry Service"
                payment["qty_summary"] = f"{fallback_qty} kg"

            payment["items"] = serialized_items
            payment["items_json"] = json.dumps(serialized_items)

            # Build tamper-proof signed public E-Receipt URL for QR scanning
            sig = _generate_receipt_signature(
                payment["order_number"], payment["payment_id"]
            )
            receipt_path = url_for(
                "payments.public_receipt",
                order_number=payment["order_number"],
                sig=sig,
            )
            payment["receipt_url"] = f"{public_base_url}{receipt_path}"

        gcash_qr_url = _resolve_shop_gcash_qr_url(cursor)

    return render_template(
        "dashboard/payments.html",
        pending_orders=pending_orders,
        payments=payments_list,
        gcash_qr_url=gcash_qr_url,
        xendit_enabled=is_xendit_configured(),
    )


@bp.route("/payments/xendit/create", methods=["POST"])
@login_required
def xendit_create_checkout():
    """
    Creates a live Xendit GCash-only Hosted Invoice for an unpaid order and
    returns JSON containing the checkout URL and invoice ID for the modal.
    """
    if not is_xendit_configured():
        return (
            jsonify(
                {
                    "ok": False,
                    "message": "Xendit is not configured. Add XENDIT_SECRET_KEY in .env or use Manual GCash.",
                }
            ),
            503,
        )

    payload = request.get_json(silent=True) or request.form
    try:
        order_id = int(payload.get("order_id", ""))
    except (TypeError, ValueError):
        return jsonify({"ok": False, "message": "Please select a valid unpaid order."}), 400

    with get_db_cursor() as cursor:
        cursor.execute(
            """
            SELECT
                o.order_id,
                o.order_number,
                o.total_amount,
                o.status,
                c.first_name,
                c.last_name,
                c.contact_number
            FROM orders o
            JOIN customers c ON o.customer_id = c.customer_id
            WHERE o.order_id = %s
            LIMIT 1
            """,
            (order_id,),
        )
        order = cursor.fetchone()

        if not order:
            return jsonify({"ok": False, "message": "Order not found."}), 404

        current_status = (order.get("status") or "").strip().lower()
        if current_status in BLOCKED_ORDER_STATUSES:
            return (
                jsonify(
                    {
                        "ok": False,
                        "message": "Cannot create a payment link for a cancelled or voided order.",
                    }
                ),
                400,
            )

        cursor.execute(
            """
            SELECT payment_id
            FROM payments
            WHERE order_id = %s AND payment_status = 'paid'
            LIMIT 1
            """,
            (order_id,),
        )
        if cursor.fetchone():
            return (
                jsonify(
                    {
                        "ok": False,
                        "message": f"Order {order['order_number']} has already been paid.",
                    }
                ),
                409,
            )

        cursor.execute(
            """
            SELECT
                oi.service_name,
                oi.quantity,
                oi.subtotal,
                COALESCE(s.unit_label, oi.unit_type, 'kg') AS unit_label
            FROM order_items oi
            LEFT JOIN services s ON oi.service_id = s.service_id
            WHERE oi.order_id = %s
            ORDER BY oi.service_name ASC
            """,
            (order_id,),
        )
        raw_items = cursor.fetchall()

    formatted_items = [
        {
            "service_name": it["service_name"],
            "quantity": _format_qty(it["quantity"]),
            "unit_label": it.get("unit_label") or "kg",
            "subtotal": str(it.get("subtotal") or "0.00"),
        }
        for it in raw_items
    ]

    exact_amount = Decimal(str(order["total_amount"])).quantize(
        CENT, rounding=ROUND_HALF_UP
    )
    if exact_amount <= Decimal("0.00"):
        return (
            jsonify(
                {
                    "ok": False,
                    "message": "Order total must be greater than PHP 0.00 for Xendit checkout.",
                }
            ),
            400,
        )

    customer_name = f"{order['first_name']} {order['last_name']}".strip()
    public_base_url = _resolve_public_base_url()

    success_url = (
        f"{public_base_url}"
        f"{url_for('payments.xendit_callback', order_id=order_id, result='success')}"
    )
    failure_url = (
        f"{public_base_url}"
        f"{url_for('payments.xendit_callback', order_id=order_id, result='failed')}"
    )

    try:
        invoice = create_gcash_invoice(
            order_number=order["order_number"],
            amount=exact_amount,
            success_redirect_url=success_url,
            failure_redirect_url=failure_url,
            customer_name=customer_name,
            customer_phone=order.get("contact_number") or "",
            items=formatted_items,
        )
    except XenditError as exc:
        return jsonify({"ok": False, "message": str(exc)}), 502

    _remember_pending_xendit_invoice(order_id, invoice["invoice_id"])

    return jsonify(
        {
            "ok": True,
            "order_id": order_id,
            "order_number": order["order_number"],
            "customer_name": customer_name,
            "amount_formatted": f"₱{exact_amount:,.2f}",
            "invoice_id": invoice["invoice_id"],
            "invoice_url": invoice["invoice_url"],
            "expiry_date": invoice["expiry_date"],
        }
    )


@bp.route("/payments/xendit/verify", methods=["POST"])
@login_required
def xendit_verify_checkout():
    """
    Server-side verification endpoint called by the cashier modal's
    'Verify & Confirm Payment' button (especially useful after a customer
    scans and pays the Xendit QR code on their own mobile phone).
    """
    payload = request.get_json(silent=True) or request.form
    try:
        order_id = int(payload.get("order_id", ""))
    except (TypeError, ValueError):
        return jsonify({"ok": False, "paid": False, "message": "Invalid order ID."}), 400

    invoice_id = str(payload.get("invoice_id") or "").strip()
    if not invoice_id:
        invoice_id = _get_pending_xendit_invoice(order_id)

    if not invoice_id:
        return (
            jsonify(
                {
                    "ok": False,
                    "paid": False,
                    "message": "No active Xendit invoice found for this order.",
                }
            ),
            400,
        )

    try:
        result = _finalize_xendit_payment(order_id, invoice_id)
    except XenditError as exc:
        return jsonify({"ok": False, "paid": False, "message": str(exc)}), 502

    if result.get("paid"):
        flash(result["message"], "success")
        return jsonify(
            {
                "ok": True,
                "paid": True,
                "message": result["message"],
                "redirect_url": url_for("payments.payments"),
            }
        )

    status_code = 200 if result.get("ok") else 400
    return jsonify(result), status_code


@bp.route("/payments/xendit/callback/<int:order_id>", methods=["GET"])
@login_required
def xendit_callback(order_id: int):
    """
    Handles browser redirects returning from Xendit's Hosted GCash Checkout.
    Never trusts the query string alone—always performs a live server-side
    GET /v2/invoices/{id} check before recording any payment.
    """
    result_flag = (request.args.get("result") or "").strip().lower()
    if result_flag == "failed":
        _clear_pending_xendit_invoice(order_id)
        flash(
            "Xendit GCash checkout was cancelled or expired. You may retry or use Manual GCash.",
            "error",
        )
        return redirect(url_for("payments.payments", order_id=order_id))

    invoice_id = (
        (request.args.get("invoice_id") or "").strip()
        or _get_pending_xendit_invoice(order_id)
    )

    if not invoice_id:
        flash(
            "Could not locate the pending Xendit session for this order. Please verify or retry checkout.",
            "error",
        )
        return redirect(url_for("payments.payments", order_id=order_id))

    try:
        outcome = _finalize_xendit_payment(order_id, invoice_id)
    except XenditError as exc:
        flash(str(exc), "error")
        return redirect(url_for("payments.payments", order_id=order_id))

    if outcome.get("paid"):
        flash(outcome["message"], "success")
        return redirect(url_for("payments.payments"))

    flash(outcome.get("message") or "Payment is not confirmed yet.", "error")
    return redirect(url_for("payments.payments", order_id=order_id))


@bp.route("/receipt/<string:order_number>", methods=["GET"])
def public_receipt(order_number):
    """
    Public mobile-friendly Official E-Receipt page accessed when customers scan
    the Payment Verification QR Code. Protected by an HMAC-SHA256 signature
    (?sig=...) so order numbers cannot be enumerated or forged.
    """
    clean_order_num = (order_number or "").strip()[:64]
    provided_sig = (request.args.get("sig") or "").strip()

    if not clean_order_num or not provided_sig:
        return (
            render_template("public_receipt.html", is_valid=False, receipt=None),
            404,
        )

    with get_db_cursor() as cursor:
        cursor.execute(
            """
            SELECT
                p.payment_id,
                p.order_id,
                p.amount,
                p.payment_method,
                p.payment_provider,
                p.transaction_reference,
                p.payment_status,
                p.paid_at,
                o.order_number,
                o.total_weight_kg,
                o.status AS order_status,
                c.first_name,
                c.last_name,
                c.contact_number,
                u.first_name AS cashier_fname,
                u.last_name AS cashier_lname
            FROM payments p
            JOIN orders o     ON p.order_id    = o.order_id
            JOIN customers c  ON o.customer_id = c.customer_id
            LEFT JOIN users u ON p.received_by = u.user_id
            WHERE o.order_number = %s
              AND p.payment_status = 'paid'
            ORDER BY p.paid_at DESC
            LIMIT 1
            """,
            (clean_order_num,),
        )
        row = cursor.fetchone()

        if not row or not _verify_receipt_signature(
            row["order_number"], row["payment_id"], provided_sig
        ):
            return (
                render_template("public_receipt.html", is_valid=False, receipt=None),
                404,
            )

        cursor.execute(
            """
            SELECT
                oi.service_name,
                oi.quantity,
                oi.unit_type,
                oi.rate_applied,
                oi.subtotal,
                COALESCE(s.unit_label, oi.unit_type, 'kg') AS unit_label
            FROM order_items oi
            LEFT JOIN services s ON oi.service_id = s.service_id
            WHERE oi.order_id = %s
            ORDER BY oi.service_name ASC
            """,
            (row["order_id"],),
        )
        item_rows = cursor.fetchall()

    if item_rows:
        formatted_items = [
            {
                "service_name": it["service_name"],
                "quantity": _format_qty(it["quantity"]),
                "unit_label": it.get("unit_label") or "kg",
                "rate_formatted": f"₱{Decimal(str(it['rate_applied'] or 0)):,.2f}",
                "subtotal_formatted": f"₱{Decimal(str(it['subtotal'] or 0)):,.2f}",
                "min_charge_applied": is_minimum_charge_applied(
                    it["quantity"], it["rate_applied"], it["subtotal"]
                ),
            }
            for it in item_rows
        ]
    else:
        fallback_amt = Decimal(str(row.get("amount") or 0))
        formatted_items = [
            {
                "service_name": "Laundry Service",
                "quantity": _format_qty(row.get("total_weight_kg")),
                "unit_label": "kg",
                "rate_formatted": f"₱{fallback_amt:,.2f}",
                "subtotal_formatted": f"₱{fallback_amt:,.2f}",
            }
        ]

    cashier_name = (
        f"{row.get('cashier_fname') or 'Staff'} {row.get('cashier_lname') or ''}"
    ).strip()
    amount_dec = Decimal(str(row.get("amount") or 0)).quantize(
        CENT, rounding=ROUND_HALF_UP
    )

    receipt_data = {
        "receipt_id": f"PAY-{row['payment_id']}",
        "order_number": row["order_number"],
        "date_paid": (
            row["paid_at"].strftime("%b %d, %Y • %I:%M %p")
            if row.get("paid_at")
            else "N/A"
        ),
        "customer_name": f"{row['first_name']} {row['last_name']}".strip(),
        "masked_phone": _mask_phone(row.get("contact_number") or ""),
        "payment_method": (row.get("payment_method") or "CASH").upper(),
        "transaction_reference": row.get("transaction_reference") or "N/A",
        "order_status": (row.get("order_status") or "paid").upper(),
        "cashier_name": cashier_name,
        "total_formatted": f"₱{amount_dec:,.2f}",
        "items": formatted_items,
    }

    return render_template("public_receipt.html", is_valid=True, receipt=receipt_data)