"""
==============================================================================
MODULE: app/routes/orders.py
DESCRIPTION: Order creation (with active customer/service verification and
             dynamic unit labels), payment-gated status lifecycle management,
             Owner-only cancellation, anti-duplicate Semaphore SMS E-Receipt
             dispatch, strict ONLY_FULL_GROUP_BY SQL queries, and audit logging.
==============================================================================
"""

import json
import logging
import math
import random
import re
from datetime import datetime

import mysql.connector
from flask import (
    Blueprint,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)

from app.db import get_db_cursor
from app.utils import login_required

logger = logging.getLogger(__name__)

bp = Blueprint("orders", __name__)

MAX_ORDER_QTY = 500.0
MAX_NOTES_LENGTH = 500
VALID_STATUS_UPDATES = frozenset(
    {"in process", "ready", "completed", "cancelled", "voided"}
)
TERMINAL_STATUSES = frozenset({"completed", "cancelled", "voided"})
DEFAULT_SMS_TEMPLATE = (
    "Your laundry order at BM's Laundry Shop is now ready for pickup. Thank you!"
)


def _get_client_ip() -> str:
    """Returns the client IP address for security audit logging."""
    return (request.remote_addr or "127.0.0.1").strip()[:45]


def _generate_order_number() -> str:
    """Produces a unique tracking number: ORD-YYYYMMDD-HHMMSS-RRR."""
    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    return f"ORD-{ts}-{random.randint(100, 999)}"


def _parse_valid_quantity(raw_qty: str) -> float | None:
    """Parses a finite, positive order weight/quantity within reasonable shop bounds."""
    try:
        parsed = float((raw_qty or "").strip())
    except (TypeError, ValueError):
        return None

    if not math.isfinite(parsed) or parsed <= 0 or parsed > MAX_ORDER_QTY:
        return None

    return round(parsed, 2)


def _clean_phone_for_sms(raw_phone: str) -> str:
    """Strips formatting characters from stored phone numbers before Semaphore dispatch."""
    return re.sub(r"[\s\-().]+", "", (raw_phone or "").strip())


def _log_audit(
    action: str,
    status: str = "success",
    details: str = "",
    entity_id=None,
) -> None:
    """Records order lifecycle events in the audit_log table."""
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
                VALUES (%s, %s, 'orders', %s, %s, %s, %s)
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
        logger.error("[AUDIT LOG] Failed to record order action '%s': %s", action, exc)


