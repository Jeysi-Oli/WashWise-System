"""
==============================================================================
MODULE: app/utils.py
DESCRIPTION: Shared middleware and helper functions (decorators).
==============================================================================
"""

import os
import requests
from app.db import get_db_cursor
from functools import wraps
from flask import session, flash, redirect, url_for

def login_required(f):
    """Blocks access to unauthenticated users. Redirects to login page."""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            flash("Unauthorized access. Please log in first.", "error")
            return redirect(url_for('auth.login'))
        return f(*args, **kwargs)
    return decorated_function


def role_required(*allowed_roles):
    """
    Restricts a route to specific roles (e.g., Owner-only routes).
    Usage: @role_required('Owner')
    """
    def decorator(f):
        @wraps(f)
        def decorated_function(*args, **kwargs):
            if 'user_id' not in session:
                flash("Unauthorized access. Please log in first.", "error")
                return redirect(url_for('auth.login'))
            if session.get('role') not in allowed_roles:
                flash("You do not have permission to access this page.", "error")
                return redirect(url_for('public.index'))
            return f(*args, **kwargs)
        return decorated_function
    return decorator

# SMS Notification Function (Semaphore API Integration)
def send_sms_notification(phone_number, message, customer_id=None, order_id=None):
    """
    Sends an SMS via Semaphore API (Default Sender) and logs the result 
    to the sms_notifications table for auditing.
    """
    api_key = os.getenv('SEMAPHORE_API_KEY')
    
    if not api_key:
        print("[SMS ERROR] API Key is missing in .env")
        return False

    url = 'https://api.semaphore.co/api/v4/messages'
    payload = {
        'apikey': api_key,
        'number': phone_number,
        'message': message
    }

    status = 'failed'
    semaphore_id = None
    error_msg = None

    try:
        # A 5-second timeout is set to avoid hanging if Semaphore is unresponsive.
        response = requests.post(url, data=payload, timeout=5)
        
        if response.status_code == 200:
            status = 'sent'
            # Extract the message_id from the response for logging.
            try:
                res_data = response.json()
                if res_data and len(res_data) > 0:
                    semaphore_id = res_data[0].get('message_id')
            except ValueError:
                pass # If the response isn't JSON, we won't log the message_id.
            print(f"[SMS SUCCESS] Sent to {phone_number}")
        else:
            error_msg = response.text
            print(f"[SMS ERROR] Status {response.status_code}: {error_msg}")
            
    except requests.exceptions.RequestException as e:
        error_msg = str(e)
        print(f"[SMS EXCEPTION] {e}")

    # Log the SMS attempt to the database for auditing purposes.
    try:
        with get_db_cursor(commit=True) as cursor:
            cursor.execute("""
                INSERT INTO sms_notifications 
                (recipient_number, message_content, notification_type, order_id, customer_id, semaphore_message_id, semaphore_status, semaphore_error)
                VALUES (%s, %s, 'order_ready', %s, %s, %s, %s, %s)
            """, (phone_number, message, order_id, customer_id, semaphore_id, status, error_msg))
    except Exception as db_err:
        print(f"[SMS DB LOG ERROR] {db_err}")

    return status == 'sent'