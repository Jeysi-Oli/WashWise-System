"""
==============================================================================
MODULE: app/routes/messages.py
DESCRIPTION: Unified SMS Messaging Center & Notification Logs backed by
             washwise_db.sms_notifications and the shared Semaphore API v4
             client (app/utils.py). Supports manual/templated SMS dispatch,
             order ownership validation, accurate KPI counts, and audit logs.
==============================================================================
"""

import json
import logging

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
from app.utils import login_required, normalize_ph_phone, send_sms_notification

logger = logging.getLogger(__name__)

bp = Blueprint("messages", __name__)

MAX_SMS_BODY_LENGTH = 320
SMS_HISTORY_LIMIT = 200

# Maps UI template selections to valid database/schema.sql ENUM values
_MESSAGE_TYPE_TO_ENUM = {
    "Pickup Alert": "order_ready",
    "Payment Reminder": "other",
    "Status Update": "other",
    "Custom SMS": "other",
}

_ENUM_TO_DISPLAY_LABEL = {
    "order_ready": "Pickup Alert",
    "payment_received": "Payment Notice",
    "other": "Customer SMS",
}

_STATUS_TO_BADGE_SLUG = {
    "sent": "completed",
    "delivered": "completed",
    "queued": "pending",
    "failed": "failed",
}


def _get_client_ip() -> str:
    """Returns the client IP address for security audit logging."""
    return (request.remote_addr or "127.0.0.1").strip()[:45]


def _log_audit(
    action: str,
    status: str = "success",
    details: str = "",
    entity_id=None,
) -> None:
    """Records manual SMS dispatch events in the audit_log table."""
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
                VALUES (%s, %s, 'messages', %s, %s, %s, %s)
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
        logger.error("[AUDIT LOG] Failed to record SMS action '%s': %s", action, exc)


