"""
==============================================================================
MODULE: app/routes/orders.py
DESCRIPTION: Order creation, status lifecycle management (blocking unpaid
             orders from completion), and Combined Semaphore SMS E-Receipt.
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
    """Produces a unique tracking number: ORD-YYYYMMDD-HHMMSS-RRR."""
    ts = datetime.now().strftime('%Y%m%d-%H%M%S')
    return f"ORD-{ts}-{random.randint(100, 999)}"


@bp.route('/orders', methods=['GET', 'POST'])
@login_required
def orders():
    if request.method == 'POST':
        try:
            customer_id = int(request.form['customer_id'])
            service_id = int(request.form['service_id'])
            weight_kg = float(request.form['weight_kg'])
        except (KeyError, ValueError):
            flash("Please select a customer, a service, and enter a valid weight.", "error")
            return redirect(url_for('orders.orders'))

        notes = request.form.get('notes', '').strip() or None
        user_id = session.get('user_id')

        if weight_kg <= 0:
            flash("Weight or quantity must be greater than zero.", "error")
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
                        flash("Selected service is no longer available.", "error")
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

        flash(f"Order {order_number} created!", "success")
        return redirect(url_for('orders.orders'))

    with get_db_cursor() as cursor:
        cursor.execute("""
            SELECT * FROM customers
            WHERE is_active = TRUE
            ORDER BY first_name ASC, last_name ASC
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
                o.total_weight_kg AS weight_kg,
                EXISTS(
                    SELECT 1 FROM payments p
                    WHERE p.order_id = o.order_id AND p.payment_status = 'paid'
                ) AS is_paid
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


@bp.route('/orders/update_status/<int:order_id>', methods=['POST'])
@login_required
def update_status(order_id):
    new_status = request.form.get('status')
    role = session.get('role')

    if new_status in ('cancelled', 'voided') and role != 'Owner':
        flash("Only the shop owner can cancel an order.", "error")
        return redirect(url_for('orders.orders'))

    valid_statuses = ['in process', 'ready', 'completed', 'cancelled', 'voided']
    if new_status not in valid_statuses:
        flash("Please select a valid order status.", "error")
        return redirect(url_for('orders.orders'))

    order_info = None

    with get_db_cursor(commit=True) as cursor:
        cursor.execute("SELECT status, order_number FROM orders WHERE order_id = %s", (order_id,))
        order = cursor.fetchone()

        if not order:
            flash("Order not found.", "error")
            return redirect(url_for('orders.orders'))

        if order['status'] in ('completed', 'cancelled', 'voided'):
            flash("This order is already completed or cancelled.", "error")
            return redirect(url_for('orders.orders'))

        # SECURITY RESTRICTION: Block 'completed' status if no paid record exists
        if new_status == 'completed':
            cursor.execute("""
                SELECT payment_id FROM payments
                WHERE order_id = %s AND payment_status = 'paid'
                LIMIT 1
            """, (order_id,))
            paid_record = cursor.fetchone()
            if not paid_record:
                flash(f"Cannot mark {order['order_number']} as Completed yet. Please record the payment first.", "error")
                return redirect(url_for('orders.orders'))

            cursor.execute("UPDATE orders SET status = %s, claimed_at = NOW() WHERE order_id = %s", (new_status, order_id))

        elif new_status == 'ready':
            cursor.execute("UPDATE orders SET status = %s, ready_at = NOW() WHERE order_id = %s", (new_status, order_id))

            # Query order, service, customer, and payment status for the combined SMS E-Receipt
            cursor.execute("""
                SELECT o.order_id, o.order_number, o.total_weight_kg, o.total_amount,
                       c.customer_id, c.first_name, c.contact_number,
                       GROUP_CONCAT(DISTINCT oi.service_name SEPARATOR ', ') AS service_name,
                       p.payment_method, p.payment_status
                FROM orders o
                JOIN customers c ON o.customer_id = c.customer_id
                LEFT JOIN order_items oi ON o.order_id = oi.order_id
                LEFT JOIN payments p ON o.order_id = p.order_id AND p.payment_status = 'paid'
                WHERE o.order_id = %s
                GROUP BY o.order_id, p.payment_id
                LIMIT 1
            """, (order_id,))
            order_info = cursor.fetchone()
        else:
            cursor.execute("UPDATE orders SET status = %s WHERE order_id = %s", (new_status, order_id))

    flash(f"Order {order['order_number']} marked as {new_status.upper()}.", "success")

    # --- AUTOMATIC SEMAPHORE SMS (COMBINED READY STATUS + ITEMIZED E-RECEIPT) ---
    if new_status == 'ready' and order_info and order_info['contact_number']:
        from app.utils import send_sms_notification

        with get_db_cursor() as cursor:
            cursor.execute("SELECT setting_value FROM system_settings WHERE setting_key = 'sms_template'")
            template_row = cursor.fetchone()

        base_msg = (
            template_row['setting_value'].strip()
            if template_row and template_row.get('setting_value')
            else "Your laundry order at BM's Laundry Shop is now ready for pickup. Thank you!"
        )
        clean_body = base_msg.replace("{name}", order_info['first_name']).replace("{order_num}", order_info['order_number']).strip()

        service_label = order_info.get('service_name') or 'Laundry'
        weight_val = float(order_info.get('total_weight_kg') or 0)
        total_val = float(order_info.get('total_amount') or 0)

        if order_info.get('payment_status') == 'paid':
            method_str = (order_info.get('payment_method') or 'CASH').upper()
            pay_status_str = f"PAID via {method_str}"
        else:
            pay_status_str = "UNPAID - Due on Pickup"

        # Single SMS containing both the ready greeting and the E-Receipt details
        combined_sms = (
            f"BM's Laundry Shop E-Receipt\n"
            f"Hi {order_info['first_name']}! {clean_body}\n"
            f"Order: {order_info['order_number']}\n"
            f"Service: {service_label} ({weight_val:g} kg)\n"
            f"Total: PHP {total_val:.2f} ({pay_status_str})"
        )

        phone = order_info['contact_number'].replace(" ", "").replace("-", "")
        send_sms_notification(
            phone,
            combined_sms,
            customer_id=order_info['customer_id'],
            order_id=order_id
        )

    return redirect(url_for('orders.orders'))