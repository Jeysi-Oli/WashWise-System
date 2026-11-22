"""
==============================================================================
MODULE: app/routes/customers.py
DESCRIPTION: Customer registration (with optional 1-click Save & Order
             redirect flow), editing (with strict server-side RBAC name
             locking), PH mobile number validation & normalization for
             Semaphore SMS reliability, duplicate phone checks, soft-
             deactivation, and security audit logging.
==============================================================================
"""

import json
import logging
import re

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
from app.utils import login_required, role_required

logger = logging.getLogger(__name__)

bp = Blueprint("customers", __name__)

MAX_NAME_LENGTH = 50
MAX_ADDRESS_LENGTH = 255

# Matches Philippine mobile formats: 09XXXXXXXXX, +639XXXXXXXXX, or 639XXXXXXXXX
_PH_MOBILE_PATTERN = re.compile(r"^(?:\+63|63|0)(9\d{9})$")


def _get_client_ip() -> str:
    """Returns the client IP address for security audit logging."""
    return (request.remote_addr or "127.0.0.1").strip()[:45]


def _normalize_ph_mobile(raw_phone: str) -> str | None:
    """
    Validates a Philippine mobile number and normalizes it to 11-digit 09XXXXXXXXX.

    Returns:
        str | None: Normalized 11-digit number if valid, otherwise None.
    """
    if not raw_phone or not isinstance(raw_phone, str):
        return None

    # Strip common formatting separators before validating digits
    cleaned = re.sub(r"[\s\-\(\)\.]+", "", raw_phone.strip())
    match = _PH_MOBILE_PATTERN.match(cleaned)
    if not match:
        return None

    return f"0{match.group(1)}"


def _log_audit(
    action: str,
    status: str = "success",
    details: str = "",
    entity_id=None,
) -> None:
    """Records customer directory changes in the audit_log table."""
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
                VALUES (%s, %s, 'customers', %s, %s, %s, %s)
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
        logger.error("[AUDIT LOG] Failed to record customer action '%s': %s", action, exc)


def _find_active_phone_conflict(cursor, normalized_phone: str, exclude_customer_id=None):
    """
    Checks if an active customer already owns the given normalized phone number,
    normalizing legacy stored spaces, hyphens, or +63 prefixes on the fly.
    """
    normalized_sql = (
        "REPLACE(REPLACE(REPLACE(REPLACE(contact_number, ' ', ''), '-', ''), '(', ''), ')', '')"
    )
    alt_63 = f"63{normalized_phone[1:]}"
    alt_plus_63 = f"+63{normalized_phone[1:]}"

    if exclude_customer_id is not None:
        cursor.execute(
            f"""
            SELECT customer_id, first_name, last_name
            FROM customers
            WHERE is_active = TRUE
              AND customer_id != %s
              AND {normalized_sql} IN (%s, %s, %s)
            LIMIT 1
            """,
            (exclude_customer_id, normalized_phone, alt_63, alt_plus_63),
        )
    else:
        cursor.execute(
            f"""
            SELECT customer_id, first_name, last_name
            FROM customers
            WHERE is_active = TRUE
              AND {normalized_sql} IN (%s, %s, %s)
            LIMIT 1
            """,
            (normalized_phone, alt_63, alt_plus_63),
        )

    return cursor.fetchone()


@bp.route("/customer", methods=["GET", "POST"])
@login_required
def customer():
    """
    GET:  Lists all active customers ordered by newest registration first.
    POST: Validates, normalizes, and creates a new customer record, with
          optional 1-click redirect straight to Orders (?customer_id=...).
    """
    if request.method == "POST":
        first_name = request.form.get("first_name", "").strip()
        last_name = request.form.get("last_name", "").strip()
        raw_contact = request.form.get("contact_number", "").strip()
        address = request.form.get("address", "").strip()
        submit_action = (request.form.get("submit_action") or "save").strip().lower()

        if not (first_name and last_name and raw_contact and address):
            flash("Please fill in all customer fields.", "error")
            return redirect(url_for("customers.customer"))

        if len(first_name) > MAX_NAME_LENGTH or len(last_name) > MAX_NAME_LENGTH:
            flash(
                f"First and last names must not exceed {MAX_NAME_LENGTH} characters.",
                "error",
            )
            return redirect(url_for("customers.customer"))

        if len(address) > MAX_ADDRESS_LENGTH:
            flash(
                f"Address must not exceed {MAX_ADDRESS_LENGTH} characters.",
                "error",
            )
            return redirect(url_for("customers.customer"))

        normalized_phone = _normalize_ph_mobile(raw_contact)
        if not normalized_phone:
            flash(
                "Please enter a valid PH mobile number (e.g., 09171234567 or +639171234567).",
                "error",
            )
            return redirect(url_for("customers.customer"))

        with get_db_cursor(commit=True) as cursor:
            conflict = _find_active_phone_conflict(cursor, normalized_phone)
            if conflict:
                flash(
                    f"Contact number {normalized_phone} is already registered to "
                    f"{conflict['first_name']} {conflict['last_name']}.",
                    "error",
                )
                return redirect(url_for("customers.customer"))

            cursor.execute(
                """
                INSERT INTO customers
                (first_name, last_name, contact_number, address, is_active)
                VALUES (%s, %s, %s, %s, TRUE)
                """,
                (first_name, last_name, normalized_phone, address),
            )
            new_customer_id = cursor.lastrowid

        _log_audit(
            action="Customer Added",
            details=f"Registered customer '{first_name} {last_name}' ({normalized_phone}).",
            entity_id=new_customer_id,
        )

        # Express walk-in flow: redirect straight to Orders with the new customer pre-selected
        if submit_action == "save_and_order" and new_customer_id:
            flash(
                f"Customer {first_name} {last_name} saved! Select a service to create their order.",
                "success",
            )
            return redirect(url_for("orders.orders", customer_id=new_customer_id))

        flash(f"Customer {first_name} {last_name} saved!", "success")
        return redirect(url_for("customers.customer"))

    with get_db_cursor() as cursor:
        cursor.execute(
            """
            SELECT
                customer_id, first_name, last_name,
                contact_number, address, created_at
            FROM customers
            WHERE is_active = TRUE
            ORDER BY created_at DESC
            """
        )
        all_customers = cursor.fetchall()

    return render_template("dashboard/customers.html", customers=all_customers)


