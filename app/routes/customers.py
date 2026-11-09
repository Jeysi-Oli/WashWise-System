"""
==============================================================================
MODULE: app/routes/customers.py
DESCRIPTION: Customer directory management (list + add).
==============================================================================
"""

from flask import (
    Blueprint, render_template, request, redirect, url_for, flash
)
from app.db import get_db_cursor
from app.utils import login_required

bp = Blueprint('customers', __name__)


@bp.route('/customer', methods=['GET', 'POST'])
@login_required
def customer():
    """
    GET:  Lists all active customers.
    POST: Creates a new customer.
    """
    if request.method == 'POST':
        first_name = request.form['first_name'].strip()
        last_name = request.form['last_name'].strip()
        contact_number = request.form['contact_number'].strip()
        email = request.form.get('email', '').strip() or None
        address = request.form['address'].strip()

        if not (first_name and last_name and contact_number and address):
            flash("All required fields must be filled.", "error")
            return redirect(url_for('customers.customer'))

        with get_db_cursor(commit=True) as cursor:
            cursor.execute("""
                INSERT INTO customers
                (first_name, last_name, contact_number, email, address)
                VALUES (%s, %s, %s, %s, %s)
            """, (first_name, last_name, contact_number, email, address))

        flash("Customer added successfully.", "success")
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