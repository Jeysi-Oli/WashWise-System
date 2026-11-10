from flask import (
    Blueprint, render_template, request, redirect, url_for, flash
)
from app.db import get_db_cursor
from app.utils import login_required
from flask import session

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

from app.utils import login_required, role_required

@bp.route('/customer/edit/<int:customer_id>', methods=['POST'])
@login_required
def edit_customer(customer_id):
    """Updates customer details. Enforces field-level security."""
    contact_number = request.form['contact_number'].strip()
    address = request.form['address'].strip()
    
    # Owner: All fields can be updated
    if session.get('role') == 'Owner':
        first_name = request.form['first_name'].strip()
        last_name = request.form['last_name'].strip()
        
        with get_db_cursor(commit=True) as cursor:
            cursor.execute("""
                UPDATE customers 
                SET first_name = %s, last_name = %s, contact_number = %s, address = %s
                WHERE customer_id = %s
            """, (first_name, last_name, contact_number, address, customer_id))
    else:
        # Staff: Only contact_number and address can be updated
        with get_db_cursor(commit=True) as cursor:
            cursor.execute("""
                UPDATE customers 
                SET contact_number = %s, address = %s
                WHERE customer_id = %s
            """, (contact_number, address, customer_id))
            
    flash("Customer details updated successfully.", "success")
    return redirect(url_for('customers.customer'))

@bp.route('/customer/deactivate/<int:customer_id>', methods=['POST'])
@login_required
@role_required('Owner') # Owner only!
def deactivate_customer(customer_id):
    """Soft-deletes a customer."""
    with get_db_cursor(commit=True) as cursor:
        cursor.execute("UPDATE customers SET is_active = FALSE WHERE customer_id = %s", (customer_id,))
    flash("Customer deactivated. They will no longer appear in the order list.", "success")
    return redirect(url_for('customers.customer'))