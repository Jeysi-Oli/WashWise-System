"""
==============================================================================
MODULE: app/routes/dashboard.py
DESCRIPTION: Main dashboard view with KPI cards, recent orders, and Owner controls.
==============================================================================
"""

from flask import Blueprint, render_template, request, session, flash, redirect, url_for
from app.utils import login_required, role_required
from app.db import get_db_cursor

bp = Blueprint('dashboard', __name__)

@bp.route('/dashboard')
@login_required
def index():
    """Renders the dashboard with KPIs, recent orders, and Owner controls."""
    user_id = session.get('user_id')
    role = session.get('role')

    # 1. Set default values for dashboard metrics.
    pending_users = []
    registration_open = False
    sms_template = ""

    with get_db_cursor() as cursor:
        # ---------------------------------------------------------
        # 2. User-Specific Queries (All users can see the metrics)
        # ---------------------------------------------------------
        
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

        # ---------------------------------------------------------
        # 3. Owner Exclusive Queries (Only if the user is an Owner)
        # ---------------------------------------------------------
        if role == 'Owner':
            # Pending user registrations
            cursor.execute("""
                SELECT user_id, first_name, last_name, email, role, created_at 
                FROM users WHERE is_active = FALSE ORDER BY created_at DESC
            """)
            pending_users = cursor.fetchall()

            # Registration status
            cursor.execute("SELECT setting_value FROM system_settings WHERE setting_key = 'registration_open'")
            reg_setting = cursor.fetchone()
            registration_open = (reg_setting['setting_value'] == 'true') if reg_setting else False

            # SMS Template
            cursor.execute("SELECT setting_value FROM system_settings WHERE setting_key = 'sms_template'")
            sms_row = cursor.fetchone()
            sms_template = sms_row['setting_value'] if sms_row else ""

    # ---------------------------------------------------------
    # 4. Pass all data to the Dashboard Template
    # ---------------------------------------------------------
    return render_template(
        'dashboard/index.html',
        assigned_count=assigned_count,
        pending_count=pending_count,
        in_progress_count=in_progress_count,
        completed_count=completed_count,
        recent_orders=recent_orders,
        pending_users=pending_users if role == 'Owner' else None,
        registration_open=registration_open if role == 'Owner' else None,
        sms_template=sms_template if role == 'Owner' else None
    )

@bp.route('/update_sms_template', methods=['POST'])
@login_required
@role_required('Owner')
def update_sms_template():
    new_template = request.form.get('sms_template')
    with get_db_cursor(commit=True) as cursor:
        cursor.execute("UPDATE system_settings SET setting_value = %s WHERE setting_key = 'sms_template'", (new_template,))
    flash("SMS Template updated successfully.", "success")
    return redirect(url_for('dashboard.index'))

@bp.route('/approve_user/<int:user_id>', methods=['POST'])
@login_required
@role_required('Owner')
def approve_user(user_id):
    with get_db_cursor(commit=True) as cursor:
        cursor.execute("UPDATE users SET is_active = TRUE WHERE user_id = %s", (user_id,))
    flash("User approved successfully. They can now log in.", "success")
    return redirect(url_for('dashboard.index'))

@bp.route('/reject_user/<int:user_id>', methods=['POST'])
@login_required
@role_required('Owner')
def reject_user(user_id):
    with get_db_cursor(commit=True) as cursor:
        cursor.execute("DELETE FROM users WHERE user_id = %s AND is_active = FALSE", (user_id,))
    flash("User request rejected and removed.", "success")
    return redirect(url_for('dashboard.index'))

@bp.route('/toggle_registration', methods=['POST'])
@login_required
@role_required('Owner')
def toggle_registration():
    with get_db_cursor(commit=True) as cursor:
        cursor.execute("SELECT setting_value FROM system_settings WHERE setting_key = 'registration_open'")
        current = cursor.fetchone()['setting_value']
        new_status = 'false' if current == 'true' else 'true'
        cursor.execute("UPDATE system_settings SET setting_value = %s WHERE setting_key = 'registration_open'", (new_status,))
    flash(f"Registration is now {'OPEN' if new_status == 'true' else 'CLOSED'}.", "success")
    return redirect(url_for('dashboard.index'))