@bp.route("/messages", methods=["GET", "POST"])
@login_required
def messages():
    """
    GET:  Loads active customers, active orders (with batch-fetched service
          names), unified SMS history from sms_notifications, and KPI counts.
    POST: Validates recipient, optional order ownership, and SMS body length,
          dispatches via Semaphore API v4, and logs the action in audit_log.
    """
    if request.method == "POST":
        customer_id = request.form.get("customer_id", type=int)
        order_id = request.form.get("order_id", type=int) or None
        raw_msg_type = (request.form.get("message_type") or "Custom SMS").strip()
        message_body = (request.form.get("message_body") or "").strip()

        if not customer_id or not message_body:
            flash("Please select a customer and enter an SMS message.", "error")
            return redirect(url_for("messages.messages"))

        if len(message_body) > MAX_SMS_BODY_LENGTH:
            flash(
                f"SMS message must not exceed {MAX_SMS_BODY_LENGTH} characters.",
                "error",
            )
            return redirect(url_for("messages.messages"))

        notification_type = _MESSAGE_TYPE_TO_ENUM.get(raw_msg_type, "other")
        display_type = (
            raw_msg_type if raw_msg_type in _MESSAGE_TYPE_TO_ENUM else "Custom SMS"
        )
        linked_order_number = None

        with get_db_cursor() as cursor:
            cursor.execute(
                """
                SELECT customer_id, first_name, last_name, contact_number
                FROM customers
                WHERE customer_id = %s AND is_active = TRUE
                LIMIT 1
                """,
                (customer_id,),
            )
            customer = cursor.fetchone()

            if not customer or not customer.get("contact_number"):
                flash(
                    "Selected customer is inactive or does not have a contact number.",
                    "error",
                )
                return redirect(url_for("messages.messages"))

            # Verify linked order actually belongs to the selected customer
            if order_id is not None:
                cursor.execute(
                    """
                    SELECT order_id, order_number
                    FROM orders
                    WHERE order_id = %s AND customer_id = %s
                    LIMIT 1
                    """,
                    (order_id, customer_id),
                )
                order_row = cursor.fetchone()
                if not order_row:
                    flash(
                        "The selected order does not belong to the chosen customer.",
                        "error",
                    )
                    return redirect(url_for("messages.messages"))
                linked_order_number = order_row["order_number"]

        recipient_name = f"{customer['first_name']} {customer['last_name']}".strip()
        clean_phone = normalize_ph_phone(customer["contact_number"])
        if not clean_phone:
            flash(
                "Customer contact number must be a valid 11-digit PH mobile number (09XXXXXXXXX).",
                "error",
            )
            return redirect(url_for("messages.messages"))

        # Dispatch through shared Semaphore client (writes audit row to sms_notifications)
        sent_ok = send_sms_notification(
            phone_number=clean_phone,
            message=message_body,
            customer_id=customer_id,
            order_id=order_id,
            notification_type=notification_type,
        )

        order_note = f" ({linked_order_number})" if linked_order_number else ""
        _log_audit(
            action="Manual SMS Sent" if sent_ok else "Manual SMS Failed",
            status="success" if sent_ok else "failed",
            details=(
                f"{display_type} to {recipient_name} ({clean_phone}){order_note} — "
                f"{'Accepted by Semaphore' if sent_ok else 'Delivery failed / offline'}."
            ),
            entity_id=order_id or customer_id,
        )

        if sent_ok:
            flash(
                f"SMS notification sent to {recipient_name} ({clean_phone})!",
                "success",
            )
        else:
            flash(
                f"SMS to {recipient_name} ({clean_phone}) could not be delivered "
                "(logged as Failed — check Semaphore API key or internet connection).",
                "error",
            )
        return redirect(url_for("messages.messages"))

    # --- GET: Load Active Customers, Active Orders, Unified SMS Logs & KPIs ---
    with get_db_cursor() as cursor:
        cursor.execute(
            """
            SELECT
                customer_id,
                first_name,
                last_name,
                contact_number,
                contact_number AS phone_number
            FROM customers
            WHERE is_active = TRUE
            ORDER BY first_name ASC, last_name ASC
            """
        )
        customers = cursor.fetchall() or []

        cursor.execute(
            """
            SELECT
                o.order_id,
                o.order_number,
                o.customer_id,
                o.total_weight_kg,
                o.total_amount,
                o.status AS order_status,
                c.first_name,
                c.last_name
            FROM orders o
            JOIN customers c ON o.customer_id = c.customer_id
            WHERE o.status IN ('pending', 'in process', 'ready')
              AND c.is_active = TRUE
            ORDER BY o.order_id DESC
            LIMIT 50
            """
        )
        active_orders = cursor.fetchall() or []

        # Batch-load service snapshots for active orders (avoids GROUP_CONCAT truncation)
        services_by_order: dict[int, list[str]] = {}
        if active_orders:
            order_ids = [row["order_id"] for row in active_orders]
            placeholders = ", ".join(["%s"] * len(order_ids))
            cursor.execute(
                f"""
                SELECT order_id, service_name
                FROM order_items
                WHERE order_id IN ({placeholders})
                ORDER BY order_id DESC, service_name ASC
                """,
                tuple(order_ids),
            )
            for item in cursor.fetchall():
                services_by_order.setdefault(item["order_id"], []).append(
                    item["service_name"]
                )

        for ord_row in active_orders:
            names = services_by_order.get(ord_row["order_id"], [])
            ord_row["service_name"] = ", ".join(names) if names else "Laundry Service"

        # Load unified manual + automated SMS history from canonical sms_notifications
        cursor.execute(
            """
            SELECT
                s.sms_id,
                s.recipient_number,
                s.message_content,
                s.notification_type,
                s.order_id,
                s.customer_id,
                s.semaphore_status,
                s.semaphore_error,
                s.created_at,
                o.order_number,
                c.first_name,
                c.last_name
            FROM sms_notifications s
            LEFT JOIN orders o    ON s.order_id    = o.order_id
            LEFT JOIN customers c ON s.customer_id = c.customer_id
            ORDER BY s.created_at DESC, s.sms_id DESC
            LIMIT %s
            """,
            (SMS_HISTORY_LIMIT,),
        )
        raw_logs = cursor.fetchall() or []

        sms_logs = []
        for row in raw_logs:
            full_name = (
                f"{row.get('first_name') or ''} {row.get('last_name') or ''}"
            ).strip()
            raw_status = (row.get("semaphore_status") or "failed").strip().lower()
            raw_type = (row.get("notification_type") or "other").strip().lower()

            sms_logs.append(
                {
                    "sms_id": row["sms_id"],
                    "order_id": row.get("order_id"),
                    "order_number": row.get("order_number"),
                    "recipient_name": full_name or "Customer",
                    "phone_number": row.get("recipient_number") or "—",
                    "message_type": _ENUM_TO_DISPLAY_LABEL.get(
                        raw_type, raw_type.replace("_", " ").title()
                    ),
                    "message_body": row.get("message_content") or "",
                    "delivery_status": raw_status.title(),
                    "status_slug": _STATUS_TO_BADGE_SLUG.get(raw_status, "pending"),
                    "semaphore_error": row.get("semaphore_error"),
                    "created_at": row.get("created_at"),
                }
            )

        # True all-time & today KPI counts from sms_notifications (index-friendly)
        cursor.execute("SELECT COUNT(*) AS cnt FROM sms_notifications")
        total_sent = int(cursor.fetchone()["cnt"])

        cursor.execute(
            """
            SELECT COUNT(*) AS sent_today
            FROM sms_notifications
            WHERE created_at >= CURDATE()
              AND created_at < CURDATE() + INTERVAL 1 DAY
              AND semaphore_status IN ('sent', 'delivered', 'queued')
            """
        )
        sent_today = int(cursor.fetchone()["sent_today"])

        cursor.execute(
            """
            SELECT COUNT(*) AS ready_pickup_count
            FROM orders
            WHERE status = 'ready'
            """
        )
        ready_pickup_count = int(cursor.fetchone()["ready_pickup_count"])

    return render_template(
        "dashboard/messages.html",
        customers=customers,
        active_orders=active_orders,
        sms_logs=sms_logs,
        total_sent=total_sent,
        sent_today=sent_today,
        ready_pickup_count=ready_pickup_count,
    )