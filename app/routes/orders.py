"""
==============================================================================
MODULE: app/routes/orders.py
DESCRIPTION: Order creation and listing. Writes to both orders and order_items
to support multi-service receipts and historical pricing snapshots.
==============================================================================
"""

from flask import (
    Blueprint, render_template, request, redirect, url_for, flash, session
)
from app.db import get_db_cursor
from app.utils import login_required
from datetime import datetime
import random
import mysql.connector

bp = Blueprint('orders', __name__)


def _generate_order_number():
    """Produces a nearly-unique order number: ORD-YYYYMMDD-HHMMSS-RRR."""
    ts = datetime.now().strftime('%Y%m%d-%H%M%S')
    return f"ORD-{ts}-{random.randint(100, 999)}"


@bp.route('/orders', methods=['GET', 'POST'])
@login_required
def orders():
    """
    GET:  Lists customers, services, and recent orders.
    POST: Creates an order plus one order_item (amount recomputed server-side).
    """
    if request.method == 'POST':
        try:
            customer_id = int(request.form['customer_id'])
            service_id = int(request.form['service_id'])
            weight_kg = float(request.form['weight_kg'])
        except (KeyError, ValueError):
            flash("Invalid input. Please check the form.", "error")
            return redirect(url_for('orders.orders'))

        notes = request.form.get('notes', '').strip() or None
        user_id = session.get('user_id')

        if weight_kg <= 0:
            flash("Quantity must be greater than zero.", "error")
            return redirect(url_for('orders.orders'))

        order_number = None
        for attempt in range(3):
            candidate = _generate_order_number()
            try:
                with get_db_cursor(commit=True) as cursor:
                    cursor.execute(
                        "SELECT * FROM services WHERE service_id = %s AND is_active = TRUE",
                        (service_id,)
                    )
                    service = cursor.fetchone()
                    if not service:
                        flash("Service unavailable.", "error")
                        return redirect(url_for('orders.orders'))

                    rate_applied = float(service['price'])
                    subtotal = round(rate_applied * weight_kg, 2)

                    unit_type = (
                        'piece' if service['service_type'] in ('per_piece', 'fixed')
                        else 'kg'
                    )

                    cursor.execute("""
                        INSERT INTO orders
                        (order_number, customer_id, user_id, total_weight_kg,
                         subtotal_amount, discount_amount, total_amount,
                         status, notes)
                        VALUES (%s, %s, %s, %s, %s, 0, %s, 'pending', %s)
                    """, (
                        candidate, customer_id, user_id, weight_kg,
                        subtotal, subtotal, notes
                    ))
                    order_id = cursor.lastrowid

                    cursor.execute("""
                        INSERT INTO order_items
                        (order_id, service_id, service_name, quantity,
                         unit_type, rate_applied, subtotal)
                        VALUES (%s, %s, %s, %s, %s, %s, %s)
                    """, (
                        order_id, service_id, service['service_name'],
                        weight_kg, unit_type, rate_applied, subtotal
                    ))

                order_number = candidate
                break
            except mysql.connector.IntegrityError:
                if attempt == 2:
                    raise
                continue

        flash(f"Order {order_number} created successfully.", "success")
        return redirect(url_for('orders.orders'))

    # GET — load form lookups and order history (aliased to match template expectations)
    with get_db_cursor() as cursor:
        cursor.execute("""
            SELECT * FROM customers
            WHERE is_active = TRUE
            ORDER BY last_name ASC
        """)
        customers_list = cursor.fetchall()

        cursor.execute("""
            SELECT * FROM services
            WHERE is_active = TRUE
            ORDER BY service_name
        """)
        services_list = cursor.fetchall()

        cursor.execute("""
            SELECT
                o.order_id,
                o.order_number,
                o.total_amount,
                o.status,
                o.created_at,
                c.first_name,
                c.last_name,
                GROUP_CONCAT(DISTINCT oi.service_name SEPARATOR ', ') AS service_name,
                o.total_weight_kg AS weight_kg
            FROM orders o
            JOIN customers c ON o.customer_id = c.customer_id
            LEFT JOIN order_items oi ON o.order_id = oi.order_id
            GROUP BY o.order_id
            ORDER BY o.created_at DESC
            LIMIT 100
        """)
        orders_list = cursor.fetchall()

    return render_template(
        'dashboard/orders.html',
        customers=customers_list,
        services=services_list,
        orders=orders_list
    )