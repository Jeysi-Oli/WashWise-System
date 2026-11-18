"""
==============================================================================
MODULE: app/routes/messages.py
DESCRIPTION: SMS Messaging Center & Notification Logs aligned with washwise_db
             (orders.status, orders.order_number, customers.contact_number,
             services.service_name, sms_logs, and sms_notifications).
==============================================================================
"""

import os
import re
import requests
from flask import Blueprint, render_template, request, redirect, url_for, flash, session
from app.db import get_db_cursor
from app.utils import login_required

bp = Blueprint('messages', __name__)


def _ensure_sms_table():
    """Ensures the sms_logs table exists for manual and templated SMS dispatches."""
    with get_db_cursor(commit=True) as cursor:
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS sms_logs (
                sms_id INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
                customer_id INT UNSIGNED NULL,
                order_id INT UNSIGNED NULL,
                recipient_name VARCHAR(120) NOT NULL,
                phone_number VARCHAR(25) NOT NULL,
                message_type VARCHAR(50) NOT NULL DEFAULT 'Custom SMS',
                message_body TEXT NOT NULL,
                delivery_status VARCHAR(30) NOT NULL DEFAULT 'Sent',
                sent_by INT UNSIGNED NULL,
                created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
            ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
        """)


def _normalize_ph_phone(phone):
    """Formats a Philippine mobile number into standard 11-digit format (09XXXXXXXXX)."""
    digits = re.sub(r'\D', '', str(phone or ''))
    if digits.startswith('639') and len(digits) == 12:
        return '0' + digits[2:]
    if digits.startswith('9') and len(digits) == 10:
        return '0' + digits
    return digits


def _send_via_semaphore(phone_number, message_body):
    """
    Sends an SMS through Semaphore API if SEMAPHORE_API_KEY is configured.
    Falls back to 'Logged (Demo Mode)' when offline or during classroom testing.
    """
    api_key = os.getenv('SEMAPHORE_API_KEY', '').strip()
    sender_name = os.getenv('SEMAPHORE_SENDER_NAME', '').strip()

    if not api_key:
        return 'Logged (Demo Mode)'

    payload = {
        'apikey': api_key,
        'number': phone_number,
        'message': message_body
    }
    if sender_name:
        payload['sendername'] = sender_name

    try:
        resp = requests.post(
            'https://api.semaphore.co/api/v4/messages',
            data=payload,
            timeout=6
        )
        if resp.status_code in (200, 201):
            return 'Sent'
        return 'Logged (API Pending)'
    except Exception as e:
        print(f"[SEMAPHORE SMS INFO] {e}")
        return 'Logged (Offline Mode)'


@bp.route('/messages', methods=['GET', 'POST'])
@login_required
def messages():
    _ensure_sms_table()

    # --- POST: Dispatch SMS and Save Record ---
    if request.method == 'POST':
        customer_id = request.form.get('customer_id', type=int)
        order_id = request.form.get('order_id', type=int) or None
        message_type = request.form.get('message_type', 'Custom SMS').strip()
        message_body = request.form.get('message_body', '').strip()

        if not customer_id or not message_body:
            flash("Please select a customer and enter an SMS message.", "error")
            return redirect(url_for('messages.messages'))

        with get_db_cursor() as cursor:
            cursor.execute("""
                SELECT customer_id, first_name, last_name, contact_number
                FROM customers
                WHERE customer_id = %s
            """, (customer_id,))
            customer = cursor.fetchone()

        if not customer or not customer.get('contact_number'):
            flash("Selected customer does not have a valid contact number.", "error")
            return redirect(url_for('messages.messages'))

        recipient_name = f"{customer['first_name']} {customer['last_name']}".strip()
        clean_phone = _normalize_ph_phone(customer['contact_number'])

        if len(clean_phone) != 11 or not clean_phone.startswith('09'):
            flash("Customer contact number must be a valid 11-digit PH mobile number (09XXXXXXXXX).", "error")
            return redirect(url_for('messages.messages'))

        status = _send_via_semaphore(clean_phone, message_body)

        with get_db_cursor(commit=True) as cursor:
            cursor.execute("""
                INSERT INTO sms_logs
                (customer_id, order_id, recipient_name, phone_number, message_type, message_body, delivery_status, sent_by)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
            """, (
                customer_id,
                order_id,
                recipient_name,
                clean_phone,
                message_type,
                message_body,
                status,
                session.get('user_id')
            ))

        flash(f"SMS notification to {recipient_name} ({clean_phone}) recorded as {status}!", "success")
        return redirect(url_for('messages.messages'))

    # --- GET: Load Active Customers, Active Orders, and SMS History ---
    with get_db_cursor() as cursor:
        # 1. Load active customers using washwise_db.customers columns
        cursor.execute("""
            SELECT customer_id, first_name, last_name,
                   contact_number, contact_number AS phone_number
            FROM customers
            WHERE is_active = 1
            ORDER BY first_name ASC, last_name ASC
        """)
        customers = cursor.fetchall() or []
        customer_map = {c['customer_id']: c for c in customers}

        # 2. Load active orders using exact washwise_db.orders and services columns
        cursor.execute("""
            SELECT o.order_id,
                   o.order_number,
                   o.customer_id,
                   o.total_weight_kg,
                   o.total_amount,
                   o.status AS order_status,
                   c.first_name,
                   c.last_name,
                   GROUP_CONCAT(DISTINCT s.service_name SEPARATOR ', ') AS service_name
            FROM orders o
            JOIN customers c ON o.customer_id = c.customer_id
            LEFT JOIN order_items oi ON o.order_id = oi.order_id
            LEFT JOIN services s ON oi.service_id = s.service_id
            WHERE o.status IN ('pending', 'in process', 'ready')
            GROUP BY o.order_id, o.order_number, o.customer_id,
                     o.total_weight_kg, o.total_amount, o.status,
                     c.first_name, c.last_name
            ORDER BY o.order_id DESC
            LIMIT 50
        """)
        active_orders = cursor.fetchall() or []

        # 3. Load SMS logs from sms_logs
        cursor.execute("""
            SELECT l.sms_id, l.customer_id, l.order_id, l.recipient_name,
                   l.phone_number, l.message_type, l.message_body,
                   l.delivery_status, l.created_at
            FROM sms_logs l
            ORDER BY l.created_at DESC
            LIMIT 100
        """)
        sms_logs = list(cursor.fetchall() or [])

        # 4. Also merge any automated logs stored in sms_notifications (if present)
        try:
            cursor.execute("SELECT * FROM sms_notifications ORDER BY 1 DESC LIMIT 50")
            auto_notifs = cursor.fetchall() or []
            for an in auto_notifs:
                cid = an.get('customer_id')
                cust_info = customer_map.get(cid, {})
                rec_name = (
                    an.get('recipient_name')
                    or f"{cust_info.get('first_name', '')} {cust_info.get('last_name', '')}".strip()
                    or "Customer"
                )
                phone_val = (
                    an.get('phone_number')
                    or an.get('contact_number')
                    or an.get('recipient_phone')
                    or cust_info.get('contact_number', '')
                )
                msg_val = an.get('message_body') or an.get('message') or an.get('content') or ''
                status_val = an.get('delivery_status') or an.get('status') or 'Sent'
                date_val = an.get('created_at') or an.get('sent_at')

                if msg_val:
                    sms_logs.append({
                        'order_id': an.get('order_id'),
                        'recipient_name': rec_name,
                        'phone_number': phone_val,
                        'message_type': an.get('message_type') or 'Auto Pickup SMS',
                        'message_body': msg_val,
                        'delivery_status': str(status_val).title(),
                        'created_at': date_val
                    })
        except Exception:
            pass

        # Sort combined logs by created_at descending
        sms_logs.sort(
            key=lambda x: x.get('created_at') or 0,
            reverse=True
        )

        # 5. Summary KPI counts
        total_sent = len(sms_logs)

        cursor.execute("""
            SELECT COUNT(*) AS sent_today
            FROM sms_logs
            WHERE DATE(created_at) = CURDATE()
        """)
        sent_today = cursor.fetchone()['sent_today']

        cursor.execute("""
            SELECT COUNT(*) AS ready_pickup_count
            FROM orders
            WHERE status = 'ready'
        """)
        ready_pickup_count = cursor.fetchone()['ready_pickup_count']

    return render_template(
        'dashboard/messages.html',
        customers=customers,
        active_orders=active_orders,
        sms_logs=sms_logs,
        total_sent=total_sent,
        sent_today=sent_today,
        ready_pickup_count=ready_pickup_count
    )