@bp.route("/customer/edit/<int:customer_id>", methods=["POST"])
@login_required
def edit_customer(customer_id):
    """
    Updates customer details with server-side RBAC enforcement:
    - Owner: Can edit first_name, last_name, contact_number, and address.
    - Staff: Can only edit contact_number and address (name fields strictly locked).
    """
    role = session.get("role")
    raw_contact = request.form.get("contact_number", "").strip()
    address = request.form.get("address", "").strip()

    if not (raw_contact and address):
        flash("Contact number and address are required.", "error")
        return redirect(url_for("customers.customer"))

    if len(address) > MAX_ADDRESS_LENGTH:
        flash(f"Address must not exceed {MAX_ADDRESS_LENGTH} characters.", "error")
        return redirect(url_for("customers.customer"))

    normalized_phone = _normalize_ph_mobile(raw_contact)
    if not normalized_phone:
        flash(
            "Please enter a valid PH mobile number (e.g., 09171234567 or +639171234567).",
            "error",
        )
        return redirect(url_for("customers.customer"))

    first_name = None
    last_name = None
    if role == "Owner":
        first_name = request.form.get("first_name", "").strip()
        last_name = request.form.get("last_name", "").strip()

        if not (first_name and last_name):
            flash("First name and last name cannot be empty.", "error")
            return redirect(url_for("customers.customer"))

        if len(first_name) > MAX_NAME_LENGTH or len(last_name) > MAX_NAME_LENGTH:
            flash(
                f"First and last names must not exceed {MAX_NAME_LENGTH} characters.",
                "error",
            )
            return redirect(url_for("customers.customer"))

    with get_db_cursor(commit=True) as cursor:
        cursor.execute(
            """
            SELECT customer_id, first_name, last_name, contact_number
            FROM customers
            WHERE customer_id = %s AND is_active = TRUE
            LIMIT 1
            """,
            (customer_id,),
        )
        existing = cursor.fetchone()
        if not existing:
            flash("Customer not found or already deactivated.", "error")
            return redirect(url_for("customers.customer"))

        conflict = _find_active_phone_conflict(
            cursor, normalized_phone, exclude_customer_id=customer_id
        )
        if conflict:
            flash(
                f"Contact number {normalized_phone} is already registered to "
                f"{conflict['first_name']} {conflict['last_name']}.",
                "error",
            )
            return redirect(url_for("customers.customer"))

        if role == "Owner":
            cursor.execute(
                """
                UPDATE customers
                SET first_name = %s, last_name = %s, contact_number = %s, address = %s
                WHERE customer_id = %s AND is_active = TRUE
                """,
                (first_name, last_name, normalized_phone, address, customer_id),
            )
            audit_details = (
                f"Owner updated CUST-{customer_id} ('{first_name} {last_name}', "
                f"{normalized_phone})."
            )
        else:
            cursor.execute(
                """
                UPDATE customers
                SET contact_number = %s, address = %s
                WHERE customer_id = %s AND is_active = TRUE
                """,
                (normalized_phone, address, customer_id),
            )
            audit_details = (
                f"Staff updated contact/address for CUST-{customer_id} "
                f"('{existing['first_name']} {existing['last_name']}', {normalized_phone})."
            )

    _log_audit(action="Customer Updated", details=audit_details, entity_id=customer_id)
    flash("Customer details updated.", "success")
    return redirect(url_for("customers.customer"))


@bp.route("/customer/deactivate/<int:customer_id>", methods=["POST"])
@login_required
@role_required("Owner")
def deactivate_customer(customer_id):
    """Soft-deactivates a customer so past orders and sales analytics remain intact."""
    with get_db_cursor(commit=True) as cursor:
        cursor.execute(
            """
            SELECT customer_id, first_name, last_name
            FROM customers
            WHERE customer_id = %s AND is_active = TRUE
            LIMIT 1
            """,
            (customer_id,),
        )
        existing = cursor.fetchone()
        if not existing:
            flash("Customer not found or already deactivated.", "error")
            return redirect(url_for("customers.customer"))

        cursor.execute(
            "UPDATE customers SET is_active = FALSE WHERE customer_id = %s AND is_active = TRUE",
            (customer_id,),
        )

    _log_audit(
        action="Customer Deactivated",
        details=f"Soft-deactivated CUST-{customer_id} ('{existing['first_name']} {existing['last_name']}').",
        entity_id=customer_id,
    )
    flash(f"Customer {existing['first_name']} {existing['last_name']} deactivated.", "success")
    return redirect(url_for("customers.customer"))