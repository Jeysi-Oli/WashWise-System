"""
==============================================================================
MODULE: app/routes/payments.py
DESCRIPTION: Payment processing and ledger.
==============================================================================
"""

from flask import (
    Blueprint, render_template, request, redirect, url_for, flash, session
)
from app.db import get_db_cursor
from app.utils import login_required

bp = Blueprint('payments', __name__)


@bp.route('/payments', methods=['GET', 'POST'])
@login_required
def payments():
    """
    GET:  Lists unpaid orders and payment history.
    POST: Records a payment and marks the associated order as completed.
    """
    if request.method == 'POST':
        try:
            order_id = int(request.form['order_id'])
        except (KeyError, ValueError):
            flash("Invalid order reference.", "error")
            return redirect(url_for('payments.payments'))

        payment_method = request.form['payment_method']
        transaction_reference = (
            request.form.get('transaction_reference', '').strip() or None
        )
        received_by = session.get('user_id')

        with get_db_cursor(commit=True) as cursor:
            cursor.execute(
                "SELECT * FROM orders WHERE order_id = %s",
                (order_id,)
            )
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

            amount = float(order['total_amount'])

            cursor.execute("""
                INSERT INTO payments
                (order_id, received_by, amount, payment_method,
                 payment_provider, transaction_reference,
                 payment_status, paid_at)
                VALUES (%s, %s, %s, %s, 'manual', %s, 'paid', NOW())
            """, (
                order_id, received_by, amount,
                payment_method, transaction_reference
            ))

            cursor.execute("""
                UPDATE orders
                SET status = 'completed', claimed_at = NOW()
                WHERE order_id = %s
            """, (order_id,))

        flash("Payment recorded. Order marked as completed.", "success")
        return redirect(url_for('payments.payments'))

    # GET — fetch pending orders and payment history (aliased for template)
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
            SELECT p.payment_id, o.order_number, p.amount,
                   p.payment_method, p.payment_status, p.paid_at,
                   c.first_name, c.last_name
            FROM payments p
            JOIN orders o    ON p.order_id    = o.order_id
            JOIN customers c ON o.customer_id = c.customer_id
            ORDER BY p.paid_at DESC
            LIMIT 100
        """)
        payments_list = cursor.fetchall()

    return render_template(
        'dashboard/payments.html',
        pending_orders=pending_orders,
        payments=payments_list
    )