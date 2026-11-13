"""
==============================================================================
MODULE: app/routes/payments.py
DESCRIPTION: Payment processing (Cash, GCash, Maya) with Amount Received &
             Change calculation while recording exact order revenue.
==============================================================================
"""

from flask import (
    Blueprint, render_template, request, redirect, url_for, flash, session
)
from app.db import get_db_cursor
from app.utils import login_required

bp = Blueprint('payments', __name__)

ALLOWED_PAYMENT_METHODS = {'cash', 'gcash', 'maya'}


@bp.route('/payments', methods=['GET', 'POST'])
@login_required
def payments():
    """
    GET:  Lists unpaid orders and payment history with E-Receipt details.
    POST: Validates amount received, computes change, records the exact
          order total in `payments.amount`, and marks order completed.
    """
    if request.method == 'POST':
        try:
            order_id = int(request.form['order_id'])
        except (KeyError, ValueError):
            flash("Please select a valid order to pay.", "error")
            return redirect(url_for('payments.payments'))

        payment_method = request.form.get('payment_method', '').strip().lower()
        if payment_method not in ALLOWED_PAYMENT_METHODS:
            flash("Please select Cash, GCash, or Maya.", "error")
            return redirect(url_for('payments.payments'))

        transaction_reference = (
            request.form.get('transaction_reference', '').strip() or None
        )
        if payment_method in ('gcash', 'maya') and not transaction_reference:
            flash(f"Please enter the {payment_method.upper()} reference number.", "error")
            return redirect(url_for('payments.payments'))

        received_by = session.get('user_id')

        with get_db_cursor(commit=True) as cursor:
            cursor.execute("SELECT * FROM orders WHERE order_id = %s", (order_id,))
            order = cursor.fetchone()

            if not order:
                flash("Order not found.", "error")
                return redirect(url_for('payments.payments'))

            if order['status'] == 'cancelled':
                flash("Cannot process payment for a cancelled order.", "error")
                return redirect(url_for('payments.payments'))

            cursor.execute("""
                SELECT payment_id FROM payments
                WHERE order_id = %s AND payment_status = 'paid'
            """, (order_id,))
            if cursor.fetchone():
                flash("This order has already been paid.", "error")
                return redirect(url_for('payments.payments'))

            exact_amount = round(float(order['total_amount']), 2)

            # Validate Amount Received and compute Change
            raw_received = request.form.get('amount_tendered', '').strip()
            try:
                amount_received = round(float(raw_received), 2) if raw_received else exact_amount
            except ValueError:
                flash("Please enter a valid amount received.", "error")
                return redirect(url_for('payments.payments'))

            if amount_received < exact_amount:
                flash(
                    f"Amount received (₱{amount_received:.2f}) is less than the order total (₱{exact_amount:.2f}).",
                    "error"
                )
                return redirect(url_for('payments.payments'))

            change_due = round(amount_received - exact_amount, 2)

            # Store the exact order price in `payments.amount` so Sales Analytics remains 100% accurate
            cursor.execute("""
                INSERT INTO payments
                (order_id, received_by, amount, payment_method,
                 payment_provider, transaction_reference,
                 payment_status, paid_at)
                VALUES (%s, %s, %s, %s, 'manual', %s, 'paid', NOW())
            """, (
                order_id, received_by, exact_amount,
                payment_method, transaction_reference
            ))

            cursor.execute("""
                UPDATE orders
                SET status = 'completed', claimed_at = NOW()
                WHERE order_id = %s
            """, (order_id,))

        if payment_method == 'cash' and change_due > 0:
            flash(
                f"Payment confirmed for {order['order_number']}! Change: ₱{change_due:.2f}.",
                "success"
            )
        else:
            flash(
                f"Payment of ₱{exact_amount:.2f} confirmed for {order['order_number']}!",
                "success"
            )
        return redirect(url_for('payments.payments'))

    # GET — Fetch unpaid orders and payment history
    with get_db_cursor() as cursor:
        cursor.execute("""
            SELECT o.order_id, o.order_number, o.total_amount,
                   c.first_name, c.last_name
            FROM orders o
            JOIN customers c ON o.customer_id = c.customer_id
            WHERE o.status IN ('pending', 'in process', 'ready')
              AND NOT EXISTS (
                  SELECT 1 FROM payments p
                  WHERE p.order_id = o.order_id AND p.payment_status = 'paid'
              )
            ORDER BY o.created_at ASC
        """)
        pending_orders = cursor.fetchall()

        cursor.execute("""
            SELECT p.payment_id, p.amount, p.payment_method,
                   p.transaction_reference, p.payment_status, p.paid_at,
                   o.order_number, o.total_weight_kg,
                   c.first_name, c.last_name, c.contact_number,
                   u.first_name AS cashier_fname, u.last_name AS cashier_lname,
                   GROUP_CONCAT(DISTINCT oi.service_name SEPARATOR ', ') AS service_name
            FROM payments p
            JOIN orders o    ON p.order_id    = o.order_id
            JOIN customers c ON o.customer_id = c.customer_id
            LEFT JOIN users u ON p.received_by = u.user_id
            LEFT JOIN order_items oi ON o.order_id = oi.order_id
            GROUP BY p.payment_id
            ORDER BY p.paid_at DESC
            LIMIT 100
        """)
        payments_list = cursor.fetchall()

    return render_template(
        'dashboard/payments.html',
        pending_orders=pending_orders,
        payments=payments_list
    )