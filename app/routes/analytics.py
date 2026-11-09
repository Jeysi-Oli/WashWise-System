"""
==============================================================================
MODULE: app/routes/analytics.py
DESCRIPTION: Sales analytics page plus JSON endpoints consumed by Chart.js.
All endpoints return data in {labels, values} format.
==============================================================================
"""

from flask import Blueprint, render_template, request, jsonify
from app.db import get_db_cursor
from app.utils import login_required

bp = Blueprint('analytics', __name__)


@bp.route('/analytics')
@login_required
def index():
    """Renders the analytics dashboard shell (charts loaded via JS)."""
    return render_template('dashboard/analytics.html')


@bp.route('/api/analytics/summary')
@login_required
def summary():
    """KPI summary for the top cards."""
    with get_db_cursor() as cursor:
        cursor.execute("""
            SELECT COALESCE(SUM(amount), 0) AS total
            FROM payments
            WHERE DATE(paid_at) = CURDATE() AND payment_status = 'paid'
        """)
        today_sales = float(cursor.fetchone()['total'])

        cursor.execute(
            "SELECT COUNT(*) AS cnt FROM orders WHERE DATE(created_at) = CURDATE()"
        )
        orders_today = cursor.fetchone()['cnt']

        cursor.execute("""
            SELECT COUNT(*) AS cnt FROM orders
            WHERE status IN ('pending', 'in process', 'ready')
        """)
        pending_orders = cursor.fetchone()['cnt']

        cursor.execute(
            "SELECT COUNT(*) AS cnt FROM customers WHERE is_active = TRUE"
        )
        total_customers = cursor.fetchone()['cnt']

    return jsonify({
        'today_sales': today_sales,
        'orders_today': orders_today,
        'pending_orders': pending_orders,
        'total_customers': total_customers
    })


@bp.route('/api/analytics/sales-trend')
@login_required
def sales_trend():
    """Daily revenue over the last N days (default 30)."""
    days = max(1, min(int(request.args.get('days', 30)), 365))
    with get_db_cursor() as cursor:
        cursor.execute("""
            SELECT DATE(paid_at) AS date, SUM(amount) AS revenue
            FROM payments
            WHERE paid_at >= DATE_SUB(CURDATE(), INTERVAL %s DAY)
              AND payment_status = 'paid'
            GROUP BY DATE(paid_at)
            ORDER BY date ASC
        """, (days,))
        rows = cursor.fetchall()

    return jsonify({
        'labels': [r['date'].isoformat() for r in rows],
        'values': [float(r['revenue']) for r in rows]
    })


@bp.route('/api/analytics/service-breakdown')
@login_required
def service_breakdown():
    """Revenue and order count grouped by service."""
    with get_db_cursor() as cursor:
        cursor.execute("""
            SELECT s.service_name,
                   SUM(oi.subtotal) AS revenue,
                   COUNT(DISTINCT oi.order_id) AS order_count
            FROM order_items oi
            JOIN services s ON oi.service_id = s.service_id
            JOIN orders o   ON oi.order_id    = o.order_id
            WHERE o.status != 'cancelled'
            GROUP BY s.service_name
            ORDER BY revenue DESC
        """)
        rows = cursor.fetchall()

    return jsonify({
        'labels': [r['service_name'] for r in rows],
        'values': [float(r['revenue']) for r in rows],
        'counts': [r['order_count'] for r in rows]
    })


@bp.route('/api/analytics/payment-methods')
@login_required
def payment_methods():
    """Revenue distribution across payment methods."""
    with get_db_cursor() as cursor:
        cursor.execute("""
            SELECT payment_method,
                   SUM(amount) AS revenue,
                   COUNT(*) AS txn_count
            FROM payments
            WHERE payment_status = 'paid'
            GROUP BY payment_method
            ORDER BY revenue DESC
        """)
        rows = cursor.fetchall()

    return jsonify({
        'labels': [r['payment_method'] for r in rows],
        'values': [float(r['revenue']) for r in rows],
        'counts': [r['txn_count'] for r in rows]
    })


@bp.route('/api/analytics/top-customers')
@login_required
def top_customers():
    """Top 10 customers by lifetime revenue."""
    with get_db_cursor() as cursor:
        cursor.execute("""
            SELECT c.first_name, c.last_name,
                   SUM(p.amount) AS total_spent,
                   COUNT(DISTINCT o.order_id) AS order_count
            FROM payments p
            JOIN orders o    ON p.order_id    = o.order_id
            JOIN customers c ON o.customer_id = c.customer_id
            WHERE p.payment_status = 'paid'
            GROUP BY c.customer_id
            ORDER BY total_spent DESC
            LIMIT 10
        """)
        rows = cursor.fetchall()

    return jsonify({
        'labels': [f"{r['first_name']} {r['last_name']}" for r in rows],
        'values': [float(r['total_spent']) for r in rows],
        'counts': [r['order_count'] for r in rows]
    })