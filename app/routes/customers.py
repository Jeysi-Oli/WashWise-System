"""
==============================================================================
MODULE: app/routes/customers.py
DESCRIPTION: Customer registration, editing (with RBAC field security), and
             soft-deactivation to preserve historical order integrity.
==============================================================================
"""

from flask import (
    Blueprint, render_template, request, redirect, url_for, flash, session
)
from app.db import get_db_cursor
from app.utils import login_required, role_required

bp = Blueprint('customers', __name__)


@bp.route('/customer', methods=['GET', 'POST'])
@login_required
def customer():
    """
    GET:  Lists all active customers.
    POST: Creates a new customer record.
    """
    if request.method == 'POST':
        first_name = request.form.get('first_name', '').strip()
        last_name = request.form.get('last_name', '').strip()
        contact_number = request.form.get('contact_number', '').strip()
        address = request.form.get('address', '').strip()

        if not (first_name and last_name and contact_number and address):
            flash("Please fill in all customer fields.", "error")
            return redirect(url_for('customers.customer'))

        with get_db_cursor(commit=True) as cursor:
            cursor.execute("""
                INSERT INTO customers
                (first_name, last_name, contact_number, address)
                VALUES (%s, %s, %s, %s)
            """, (first_name, last_name, contact_number, address))

        flash(f"Customer {first_name} {last_name} saved!", "success")
        return redirect(url_for('customers.customer'))

    with get_db_cursor() as cursor:
        cursor.execute("""
            SELECT * FROM customers
            WHERE is_active = TRUE
            ORDER BY created_at DESC
        """)
        all_customers = cursor.fetchall()

    return render_template(
        'dashboard/customers.html',
        customers=all_customers
    )


@bp.route('/customer/edit/<int:customer_id>', methods=['POST'])
@login_required
def edit_customer(customer_id):
    """Updates customer details. Enforces RBAC so only Owners can edit names."""
    contact_number = request.form.get('contact_number', '').strip()
    address = request.form.get('address', '').strip()

    if session.get('role') == 'Owner':
        first_name = request.form.get('first_name', '').strip()
        last_name = request.form.get('last_name', '').strip()

        with get_db_cursor(commit=True) as cursor:
            cursor.execute("""
                UPDATE customers
                SET first_name = %s, last_name = %s, contact_number = %s, address = %s
                WHERE customer_id = %s
            """, (first_name, last_name, contact_number, address, customer_id))
    else:
        with get_db_cursor(commit=True) as cursor:
            cursor.execute("""
                UPDATE customers
                SET contact_number = %s, address = %s
                WHERE customer_id = %s
            """, (contact_number, address, customer_id))

    flash("Customer details updated.", "success")
    return redirect(url_for('customers.customer'))


@bp.route('/customer/deactivate/<int:customer_id>', methods=['POST'])
@login_required
@role_required('Owner')
def deactivate_customer(customer_id):
    """Soft-deactivates a customer so past orders and sales analytics remain intact."""
    with get_db_cursor(commit=True) as cursor:
        cursor.execute(
            "UPDATE customers SET is_active = FALSE WHERE customer_id = %s",
            (customer_id,)
        )
    flash("Customer deactivated.", "success")
    return redirect(url_for('customers.customer'))