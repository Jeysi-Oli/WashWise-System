"""
==============================================================================
MODULE: app/routes/dashboard.py
DESCRIPTION: Main dashboard view with KPI cards and recent orders.
==============================================================================
"""

from flask import Blueprint, render_template, session
from app.utils import login_required
from app.db import get_db_cursor

bp = Blueprint('dashboard', __name__)


@bp.route('/dashboard')
@login_required
def index():
    """Renders the dashboard with KPIs and recent orders."""
    user_id = session.get('user_id')

    with get_db_cursor() as cursor:
        # Orders assigned to the current user today
        cursor.execute("""
            SELECT COUNT(*) AS cnt FROM orders
            WHERE user_id = %s AND DATE(created_at) = CURDATE()
        """, (user_id,))
        assigned_count = cursor.fetchone()['cnt']

        # Pending orders (not yet paid / processed)
        cursor.execute(
            "SELECT COUNT(*) AS cnt FROM orders WHERE status = 'pending'"
        )
        pending_count = cursor.fetchone()['cnt']

        # In-progress orders
        cursor.execute(
            "SELECT COUNT(*) AS cnt FROM orders WHERE status = 'in process'"
        )
        in_progress_count = cursor.fetchone()['cnt']

        # Completed today (uses claimed_at or updated_at as fallback)
        cursor.execute("""
            SELECT COUNT(*) AS cnt FROM orders
            WHERE status = 'completed'
              AND DATE(COALESCE(claimed_at, updated_at)) = CURDATE()
        """)
        completed_count = cursor.fetchone()['cnt']

        # Recent orders (last 10) with concatenated services
        cursor.execute("""
            SELECT
                o.order_id,
                c.customer_id,
                c.first_name,
                c.last_name,
                c.address,
                o.status,
                GROUP_CONCAT(DISTINCT oi.service_name SEPARATOR ', ') AS service_name
            FROM orders o
            JOIN customers c ON o.customer_id = c.customer_id
            LEFT JOIN order_items oi ON o.order_id = oi.order_id
            GROUP BY o.order_id
            ORDER BY o.created_at DESC
            LIMIT 10
        """)
        recent_orders = cursor.fetchall()

    return render_template(
        'dashboard/index.html',
        assigned_count=assigned_count,
        pending_count=pending_count,
        in_progress_count=in_progress_count,
        completed_count=completed_count,
        recent_orders=recent_orders
    )