@bp.route("/orders", methods=["GET", "POST"])
@login_required
def orders():
    """
    GET:  Lists active customers, active services, and recent orders (with
          dynamic unit labels and live payment badges).
    POST: Validates inputs, verifies active customer/service, creates an order
          with itemized snapshot pricing, and logs the event.
    """
    if request.method == "POST":
        try:
            customer_id = int(request.form.get("customer_id", ""))
            service_id = int(request.form.get("service_id", ""))
        except (TypeError, ValueError):
            flash("Please select a valid customer and laundry service.", "error")
            return redirect(url_for("orders.orders"))

        weight_kg = _parse_valid_quantity(request.form.get("weight_kg", ""))
        if weight_kg is None:
            flash(
                f"Weight or quantity must be greater than zero (max {int(MAX_ORDER_QTY)}).",
                "error",
            )
            return redirect(url_for("orders.orders"))

        notes = request.form.get("notes", "").strip() or None
        if notes and len(notes) > MAX_NOTES_LENGTH:
            flash(f"Notes must not exceed {MAX_NOTES_LENGTH} characters.", "error")
            return redirect(url_for("orders.orders"))

        user_id = session.get("user_id")
        order_number = None
        created_order_id = None
        audit_summary = ""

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
                        flash("Selected customer is no longer active or does not exist.", "error")
                        return redirect(url_for("orders.orders"))

                    # 2. Verify selected service is active and fetch authoritative price
                    cursor.execute(
                        """
                        SELECT service_id, service_name, service_type, price, unit_label
                        FROM services
                        WHERE service_id = %s AND is_active = TRUE
                        LIMIT 1
                        """,
                        (service_id,),
                    )
                    service = cursor.fetchone()
                    if not service:
                        flash("Selected service is no longer available.", "error")
                        return redirect(url_for("orders.orders"))

                    rate_applied = float(service["price"])
                    subtotal = round(rate_applied * weight_kg, 2)

                    # Keep order_items.unit_type strictly aligned with the MySQL schema ENUM
                    unit_type = (
                        "piece"
                        if service["service_type"] in ("per_piece", "fixed")
                        else "kg"
                    )
                    display_unit = service.get("unit_label") or unit_type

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
                            weight_kg,
                            subtotal,
                            subtotal,
                            notes,
                        ),
                    )
                    created_order_id = cursor.lastrowid

                    cursor.execute(
                        """
                        INSERT INTO order_items
                        (order_id, service_id, service_name, quantity,
                         unit_type, rate_applied, subtotal)
                        VALUES (%s, %s, %s, %s, %s, %s, %s)
                        """,
                        (
                            created_order_id,
                            service_id,
                            service["service_name"],
                            weight_kg,
                            unit_type,
                            rate_applied,
                            subtotal,
                        ),
                    )

                order_number = candidate
                audit_summary = (
                    f"Created {candidate} for {customer_row['first_name']} "
                    f"{customer_row['last_name']} — {service['service_name']} "
                    f"({weight_kg:g} {display_unit}, PHP {subtotal:.2f})."
                )
                break
            except mysql.connector.IntegrityError as exc:
                # Retry only on rare duplicate order_number collisions (MySQL errno 1062)
                if exc.errno == 1062 and attempt < 2:
                    continue
                logger.error("[ORDERS] Integrity error creating order: %s", exc)
                flash("Could not create the order due to a database conflict. Please retry.", "error")
                return redirect(url_for("orders.orders"))

        _log_audit(
            action="Order Created",
            details=audit_summary,
            entity_id=created_order_id,
        )
        flash(f"Order {order_number} created!", "success")
        return redirect(url_for("orders.orders"))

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
                GROUP_CONCAT(DISTINCT oi.service_name SEPARATOR ', ') AS service_name,
                COALESCE(MAX(s.unit_label), MAX(oi.unit_type), 'kg') AS unit_label,
                EXISTS(
                    SELECT 1 FROM payments p
                    WHERE p.order_id = o.order_id AND p.payment_status = 'paid'
                ) AS is_paid
            FROM orders o
            JOIN customers c ON o.customer_id = c.customer_id
            LEFT JOIN order_items oi ON o.order_id = oi.order_id
            LEFT JOIN services s ON oi.service_id = s.service_id
            GROUP BY
                o.order_id, o.order_number, o.total_amount, o.status,
                o.created_at, o.total_weight_kg, c.first_name, c.last_name
            ORDER BY o.created_at DESC
            LIMIT 200
            """
        )
        orders_list = cursor.fetchall()

    return render_template(
        "dashboard/orders.html",
        customers=customers_list,
        services=services_list,
        orders=orders_list,
    )


@bp.route("/orders/update_status/<int:order_id>", methods=["POST"])
@login_required
def update_status(order_id):
    """
    Advances or cancels an order with payment-gated completion, Owner-only
    cancellation RBAC, no-op guards, audit logging, and single-send Semaphore
    SMS E-Receipt dispatch on first transition to 'ready'.
    """
    new_status = (request.form.get("status") or "").strip().lower()
    role = session.get("role")

    if new_status not in VALID_STATUS_UPDATES:
        flash("Please select a valid order status.", "error")
        return redirect(url_for("orders.orders"))

    if new_status in ("cancelled", "voided") and role != "Owner":
        flash("Only the shop owner can cancel an order.", "error")
        return redirect(url_for("orders.orders"))

    order_info = None
    was_already_ready = False

    with get_db_cursor(commit=True) as cursor:
        cursor.execute(
            """
            SELECT order_id, order_number, status, ready_at
            FROM orders
            WHERE order_id = %s
            LIMIT 1
            """,
            (order_id,),
        )
        order = cursor.fetchone()

        if not order:
            flash("Order not found.", "error")
            return redirect(url_for("orders.orders"))

        current_status = (order.get("status") or "").strip().lower()
        if current_status in TERMINAL_STATUSES:
            flash("This order is already completed or cancelled and cannot be modified.", "error")
            return redirect(url_for("orders.orders"))

        if current_status == new_status:
            flash(
                f"Order {order['order_number']} is already marked as {new_status.upper()}.",
                "info",
            )
            return redirect(url_for("orders.orders"))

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
                flash(
                    f"Cannot mark {order['order_number']} as Completed yet. "
                    "Please record the payment first.",
                    "error",
                )
                return redirect(url_for("orders.orders"))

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

            # Fetch itemized snapshot and payment status for the combined SMS E-Receipt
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
                        GROUP_CONCAT(DISTINCT oi.service_name SEPARATOR ', ') AS service_name,
                        COALESCE(MAX(s.unit_label), MAX(oi.unit_type), 'kg') AS unit_label,
                        MAX(p.payment_method) AS payment_method,
                        MAX(p.payment_status) AS payment_status
                    FROM orders o
                    JOIN customers c ON o.customer_id = c.customer_id
                    LEFT JOIN order_items oi ON o.order_id = oi.order_id
                    LEFT JOIN services s ON oi.service_id = s.service_id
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
        else:
            cursor.execute(
                "UPDATE orders SET status = %s WHERE order_id = %s",
                (new_status, order_id),
            )

    audit_action = (
        "Order Cancelled"
        if new_status in ("cancelled", "voided")
        else "Order Completed"
        if new_status == "completed"
        else "Order Status Updated"
    )
    _log_audit(
        action=audit_action,
        details=f"{order['order_number']}: {current_status.upper()} -> {new_status.upper()}.",
        entity_id=order_id,
    )

    if new_status == "ready" and was_already_ready:
        flash(
            f"Order {order['order_number']} marked as READY. "
            "(Pickup SMS E-Receipt was already sent earlier.)",
            "success",
        )
        return redirect(url_for("orders.orders"))

    flash(f"Order {order['order_number']} marked as {new_status.upper()}.", "success")

    # --- AUTOMATIC SEMAPHORE SMS (COMBINED READY STATUS + ITEMIZED E-RECEIPT) ---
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

            service_label = order_info.get("service_name") or "Laundry"
            unit_label = order_info.get("unit_label") or "kg"
            weight_val = float(order_info.get("total_weight_kg") or 0)
            total_val = float(order_info.get("total_amount") or 0)

            if order_info.get("payment_status") == "paid":
                method_str = (order_info.get("payment_method") or "CASH").upper()
                pay_status_str = f"PAID via {method_str}"
            else:
                pay_status_str = "UNPAID - Due on Pickup"

            combined_sms = (
                f"BM's Laundry Shop E-Receipt\n"
                f"Hi {order_info['first_name']}! {clean_body}\n"
                f"Order: {order_info['order_number']}\n"
                f"Service: {service_label} ({weight_val:g} {unit_label})\n"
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

    return redirect(url_for("orders.orders"))