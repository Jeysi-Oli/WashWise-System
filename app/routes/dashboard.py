"""
==============================================================================
MODULE: app/routes/dashboard.py
DESCRIPTION: Role-Based Operational Dashboard (Owner vs. Staff), Live
             Notification Engine, and Dedicated Owner Settings (/settings).
==============================================================================
"""

from flask import (
    Blueprint, render_template, request, session,
    flash, redirect, url_for, jsonify
)
from app.utils import login_required, role_required
from app.db import get_db_cursor

bp = Blueprint('dashboard', __name__)


def _build_notifications_for_user(user_id, role):
    """Builds a live notification feed tailored to the user's role."""
    notifications = []

    try:
        with get_db_cursor() as cursor:
            if role == 'Owner':
                cursor.execute("SELECT COUNT(*) AS cnt FROM users WHERE is_active = FALSE")
                pending_user_cnt = cursor.fetchone()['cnt']
                if pending_user_cnt > 0:
                    notifications.append({
                        'title': 'New Account Request' if pending_user_cnt == 1 else f'{pending_user_cnt} Account Requests',
                        'message': 'A team member is waiting for your approval in Settings.',
                        'time': 'Needs approval',
                        'tone': 'amber',
                        'url': url_for('dashboard.settings')
                    })

            # Ready orders (Shop-wide for Owner, Assigned for Staff)
            if role == 'Owner':
                cursor.execute("""
                    SELECT o.order_number, c.first_name, c.last_name, o.ready_at, o.created_at
                    FROM orders o
                    JOIN customers c ON o.customer_id = c.customer_id
                    WHERE o.status = 'ready'
                    ORDER BY COALESCE(o.ready_at, o.created_at) DESC
                    LIMIT 3
                """)
            else:
                cursor.execute("""
                    SELECT o.order_number, c.first_name, c.last_name, o.ready_at, o.created_at
                    FROM orders o
                    JOIN customers c ON o.customer_id = c.customer_id
                    WHERE o.status = 'ready' AND o.user_id = %s
                    ORDER BY COALESCE(o.ready_at, o.created_at) DESC
                    LIMIT 3
                """, (user_id,))

            for row in cursor.fetchall():
                ts = row.get('ready_at') or row.get('created_at')
                notifications.append({
                    'title': f"Ready for Pickup: {row['order_number']}",
                    'message': f"{row['first_name']} {row['last_name']}'s laundry is ready.",
                    'time': ts.strftime('%b %d, %I:%M %p') if ts else 'Today',
                    'tone': 'teal',
                    'url': url_for('orders.orders')
                })

            # Pending orders
            if role == 'Owner':
                cursor.execute("""
                    SELECT o.order_number, c.first_name, c.last_name, o.created_at
                    FROM orders o
                    JOIN customers c ON o.customer_id = c.customer_id
                    WHERE o.status = 'pending'
                    ORDER BY o.created_at DESC
                    LIMIT 3
                """)
            else:
                cursor.execute("""
                    SELECT o.order_number, c.first_name, c.last_name, o.created_at
                    FROM orders o
                    JOIN customers c ON o.customer_id = c.customer_id
                    WHERE o.status = 'pending' AND o.user_id = %s
                    ORDER BY o.created_at DESC
                    LIMIT 3
                """, (user_id,))

            for row in cursor.fetchall():
                ts = row.get('created_at')
                notifications.append({
                    'title': f"Pending Order: {row['order_number']}",
                    'message': f"Order for {row['first_name']} {row['last_name']} is waiting.",
                    'time': ts.strftime('%b %d, %I:%M %p') if ts else 'Today',
                    'tone': 'blue',
                    'url': url_for('orders.orders')
                })
    except Exception as err:
        print(f"[NOTIFICATIONS ERROR] {err}")

    return notifications[:8]


@bp.app_context_processor
def inject_global_notifications():
    """Injects `notifications` and `notif_count` into all templates."""
    user_id = session.get('user_id')
    if not user_id:
        return {'notifications': [], 'notif_count': 0}

    role = session.get('role', 'Staff')
    notif_items = _build_notifications_for_user(user_id, role)
    return {
        'notifications': notif_items,
        'notif_count': len(notif_items)
    }


