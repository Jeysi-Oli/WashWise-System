"""
MODULE: app/routes/orders.py
DESCRIPTION: Manage laundry order creation with live shop-wide & per-service
             dynamic pricing rules, status transitions, on-the-spot Owner
             Override cancellation RBAC, audit logging, and SMS E-Receipts.
"""

import json
import logging
import random
import re
import threading
import time
from datetime import datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

import mysql.connector
from flask import (
    Blueprint,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash

from app.db import get_db_cursor
from app.pricing import (
    calculate_line_subtotal,
    get_pricing_settings,
    get_service_pricing_overrides,
    resolve_service_pricing,
)
from app.utils import login_required

logger = logging.getLogger(__name__)

bp = Blueprint("orders", __name__)

MAX_ORDER_QTY = Decimal("500")
MAX_ITEMS_PER_ORDER = 20
MAX_NOTES_LENGTH = 500
MAX_CANCEL_REASON_LENGTH = 250
MIN_CANCEL_REASON_LENGTH = 3
CANCELLATION_REASON_DB_LENGTH = 255
CENT = Decimal("0.01")

# On-the-spot Owner Override brute-force protection
MAX_OVERRIDE_ATTEMPTS = 3
OVERRIDE_LOCKOUT_SECONDS = 60

VALID_STATUS_UPDATES = frozenset(
    {"in process", "ready", "completed", "cancelled", "voided"}
)
CANCEL_STATUSES = frozenset({"cancelled", "voided"})
TERMINAL_STATUSES = frozenset({"completed", "cancelled", "voided"})
WHOLE_UNIT_SERVICE_TYPES = frozenset({"per_piece", "fixed"})
DEFAULT_SMS_TEMPLATE = (
    "Your laundry order at BM's Laundry Shop is now ready for pickup. Thank you!"
)


class _OverrideRateLimiter:
    """Thread-safe in-memory rate limiter for Staff -> Owner override attempts."""

    def __init__(self):
        self._lock = threading.Lock()
        self._records: dict[str, dict] = {}

    def _prune_stale(self, now: float) -> None:
        """Removes expired records to keep memory usage bounded."""
        stale_keys = [
            key
            for key, entry in self._records.items()
            if entry["lockout_until"] <= now and (now - entry["last_attempt"]) > 900
        ]
        for key in stale_keys:
            self._records.pop(key, None)

    def get_remaining_lockout(self, key: str) -> int:
        """Returns remaining lockout seconds for the key, or 0 if not locked."""
        now = time.time()
        with self._lock:
            entry = self._records.get(key)
            if not entry:
                return 0
            remaining = entry["lockout_until"] - now
            if remaining > 0:
                return int(remaining) + 1
            if entry["lockout_until"] > 0:
                self._records.pop(key, None)
            return 0

    def record_failure(
        self, key: str, max_attempts: int, lockout_seconds: int
    ) -> tuple[bool, int]:
        """
        Increments the failure counter and activates cooldown on threshold.

        Returns:
            tuple[bool, int]: (is_now_locked, remaining_attempts_before_lockout)
        """
        now = time.time()
        with self._lock:
            if len(self._records) > 1000:
                self._prune_stale(now)

            entry = self._records.get(key)
            if not entry or (now - entry["last_attempt"]) > 900:
                entry = {"count": 0, "lockout_until": 0.0, "last_attempt": now}

            entry["count"] += 1
            entry["last_attempt"] = now

            if entry["count"] >= max_attempts:
                entry["lockout_until"] = now + lockout_seconds
                self._records[key] = entry
                return True, 0

            self._records[key] = entry
            return False, max_attempts - entry["count"]

    def reset(self, key: str) -> None:
        """Clears failure history after a successful Owner override."""
        with self._lock:
            self._records.pop(key, None)


_OVERRIDE_LIMITER = _OverrideRateLimiter()


def _get_client_ip() -> str:
    """Returns the client IP address for security audit logging."""
    return (request.remote_addr or "127.0.0.1").strip()[:45]


def _wants_json_response() -> bool:
    """Detects whether the client expects a JSON response (AJAX modal submission)."""
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return True
    if request.is_json:
        return True
    return (
        request.accept_mimetypes["application/json"]
        > request.accept_mimetypes["text/html"]
    )


def _status_response(
    ok: bool,
    message: str,
    category: str = "success",
    http_status: int = 200,
    extra: dict | None = None,
):
    """
    Returns JSON for AJAX modal requests (queuing a flash banner on success so
    the reloaded page displays confirmation) or a standard redirect otherwise.
    """
    if _wants_json_response():
        if ok:
            flash(message, category)
        payload = {"ok": ok, "message": message, "category": category}
        if extra:
            payload.update(extra)
        response = jsonify(payload)
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, private"
        return response, http_status

    flash(message, category)
    return redirect(url_for("orders.orders"))


def _format_wait_time(seconds: int) -> str:
    """Formats a duration in seconds as a concise countdown string."""
    mins, secs = divmod(max(1, int(seconds)), 60)
    if mins > 0:
        return f"{mins}m {secs}s"
    return f"{secs}s"


def _generate_order_number() -> str:
    """Produces a unique tracking number: ORD-YYYYMMDD-HHMMSS-RRR."""
    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    return f"ORD-{ts}-{random.randint(100, 999)}"


def _format_qty(value) -> str:
    """Formats a numeric quantity without unnecessary trailing zeroes (e.g., 2.00 -> '2', 1.20 -> '1.2')."""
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


def _parse_item_quantity(
    raw_qty, service_type: str = "per_kg"
) -> tuple[Decimal | None, str | None]:
    """
    Validates a line-item quantity using exact Decimal arithmetic.

    Rules:
    - All services: finite value strictly > 0 and <= MAX_ORDER_QTY (500).
    - per_kg: accepts decimals rounded to 2 decimal places (e.g., 1, 1.1, 1.25).
    - per_piece / fixed: strictly enforces whole numbers (e.g., 1, 2, 3).

    Returns:
        tuple[Decimal | None, str | None]: (parsed_decimal, error_reason)
    """
    raw_str = str(raw_qty if raw_qty is not None else "").strip()
    if not raw_str:
        return None, "Quantity is required."

    try:
        parsed = Decimal(raw_str)
    except InvalidOperation:
        return None, "Quantity must be a valid number."

    if not parsed.is_finite() or parsed <= Decimal("0") or parsed > MAX_ORDER_QTY:
        return (
            None,
            f"Weight or quantity must be greater than zero (max {int(MAX_ORDER_QTY)}).",
        )

    clean_type = (service_type or "per_kg").strip().lower()
    if clean_type in WHOLE_UNIT_SERVICE_TYPES:
        if parsed != parsed.to_integral_value():
            return (
                None,
                "Per-piece and fixed services require whole numbers only (e.g., 1, 2, 3).",
            )
        return parsed.to_integral_value(), None

    rounded = parsed.quantize(CENT, rounding=ROUND_HALF_UP)
    if rounded <= Decimal("0"):
        return None, "Weight must be at least 0.01 kg."
    return rounded, None


def _extract_requested_items(form_data) -> tuple[list[tuple[int, str]] | None, str | None]:
    """
    Extracts requested (service_id, raw_quantity) entries from either the
    multi-service JSON cart (`order_items_json`) or single-item form inputs.
    """
    raw_cart = (form_data.get("order_items_json") or "").strip()

    if raw_cart:
        try:
            payload = json.loads(raw_cart)
        except json.JSONDecodeError:
            return None, "Invalid order items payload. Please refresh and try again."

        if not isinstance(payload, list) or not payload:
            return None, "Please add at least one laundry service to the order."

        if len(payload) > MAX_ITEMS_PER_ORDER:
            return (
                None,
                f"An order can contain up to {MAX_ITEMS_PER_ORDER} service items at once.",
            )

        extracted: list[tuple[int, str]] = []
        for entry in payload:
            if not isinstance(entry, dict):
                return None, "Invalid service entry detected in the order cart."
            try:
                sid = int(entry.get("service_id", ""))
            except (TypeError, ValueError):
                return None, "One of the selected laundry services is invalid."
            extracted.append((sid, str(entry.get("quantity", "")).strip()))

        return extracted, None

    # Fallback: single-service submission without explicit cart JSON
    try:
        single_sid = int(form_data.get("service_id", ""))
    except (TypeError, ValueError):
        return None, "Please select a valid laundry service."

    single_qty = (form_data.get("weight_kg") or "").strip()
    return [(single_sid, single_qty)], None


def _clean_phone_for_sms(raw_phone: str) -> str:
    """Strips formatting characters from stored phone numbers before SMS dispatch."""
    return re.sub(r"[\s\-().]+", "", (raw_phone or "").strip())


def _verify_owner_override(
    identifier: str, password: str
) -> tuple[dict | None, str]:
    """
    Verifies an active Owner account's username/email and password without
    modifying the currently logged-in Staff member's session.

    Returns:
        tuple[dict | None, str]: (verified_owner_row, audit_failure_reason)
    """
    clean_id = (identifier or "").strip()
    if not clean_id or not password:
        return None, "Missing Owner identifier or password."

    with get_db_cursor() as cursor:
        cursor.execute(
            """
            SELECT user_id, first_name, last_name, username, email, password, role, is_active
            FROM users
            WHERE username = %s OR LOWER(email) = LOWER(%s)
            LIMIT 1
            """,
            (clean_id, clean_id),
        )
        candidate = cursor.fetchone()

    if not candidate:
        return None, f"Unknown account '{clean_id}' used in override attempt."

    if not candidate.get("is_active"):
        return None, f"Inactive account '{candidate['username']}' rejected for override."

    if candidate.get("role") != "Owner":
        return (
            None,
            f"Non-Owner account '{candidate['username']}' (role={candidate.get('role')}) rejected for override.",
        )

    if not candidate.get("password") or not check_password_hash(
        candidate["password"], password
    ):
        return None, f"Wrong password for Owner account '{candidate['username']}'."

    return {
        "user_id": int(candidate["user_id"]),
        "username": candidate["username"],
        "full_name": f"{candidate['first_name']} {candidate['last_name']}".strip(),
    }, ""


def _log_audit(
    action: str,
    status: str = "success",
    details: str = "",
    entity_id=None,
    extra_data: dict | None = None,
) -> None:
    """Records order lifecycle and Owner Override events in the audit_log table."""
    actor_id = session.get("user_id")
    ip = _get_client_ip()
    ua = (
        request.user_agent.string[:255]
        if request.user_agent and request.user_agent.string
        else None
    )

    payload = {"status": status, "details": details}
    if extra_data:
        payload.update(extra_data)

    try:
        with get_db_cursor(commit=True) as cursor:
            cursor.execute(
                """
                INSERT INTO audit_log
                (user_id, action, entity_type, entity_id, ip_address, user_agent, new_values)
                VALUES (%s, %s, 'orders', %s, %s, %s, %s)
                """,
                (
                    actor_id,
                    action[:50],
                    entity_id,
                    ip,
                    ua,
                    json.dumps(payload),
                ),
            )
    except Exception as exc:
        logger.error("[AUDIT LOG] Failed to record order action '%s': %s", action, exc)


@bp.route("/orders", methods=["GET", "POST"])
@login_required
def orders():
    """
    GET:  Lists active customers, active services enriched with resolved
          per-service minimum-charge rules, live shop pricing rules, and recent
          orders with batch-fetched itemized line details and payment flags.
    POST: Validates customer, service cart items, and type-aware quantities,
          persists master order + order_items rows using live shop-wide &
          per-service pricing overrides with exact Decimal math, records an
          audit entry, and optionally redirects to Payments.
    """
    if request.method == "POST":
        try:
            customer_id = int(request.form.get("customer_id", ""))
        except (TypeError, ValueError):
            flash("Please select a valid customer.", "error")
            return redirect(url_for("orders.orders"))

        raw_items, parse_err = _extract_requested_items(request.form)
        if parse_err or not raw_items:
            flash(parse_err or "Please select a valid laundry service.", "error")
            return redirect(url_for("orders.orders"))

        notes = request.form.get("notes", "").strip() or None
        if notes and len(notes) > MAX_NOTES_LENGTH:
            flash(f"Notes must not exceed {MAX_NOTES_LENGTH} characters.", "error")
            return redirect(url_for("orders.orders"))

        submit_action = (request.form.get("submit_action") or "place_order").strip().lower()
        user_id = session.get("user_id")
        order_number = None
        created_order_id = None
        audit_summary = ""

        unique_service_ids = list(dict.fromkeys(sid for sid, _ in raw_items))

        for attempt in range(3):
            candidate = _generate_order_number()
            try:
                with get_db_cursor(commit=True) as cursor:
                    # 1. Verify selected customer is active
                    cursor.execute(
                        """
                        SELECT customer_id, first_name, last_name
                        FROM customers
                        WHERE customer_id = %s AND is_active = TRUE
                        LIMIT 1
                        """,
                        (customer_id,),
                    )
                    customer_row = cursor.fetchone()
                    if not customer_row:
                        flash(
                            "Selected customer is no longer active or does not exist.",
                            "error",
                        )
                        return redirect(url_for("orders.orders"))

                    # 2. Fetch authoritative active service records in a single batch query
                    placeholders = ", ".join(["%s"] * len(unique_service_ids))
                    cursor.execute(
                        f"""
                        SELECT service_id, service_name, service_type, price, unit_label
                        FROM services
                        WHERE is_active = TRUE AND service_id IN ({placeholders})
                        """,
                        tuple(unique_service_ids),
                    )
                    service_map = {row["service_id"]: row for row in cursor.fetchall()}

                    if len(service_map) != len(unique_service_ids):
                        flash(
                            "One or more selected services are no longer available.",
                            "error",
                        )
                        return redirect(url_for("orders.orders"))

                    # 3. Validate each quantity by service type and merge duplicate services
                    merged_quantities: dict[int, Decimal] = {}
                    for sid, raw_qty in raw_items:
                        svc = service_map[sid]
                        parsed_qty, qty_err = _parse_item_quantity(
                            raw_qty, svc.get("service_type") or "per_kg"
                        )
                        if qty_err or parsed_qty is None:
                            flash(f"{svc['service_name']}: {qty_err}", "error")
                            return redirect(url_for("orders.orders"))

                        combined_qty = merged_quantities.get(sid, Decimal("0")) + parsed_qty
                        if combined_qty > MAX_ORDER_QTY:
                            flash(
                                f"{svc['service_name']}: Total quantity cannot exceed {int(MAX_ORDER_QTY)}.",
                                "error",
                            )
                            return redirect(url_for("orders.orders"))
                        merged_quantities[sid] = combined_qty

                    # 4. Build exact Decimal line-item snapshots using live shop & per-service rules
                    pricing_rules = get_pricing_settings(cursor)
                    service_overrides = get_service_pricing_overrides(cursor)
                    prepared_items = []
                    grand_total = Decimal("0.00")
                    total_qty_sum = Decimal("0.00")
                    summary_parts = []

                    for sid, qty_dec in merged_quantities.items():
                        svc = service_map[sid]
                        svc_type = (svc.get("service_type") or "per_kg").strip().lower()
                        rate_dec = Decimal(str(svc["price"])).quantize(
                            CENT, rounding=ROUND_HALF_UP
                        )
                        # Checks per-service override first ('custom' / 'none'), else shop default
                        line_subtotal = calculate_line_subtotal(
                            qty_dec,
                            rate_dec,
                            svc_type,
                            pricing_rules,
                            service_id=sid,
                            service_overrides=service_overrides,
                        )

                        # Keep order_items.unit_type strictly aligned with the MySQL ENUM
                        unit_type = (
                            "piece" if svc_type in WHOLE_UNIT_SERVICE_TYPES else "kg"
                        )
                        display_unit = svc.get("unit_label") or unit_type

                        grand_total += line_subtotal
                        total_qty_sum += qty_dec
                        prepared_items.append(
                            (
                                sid,
                                svc["service_name"],
                                qty_dec,
                                unit_type,
                                rate_dec,
                                line_subtotal,
                            )
                        )
                        summary_parts.append(
                            f"{svc['service_name']} ({_format_qty(qty_dec)} {display_unit})"
                        )

                    # 5. Insert master order record and all itemized line items atomically
                    cursor.execute(
                        """
                        INSERT INTO orders
                        (order_number, customer_id, user_id, total_weight_kg,
                         subtotal_amount, discount_amount, total_amount,
                         status, notes)
                        VALUES (%s, %s, %s, %s, %s, 0, %s, 'pending', %s)
                        """,
                        (
                            candidate,
                            customer_id,
                            user_id,
                            total_qty_sum.quantize(CENT, rounding=ROUND_HALF_UP),
                            grand_total,
                            grand_total,
                            notes,
                        ),
                    )
                    created_order_id = cursor.lastrowid

                    cursor.executemany(
                        """
                        INSERT INTO order_items
                        (order_id, service_id, service_name, quantity,
                         unit_type, rate_applied, subtotal)
                        VALUES (%s, %s, %s, %s, %s, %s, %s)
                        """,
                        [
                            (
                                created_order_id,
                                sid,
                                svc_name,
                                qty_dec,
                                unit_type,
                                rate_dec,
                                line_subtotal,
                            )
                            for sid, svc_name, qty_dec, unit_type, rate_dec, line_subtotal in prepared_items
                        ],
                    )

                order_number = candidate
                audit_summary = (
                    f"Created {candidate} for {customer_row['first_name']} "
                    f"{customer_row['last_name']} — {', '.join(summary_parts)} "
                    f"(PHP {grand_total:.2f})."
                )
                break
            except mysql.connector.IntegrityError as exc:
                # Retry only on rare duplicate order_number collisions (MySQL errno 1062)
                if exc.errno == 1062 and attempt < 2:
                    continue
                logger.error("[ORDERS] Integrity error creating order: %s", exc)
                flash(
                    "Could not create the order due to a database conflict. Please retry.",
                    "error",
                )
                return redirect(url_for("orders.orders"))

        _log_audit(
            action="Order Created",
            details=audit_summary,
            entity_id=created_order_id,
        )

        # Express Drop-Off Payment Flow: jump straight to Payments with new order pre-selected
        if submit_action == "place_and_pay" and created_order_id:
            flash(
                f"Order {order_number} created! Select a payment method to record payment.",
                "success",
            )
            return redirect(url_for("payments.payments", order_id=created_order_id))

        flash(f"Order {order_number} created!", "success")
        return redirect(url_for("orders.orders"))

    # --- GET: Fetch Active Customers, Active Services, Live Pricing & Enriched Order List ---
    with get_db_cursor() as cursor:
        cursor.execute(
            """
            SELECT customer_id, first_name, last_name, contact_number
            FROM customers
            WHERE is_active = TRUE
            ORDER BY first_name ASC, last_name ASC
            """
        )
        customers_list = cursor.fetchall()

        cursor.execute(
            """
            SELECT service_id, service_name, service_type, price, unit_label
            FROM services
            WHERE is_active = TRUE
            ORDER BY service_name ASC
            """
        )
        services_list = cursor.fetchall()

        cursor.execute(
            """
            SELECT
                o.order_id,
                o.order_number,
                o.total_amount,
                o.status,
                o.created_at,
                o.total_weight_kg AS weight_kg,
                c.first_name,
                c.last_name,
                EXISTS(
                    SELECT 1 FROM payments p
                    WHERE p.order_id = o.order_id AND p.payment_status = 'paid'
                ) AS is_paid
            FROM orders o
            JOIN customers c ON o.customer_id = c.customer_id
            ORDER BY o.created_at DESC
            LIMIT 200
            """
        )
        orders_list = cursor.fetchall()

        # Batch-load line items for all fetched orders (avoids GROUP_CONCAT truncation & SQL 1055)
        items_by_order: dict[int, list[dict]] = {}
        if orders_list:
            order_ids = [row["order_id"] for row in orders_list]
            id_placeholders = ", ".join(["%s"] * len(order_ids))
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
                WHERE oi.order_id IN ({id_placeholders})
                ORDER BY oi.order_id DESC, oi.service_name ASC
                """,
                tuple(order_ids),
            )
            for item in cursor.fetchall():
                items_by_order.setdefault(item["order_id"], []).append(item)

        for order in orders_list:
            order_items = items_by_order.get(order["order_id"], [])
            order["items"] = order_items
            order["item_count"] = len(order_items)

            if order_items:
                order["service_name"] = ", ".join(
                    it["service_name"] for it in order_items
                )
                order["unit_label"] = order_items[0].get("unit_label") or "kg"
                order["qty_summary"] = " + ".join(
                    f"{_format_qty(it['quantity'])} {it.get('unit_label') or 'kg'}"
                    for it in order_items
                )
            else:
                order["service_name"] = "—"
                order["unit_label"] = "kg"
                order["qty_summary"] = f"{_format_qty(order.get('weight_kg'))} kg"

        # Load live shop-wide & per-service pricing rules so POS matches backend 100%
        pricing_rules = get_pricing_settings(cursor)
        service_overrides = get_service_pricing_overrides(cursor)

    # Enrich each service with its resolved minimum-charge rule for orders.html data-* attributes
    for svc in services_list:
        effective = resolve_service_pricing(
            service_id=svc["service_id"],
            service_type=svc.get("service_type") or "per_kg",
            pricing_config=pricing_rules,
            service_overrides=service_overrides,
        )
        svc["min_charge_enabled"] = effective["is_enabled"]
        svc["min_charge_str"] = effective["minimum_item_charge_str"]
        svc["min_charge_display"] = effective["minimum_item_charge_display"]
        svc["min_charge_mode"] = effective["mode"]

    return render_template(
        "dashboard/orders.html",
        customers=customers_list,
        services=services_list,
        orders=orders_list,
        pricing_rules=pricing_rules,
    )


@bp.route("/orders/update_status/<int:order_id>", methods=["POST"])
@login_required
def update_status(order_id):
    """
    Advances or cancels an order with:
    - Payment-gated completion
    - On-the-spot Owner Override RBAC (allows Staff to cancel with live Owner
      credential authorization without logging out the Staff session)
    - Mandatory cancellation reason & dual-actor security audit trail
    - Single-send TextBee SMS E-Receipt dispatch on first transition to 'ready'
    """
    new_status = (request.form.get("status") or "").strip().lower()
    actor_id = session.get("user_id")
    actor_role = session.get("role", "Staff")
    actor_name = (
        f"{session.get('first_name', '')} {session.get('last_name', '')}".strip()
        or "Team Member"
    )

    if new_status not in VALID_STATUS_UPDATES:
        return _status_response(
            False, "Please select a valid order status.", "error", 400
        )

    is_cancel_action = new_status in CANCEL_STATUSES
    cancel_reason = ""
    authorizing_owner = None

    # 1. Pre-fetch order state before running Owner credential checks so locked/missing
    #    orders fail fast without consuming override rate-limit attempts
    with get_db_cursor() as cursor:
        cursor.execute(
            """
            SELECT
                o.order_id,
                o.order_number,
                o.status,
                o.ready_at,
                EXISTS(
                    SELECT 1 FROM payments p
                    WHERE p.order_id = o.order_id AND p.payment_status = 'paid'
                ) AS is_paid
            FROM orders o
            WHERE o.order_id = %s
            LIMIT 1
            """,
            (order_id,),
        )
        order_snapshot = cursor.fetchone()

    if not order_snapshot:
        return _status_response(False, "Order not found.", "error", 404)

    current_status = (order_snapshot.get("status") or "").strip().lower()
    was_paid = bool(int(order_snapshot.get("is_paid") or 0))

    if current_status in TERMINAL_STATUSES:
        return _status_response(
            False,
            "This order is already completed or cancelled and cannot be modified.",
            "error",
            409,
        )

    if current_status == new_status:
        return _status_response(
            False,
            f"Order {order_snapshot['order_number']} is already marked as {new_status.upper()}.",
            "info",
            400,
        )

    # 2. Cancellation Reason & On-the-Spot Owner Override RBAC Verification
    if is_cancel_action:
        cancel_reason = (request.form.get("cancel_reason") or "").strip()
        if len(cancel_reason) < MIN_CANCEL_REASON_LENGTH:
            return _status_response(
                False,
                "Please enter a brief reason for cancelling this order (at least 3 characters).",
                "error",
                400,
                extra={"field": "cancel_reason"},
            )
        if len(cancel_reason) > MAX_CANCEL_REASON_LENGTH:
            return _status_response(
                False,
                f"Cancellation reason must not exceed {MAX_CANCEL_REASON_LENGTH} characters.",
                "error",
                400,
                extra={"field": "cancel_reason"},
            )

        # Staff must present live active Owner credentials (Staff session stays untouched)
        if actor_role != "Owner":
            limiter_key = f"override:{actor_id}:{_get_client_ip()}"
            wait_secs = _OVERRIDE_LIMITER.get_remaining_lockout(limiter_key)
            if wait_secs > 0:
                _log_audit(
                    action="Owner Override Blocked",
                    status="failed",
                    details=(
                        f"Locked Staff '{actor_name}' attempted override on "
                        f"{order_snapshot['order_number']} ({wait_secs}s remaining)."
                    ),
                    entity_id=order_id,
                    extra_data={
                        "requested_by_user_id": actor_id,
                        "requested_by_name": actor_name,
                        "order_number": order_snapshot["order_number"],
                        "reason": cancel_reason,
                    },
                )
                return _status_response(
                    False,
                    f"Too many failed Owner override attempts. Please wait {_format_wait_time(wait_secs)} before trying again.",
                    "error",
                    429,
                    extra={"locked": True, "retry_after": wait_secs},
                )

            owner_identifier = (request.form.get("owner_identifier") or "").strip()
            owner_password = request.form.get("owner_password") or ""

            if not owner_identifier or not owner_password:
                return _status_response(
                    False,
                    "Owner username/email and password are required to authorize cancellation.",
                    "error",
                    400,
                    extra={"field": "owner_identifier"},
                )

            authorizing_owner, failure_reason = _verify_owner_override(
                owner_identifier, owner_password
            )
            if not authorizing_owner:
                is_locked, remaining = _OVERRIDE_LIMITER.record_failure(
                    limiter_key,
                    MAX_OVERRIDE_ATTEMPTS,
                    OVERRIDE_LOCKOUT_SECONDS,
                )
                if is_locked:
                    _log_audit(
                        action="Owner Override Lockout",
                        status="failed",
                        details=(
                            f"3 failed Owner override attempts by Staff '{actor_name}' "
                            f"on {order_snapshot['order_number']}: {failure_reason}"
                        ),
                        entity_id=order_id,
                        extra_data={
                            "requested_by_user_id": actor_id,
                            "requested_by_name": actor_name,
                            "order_number": order_snapshot["order_number"],
                            "attempted_identifier": owner_identifier[:100],
                            "reason": cancel_reason,
                        },
                    )
                    return _status_response(
                        False,
                        f"Too many failed Owner override attempts! Override is locked for {OVERRIDE_LOCKOUT_SECONDS} seconds.",
                        "error",
                        429,
                        extra={"locked": True, "retry_after": OVERRIDE_LOCKOUT_SECONDS},
                    )

                attempt_num = MAX_OVERRIDE_ATTEMPTS - remaining
                _log_audit(
                    action="Owner Override Failed",
                    status="failed",
                    details=(
                        f"Override failed ({attempt_num}/{MAX_OVERRIDE_ATTEMPTS}) by Staff '{actor_name}' "
                        f"on {order_snapshot['order_number']}: {failure_reason}"
                    ),
                    entity_id=order_id,
                    extra_data={
                        "requested_by_user_id": actor_id,
                        "requested_by_name": actor_name,
                        "order_number": order_snapshot["order_number"],
                        "attempted_identifier": owner_identifier[:100],
                        "reason": cancel_reason,
                    },
                )
                suffix = "attempt" if remaining == 1 else "attempts"
                return _status_response(
                    False,
                    f"Incorrect Owner credentials or unauthorized account. ({remaining} {suffix} left)",
                    "error",
                    403,
                    extra={"remaining_attempts": remaining, "field": "owner_password"},
                )

            # Valid active Owner verified — reset cooldown counter without touching Staff session
            _OVERRIDE_LIMITER.reset(limiter_key)

    # 3. Apply Atomic Order Status Transition
    order_info = None
    order_item_rows = []
    was_already_ready = False

    with get_db_cursor(commit=True) as cursor:
        cursor.execute(
            """
            SELECT order_id, order_number, status, ready_at
            FROM orders
            WHERE order_id = %s
            LIMIT 1
            FOR UPDATE
            """,
            (order_id,),
        )
        order = cursor.fetchone()
        if not order:
            return _status_response(False, "Order not found.", "error", 404)

        live_status = (order.get("status") or "").strip().lower()
        if live_status in TERMINAL_STATUSES:
            return _status_response(
                False,
                "This order is already completed or cancelled and cannot be modified.",
                "error",
                409,
            )

        if live_status == new_status:
            return _status_response(
                False,
                f"Order {order['order_number']} is already marked as {new_status.upper()}.",
                "info",
                400,
            )

        # Payment gate: block 'completed' status until a paid payment record exists
        if new_status == "completed":
            cursor.execute(
                """
                SELECT payment_id FROM payments
                WHERE order_id = %s AND payment_status = 'paid'
                LIMIT 1
                """,
                (order_id,),
            )
            if not cursor.fetchone():
                return _status_response(
                    False,
                    f"Cannot mark {order['order_number']} as Completed yet. "
                    "Please record the payment first.",
                    "error",
                    400,
                )

            cursor.execute(
                "UPDATE orders SET status = %s, claimed_at = NOW() WHERE order_id = %s",
                (new_status, order_id),
            )

        elif new_status == "ready":
            was_already_ready = order.get("ready_at") is not None
            cursor.execute(
                """
                UPDATE orders
                SET status = %s, ready_at = COALESCE(ready_at, NOW())
                WHERE order_id = %s
                """,
                (new_status, order_id),
            )

            # Fetch customer, payment snapshot, and itemized services for the E-Receipt SMS
            if not was_already_ready:
                cursor.execute(
                    """
                    SELECT
                        o.order_id,
                        o.order_number,
                        o.total_weight_kg,
                        o.total_amount,
                        c.customer_id,
                        c.first_name,
                        c.contact_number,
                        MAX(p.payment_method) AS payment_method,
                        MAX(p.payment_status) AS payment_status
                    FROM orders o
                    JOIN customers c ON o.customer_id = c.customer_id
                    LEFT JOIN payments p
                           ON o.order_id = p.order_id AND p.payment_status = 'paid'
                    WHERE o.order_id = %s
                    GROUP BY
                        o.order_id, o.order_number, o.total_weight_kg, o.total_amount,
                        c.customer_id, c.first_name, c.contact_number
                    LIMIT 1
                    """,
                    (order_id,),
                )
                order_info = cursor.fetchone()

                cursor.execute(
                    """
                    SELECT
                        oi.service_name,
                        oi.quantity,
                        COALESCE(s.unit_label, oi.unit_type, 'kg') AS unit_label
                    FROM order_items oi
                    LEFT JOIN services s ON oi.service_id = s.service_id
                    WHERE oi.order_id = %s
                    ORDER BY oi.service_name ASC
                    """,
                    (order_id,),
                )
                order_item_rows = cursor.fetchall()
        else:
            if is_cancel_action:
                cancelling_user_id = (
                    authorizing_owner["user_id"] if authorizing_owner else actor_id
                )
                cursor.execute(
                    """
                    UPDATE orders
                    SET status = %s,
                        cancelled_at = NOW(),
                        cancelled_by = %s,
                        cancellation_reason = %s
                    WHERE order_id = %s
                    """,
                    (
                        new_status,
                        cancelling_user_id,
                        cancel_reason[:CANCELLATION_REASON_DB_LENGTH],
                        order_id,
                    ),
                )
            else:
                cursor.execute(
                    "UPDATE orders SET status = %s WHERE order_id = %s",
                    (new_status, order_id),
                )

    # 4. Record Rich Audit Log (Including Dual-Actor Owner Override Trail)
    if is_cancel_action and authorizing_owner:
        audit_action = "Order Cancelled (Owner Override)"
        audit_details = (
            f"{order['order_number']}: {live_status.upper()} -> {new_status.upper()} | "
            f"Requested by Staff '{actor_name}', authorized by Owner "
            f"'{authorizing_owner['full_name']}' (@{authorizing_owner['username']}) | "
            f"Reason: {cancel_reason}"
        )
        audit_extra = {
            "override_used": True,
            "order_number": order["order_number"],
            "requested_by_user_id": actor_id,
            "requested_by_name": actor_name,
            "requested_by_role": actor_role,
            "authorized_by_owner_id": authorizing_owner["user_id"],
            "authorized_by_owner_username": authorizing_owner["username"],
            "authorized_by_owner_name": authorizing_owner["full_name"],
            "reason": cancel_reason,
            "was_paid": was_paid,
        }
    elif is_cancel_action:
        audit_action = "Order Cancelled"
        audit_details = (
            f"{order['order_number']}: {live_status.upper()} -> {new_status.upper()} | "
            f"Cancelled directly by Owner '{actor_name}' | Reason: {cancel_reason}"
        )
        audit_extra = {
            "override_used": False,
            "order_number": order["order_number"],
            "requested_by_user_id": actor_id,
            "requested_by_name": actor_name,
            "requested_by_role": actor_role,
            "reason": cancel_reason,
            "was_paid": was_paid,
        }
    else:
        audit_action = (
            "Order Completed" if new_status == "completed" else "Order Status Updated"
        )
        audit_details = (
            f"{order['order_number']}: {live_status.upper()} -> {new_status.upper()}."
        )
        audit_extra = None

    _log_audit(
        action=audit_action,
        details=audit_details,
        entity_id=order_id,
        extra_data=audit_extra,
    )

    if new_status == "ready" and was_already_ready:
        return _status_response(
            True,
            f"Order {order['order_number']} marked as READY. "
            "(Pickup SMS E-Receipt was already sent earlier.)",
            "success",
        )

    # --- AUTOMATIC TEXTBEE (COMBINED READY STATUS + ITEMIZED E-RECEIPT) ---
    if new_status == "ready" and order_info and order_info.get("contact_number"):
        try:
            from app.utils import send_sms_notification

            with get_db_cursor() as cursor:
                cursor.execute(
                    "SELECT setting_value FROM system_settings WHERE setting_key = 'sms_template' LIMIT 1"
                )
                template_row = cursor.fetchone()

            base_msg = (
                template_row["setting_value"].strip()
                if template_row and template_row.get("setting_value")
                else DEFAULT_SMS_TEMPLATE
            )
            clean_body = (
                base_msg.replace("{name}", order_info["first_name"])
                .replace("{order_num}", order_info["order_number"])
                .strip()
            )

            if order_item_rows:
                items_str = ", ".join(
                    f"{row['service_name']} ({_format_qty(row['quantity'])} {row['unit_label']})"
                    for row in order_item_rows
                )
            else:
                items_str = f"Laundry ({_format_qty(order_info.get('total_weight_kg'))} kg)"

            total_val = Decimal(str(order_info.get("total_amount") or 0)).quantize(
                CENT, rounding=ROUND_HALF_UP
            )

            if order_info.get("payment_status") == "paid":
                method_str = (order_info.get("payment_method") or "CASH").upper()
                pay_status_str = f"PAID via {method_str}"
            else:
                pay_status_str = "UNPAID - Due on Pickup"

            combined_sms = (
                f"BM's Laundry Shop E-Receipt\n"
                f"Hi {order_info['first_name']}! {clean_body}\n"
                f"Order: {order_info['order_number']}\n"
                f"Items: {items_str}\n"
                f"Total: PHP {total_val:.2f} ({pay_status_str})"
            )

            phone = _clean_phone_for_sms(order_info["contact_number"])
            if phone:
                send_sms_notification(
                    phone,
                    combined_sms,
                    customer_id=order_info["customer_id"],
                    order_id=order_id,
                )
        except Exception as exc:
            logger.error(
                "[ORDERS] Failed dispatching ready SMS for %s: %s",
                order["order_number"],
                exc,
            )

    if is_cancel_action:
        refund_note = (
            " Please process any manual customer refund if applicable."
            if was_paid
            else ""
        )
        if authorizing_owner:
            success_msg = (
                f"Order {order['order_number']} cancelled "
                f"(Authorized by Owner {authorizing_owner['full_name']}).{refund_note}"
            )
        else:
            success_msg = f"Order {order['order_number']} cancelled.{refund_note}"
    else:
        success_msg = f"Order {order['order_number']} marked as {new_status.upper()}."

    return _status_response(True, success_msg, "success")