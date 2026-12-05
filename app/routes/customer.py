"""
MODULE: app/routes/customer.py
DESCRIPTION: Provide public order lookup and progress-tracking views.
"""

import logging

from flask import Blueprint, render_template, request
from mysql.connector import Error as MySQLError

from app.db import get_db_cursor

logger = logging.getLogger(__name__)

customer_bp = Blueprint("customer", __name__)

# These are the exact values stored in orders.status; labels are presentation-only.
LAUNDRY_STEPS = ("pending", "in process", "ready", "completed")
LAUNDRY_STEP_LABELS = {
    "pending": "Pending",
    "in process": "In Process",
    "ready": "Ready for Pickup",
    "completed": "Completed",
    "cancelled": "Cancelled",
    "voided": "Voided",
}


def _mask_customer_name(customer_name: str | None) -> str:
    """Returns initials with masking characters instead of a full customer name."""
    if not isinstance(customer_name, str) or not customer_name.strip():
        return "Customer"

    return " ".join(
        f"{part[0].upper()}***"
        for part in customer_name.split()
        if part
    )


def get_step_index(current_status: str | None) -> int | None:
    """Returns the database status index, or None for terminal/unknown states."""
    if not isinstance(current_status, str):
        return None

    try:
        return LAUNDRY_STEPS.index(current_status.strip().lower())
    except ValueError:
        return None


@customer_bp.route("/track", methods=["GET", "POST"])
def track_order():
    """Displays public order progress using its order number."""
    order_data = None
    error_message = None
    current_step_index = None
    progress_percent = 0
    order_number_input = ""

    if request.method == "POST":
        order_number_input = (request.form.get("order_number") or "").strip().upper()

        if not order_number_input:
            error_message = "Please enter your Order Number."
        elif len(order_number_input) > 50:
            error_message = "No matching order found. Please check your Order Number."
        else:
            try:
                with get_db_cursor() as cursor:
                    cursor.execute(
                        """
                        SELECT
                            o.order_id,
                            o.order_number,
                            o.status,
                            COALESCE(o.total_amount, 0) AS total_amount,
                            o.created_at,
                            o.updated_at,
                            CONCAT_WS(' ', c.first_name, c.last_name)
                                AS customer_name,
                            COALESCE(
                                (
                                    SELECT p.payment_status
                                    FROM payments p
                                    WHERE p.order_id = o.order_id
                                    ORDER BY p.created_at DESC, p.payment_id DESC
                                    LIMIT 1
                                ),
                                'unpaid'
                            ) AS payment_status
                        FROM orders o
                        INNER JOIN customers c ON c.customer_id = o.customer_id
                        WHERE UPPER(o.order_number) = %s
                        LIMIT 1
                        """,
                        (order_number_input,),
                    )
                    result = cursor.fetchone()

                    if result:
                        cursor.execute(
                            """
                            SELECT
                                oi.service_name,
                                oi.quantity,
                                COALESCE(s.unit_label, oi.unit_type, 'unit')
                                    AS unit_label
                            FROM order_items oi
                            LEFT JOIN services s ON s.service_id = oi.service_id
                            WHERE oi.order_id = %s
                            ORDER BY oi.service_name ASC
                            """,
                            (result["order_id"],),
                        )
                        items = cursor.fetchall()
                        result["service_summary"] = " + ".join(
                            f"{item['service_name']} ({item['quantity']} "
                            f"{item['unit_label']})"
                            for item in items
                        ) or "Service details unavailable"
                        result["customer_name"] = _mask_customer_name(
                            result.get("customer_name")
                        )

                        order_data = result
                        current_step_index = get_step_index(result.get("status"))
                        if current_step_index is not None:
                            progress_percent = round(
                                current_step_index
                                / max(len(LAUNDRY_STEPS) - 1, 1)
                                * 100
                            )
                    else:
                        error_message = (
                            "No matching order found. Please check your Order Number."
                        )
            except MySQLError:
                logger.exception(
                    "Database error while handling a customer tracking request."
                )
                error_message = (
                    "Unable to check your order right now. Please try again later."
                )
            except (KeyError, TypeError, ValueError):
                logger.exception(
                    "Invalid order data returned during customer tracking."
                )
                error_message = (
                    "Unable to check your order right now. Please try again later."
                )

    return render_template(
        "track_orders.html",
        order=order_data,
        error_message=error_message,
        steps=LAUNDRY_STEPS,
        step_labels=LAUNDRY_STEP_LABELS,
        current_step_index=current_step_index,
        progress_percent=progress_percent,
        order_number_input=order_number_input,
    )