@bp.route('/dashboard')
@login_required
def index():
    """
    Renders the RBAC Dashboard:
    - Owner View: Total Sales Today, Shop-wide Pending, In-Progress, Completed Today,
                  ALL Recent Orders, plus the 4 Merged Chart.js Business Analytics graphs.
    - Staff View: My Assigned Orders Today, My Pending, My In-Progress, My Completed Today,
                  and ONLY the staff member's own Recent Orders.
    """
    user_id = session.get('user_id')
    role = session.get('role')

    today_sales = 0.0
    assigned_count = 0

    with get_db_cursor() as cursor:
        if role == 'Owner':
            # Owner KPI 1: Total Sales Today (Paid)
            cursor.execute("""
                SELECT COALESCE(SUM(amount), 0) AS total
                FROM payments
                WHERE DATE(paid_at) = CURDATE() AND payment_status = 'paid'
            """)
            today_sales = float(cursor.fetchone()['total'])

            # Owner KPI 2: Shop-wide Pending Orders
            cursor.execute("SELECT COUNT(*) AS cnt FROM orders WHERE status = 'pending'")
            pending_count = cursor.fetchone()['cnt']

            # Owner KPI 3: Shop-wide In-Progress Orders
            cursor.execute("SELECT COUNT(*) AS cnt FROM orders WHERE status = 'in process'")
            in_progress_count = cursor.fetchone()['cnt']

            # Owner KPI 4: Shop-wide Completed Today
            cursor.execute("""
                SELECT COUNT(*) AS cnt FROM orders
                WHERE status = 'completed'
                  AND DATE(COALESCE(claimed_at, updated_at, created_at)) = CURDATE()
            """)
            completed_count = cursor.fetchone()['cnt']

            # Owner Recent Orders: All shop orders
            cursor.execute("""
                SELECT
                    o.order_id,
                    o.order_number,
                    c.customer_id,
                    c.first_name,
                    c.last_name,
                    c.address,
                    o.total_amount,
                    o.status,
                    GROUP_CONCAT(DISTINCT oi.service_name SEPARATOR ', ') AS service_name
                FROM orders o
                JOIN customers c ON o.customer_id = c.customer_id
                LEFT JOIN order_items oi ON o.order_id = oi.order_id
                GROUP BY o.order_id
                ORDER BY o.created_at DESC
                LIMIT 8
            """)
            recent_orders = cursor.fetchall()

        else:
            # Staff KPI 1: My Assigned Orders Today
            cursor.execute("""
                SELECT COUNT(*) AS cnt FROM orders
                WHERE user_id = %s AND DATE(created_at) = CURDATE()
            """, (user_id,))
            assigned_count = cursor.fetchone()['cnt']

            # Staff KPI 2: My Pending Orders
            cursor.execute("""
                SELECT COUNT(*) AS cnt FROM orders
                WHERE user_id = %s AND status = 'pending'
            """, (user_id,))
            pending_count = cursor.fetchone()['cnt']

            # Staff KPI 3: My In-Progress Orders
            cursor.execute("""
                SELECT COUNT(*) AS cnt FROM orders
                WHERE user_id = %s AND status = 'in process'
            """, (user_id,))
            in_progress_count = cursor.fetchone()['cnt']

            # Staff KPI 4: My Completed Today
            cursor.execute("""
                SELECT COUNT(*) AS cnt FROM orders
                WHERE user_id = %s AND status = 'completed'
                  AND DATE(COALESCE(claimed_at, updated_at, created_at)) = CURDATE()
            """, (user_id,))
            completed_count = cursor.fetchone()['cnt']

            # Staff Recent Orders: Only orders handled by this staff member
            cursor.execute("""
                SELECT
                    o.order_id,
                    o.order_number,
                    c.customer_id,
                    c.first_name,
                    c.last_name,
                    c.address,
                    o.total_amount,
                    o.status,
                    GROUP_CONCAT(DISTINCT oi.service_name SEPARATOR ', ') AS service_name
                FROM orders o
                JOIN customers c ON o.customer_id = c.customer_id
                LEFT JOIN order_items oi ON o.order_id = oi.order_id
                WHERE o.user_id = %s
                GROUP BY o.order_id
                ORDER BY o.created_at DESC
                LIMIT 8
            """, (user_id,))
            recent_orders = cursor.fetchall()

    return render_template(
        'dashboard/index.html',
        today_sales=today_sales,
        assigned_count=assigned_count,
        pending_count=pending_count,
        in_progress_count=in_progress_count,
        completed_count=completed_count,
        recent_orders=recent_orders
    )


# ==============================================================================
# OWNER SETTINGS PAGE (/settings)
# ==============================================================================

@bp.route('/settings')
@login_required
@role_required('Owner')
def settings():
    """Renders the Owner Settings page for Sign-Up access, approvals, and SMS."""
    with get_db_cursor() as cursor:
        cursor.execute("""
            SELECT user_id, first_name, last_name, username, email, role, created_at
            FROM users WHERE is_active = FALSE ORDER BY created_at DESC
        """)
        pending_users = cursor.fetchall()

        cursor.execute("""
            SELECT user_id, first_name, last_name, username, email, role, last_login_at
            FROM users WHERE is_active = TRUE ORDER BY role ASC, first_name ASC
        """)
        active_users = cursor.fetchall()

        cursor.execute("SELECT setting_value FROM system_settings WHERE setting_key = 'registration_open'")
        reg_setting = cursor.fetchone()
        registration_open = (reg_setting['setting_value'] == 'true') if reg_setting else False

        cursor.execute("SELECT setting_value FROM system_settings WHERE setting_key = 'sms_template'")
        sms_row = cursor.fetchone()
        raw_sms = (
            sms_row['setting_value']
            if sms_row and sms_row.get('setting_value')
            else "Your laundry order at BM's Laundry Shop is now ready for pickup. Thank you!"
        )
        # Clean any legacy curly-brace placeholders so the Owner sees plain English
        sms_template = raw_sms.replace("{name}", "").replace("{order_num}", "").strip()

    return render_template(
        'dashboard/settings.html',
        pending_users=pending_users,
        active_users=active_users,
        registration_open=registration_open,
        sms_template=sms_template
    )


@bp.route('/update_sms_template', methods=['POST'])
@login_required
@role_required('Owner')
def update_sms_template():
    new_template = request.form.get('sms_template', '').strip()
    if not new_template:
        flash("Please enter a text message before saving.", "error")
        return redirect(url_for('dashboard.settings'))

    with get_db_cursor(commit=True) as cursor:
        cursor.execute("SELECT setting_key FROM system_settings WHERE setting_key = 'sms_template'")
        if cursor.fetchone():
            cursor.execute(
                "UPDATE system_settings SET setting_value = %s WHERE setting_key = 'sms_template'",
                (new_template,)
            )
        else:
            cursor.execute(
                "INSERT INTO system_settings (setting_key, setting_value) VALUES ('sms_template', %s)",
                (new_template,)
            )

    flash("Text message notification saved.", "success")
    return redirect(url_for('dashboard.settings'))


@bp.route('/approve_user/<int:user_id>', methods=['POST'])
@login_required
@role_required('Owner')
def approve_user(user_id):
    with get_db_cursor(commit=True) as cursor:
        cursor.execute("UPDATE users SET is_active = TRUE WHERE user_id = %s", (user_id,))
    flash("Team member approved! They can now sign in.", "success")
    return redirect(url_for('dashboard.settings'))


@bp.route('/reject_user/<int:user_id>', methods=['POST'])
@login_required
@role_required('Owner')
def reject_user(user_id):
    with get_db_cursor(commit=True) as cursor:
        cursor.execute("DELETE FROM users WHERE user_id = %s AND is_active = FALSE", (user_id,))
    flash("Account request declined.", "success")
    return redirect(url_for('dashboard.settings'))


@bp.route('/toggle_registration', methods=['POST'])
@login_required
@role_required('Owner')
def toggle_registration():
    with get_db_cursor(commit=True) as cursor:
        cursor.execute("SELECT setting_value FROM system_settings WHERE setting_key = 'registration_open'")
        row = cursor.fetchone()
        current = row['setting_value'] if row else 'false'
        new_status = 'false' if current == 'true' else 'true'
        cursor.execute(
            "UPDATE system_settings SET setting_value = %s WHERE setting_key = 'registration_open'",
            (new_status,)
        )
    flash(f"Staff Sign Up is now {'OPEN' if new_status == 'true' else 'CLOSED'}.", "success")
    return redirect(url_for('dashboard.settings'))