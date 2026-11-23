"""
==============================================================================
MODULE: app/utils.py
DESCRIPTION: Shared security middleware (RBAC decorators), phone normalization,
             and TextBee SMS integration with MySQL audit logging.
==============================================================================
"""

import logging
import re
from functools import wraps

import requests
from flask import (
    current_app,
    flash,
    g,
    jsonify,
    redirect,
    request,
    session,
    url_for,
)

from app.db import get_db_cursor
from config import Config

logger = logging.getLogger(__name__)

# Valid ENUM values matching database/schema.sql -> sms_notifications.notification_type
_VALID_SMS_TYPES = {"order_ready", "payment_received", "other"}


def _is_api_request() -> bool:
    """
    Detects whether the current request expects a JSON response (AJAX / API)
    rather than an HTML browser redirect.
    """
    if request.path.startswith("/api/") or request.is_json:
        return True
    if request.headers.get("X-Requested-With") == "XMLHttpRequest":
        return True
    return (
        request.accept_mimetypes["application/json"]
        > request.accept_mimetypes["text/html"]
    )


def _unauthorized_response(message: str = "Unauthorized access. Please log in first."):
    """Returns JSON 401 for API calls or redirects to login for browser requests."""
    if _is_api_request():
        return jsonify({"success": False, "error": message}), 401
    flash(message, "error")
    return redirect(url_for("auth.login"))


def _forbidden_response(message: str = "You do not have permission to access this resource."):
    """Returns JSON 403 for API calls or redirects to dashboard for browser requests."""
    if _is_api_request():
        return jsonify({"success": False, "error": message}), 403
    flash(message, "error")
    return redirect(url_for("dashboard.index"))


def _load_active_session_user():
    """
    Verifies the logged-in user against MySQL on every protected request.
    Uses flask.g to cache the result within the same request (avoids duplicate queries
    when @login_required and @role_required are stacked).

    Returns:
        dict | None: Active user record {'user_id', 'role', 'is_active', ...} or None.
    """
    user_id = session.get("user_id")
    if not user_id:
        return None

    # Return per-request cached user if already verified in this lifecycle
    if hasattr(g, "_verified_user"):
        return g._verified_user

    with get_db_cursor() as cursor:
        cursor.execute(
            """
            SELECT user_id, username, role, is_active
            FROM users
            WHERE user_id = %s
            LIMIT 1
            """,
            (user_id,),
        )
        user = cursor.fetchone()

    # Kick out immediately if account was deleted or deactivated by the Owner
    if not user or not user.get("is_active"):
        logger.warning(
            "[SECURITY] Revoked session for inactive/missing user_id=%s.",
            user_id,
        )
        session.clear()
        g._verified_user = None
        return None

    # Keep session role synchronized with live DB role (handles promotions/demotions)
    if session.get("role") != user["role"]:
        session["role"] = user["role"]

    g._verified_user = user
    g.current_user = user
    return user


def login_required(f):
    """Blocks access to unauthenticated or deactivated users."""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        user = _load_active_session_user()
        if user is None:
            return _unauthorized_response(
                "Your session has expired or your account is inactive. Please log in again."
            )
        return f(*args, **kwargs)
    return decorated_function


def role_required(*allowed_roles):
    """
    Restricts a route to specific active roles (e.g., Owner-only routes).
    Usage: @role_required('Owner')
    """
    def decorator(f):
        @wraps(f)
        def decorated_function(*args, **kwargs):
            user = _load_active_session_user()
            if user is None:
                return _unauthorized_response(
                    "Your session has expired or your account is inactive. Please log in again."
                )
            if user["role"] not in allowed_roles:
                logger.warning(
                    "[SECURITY] RBAC denied user_id=%s (role=%s) on %s.",
                    user["user_id"],
                    user["role"],
                    request.path,
                )
                return _forbidden_response(
                    "You do not have permission to access this page."
                )
            return f(*args, **kwargs)
        return decorated_function
    return decorator


def normalize_ph_phone(phone_number: str) -> str | None:
    """
    Normalizes Philippine mobile numbers into the standard 11-digit
    '09XXXXXXXXX' format for consistent storage and validation.

    Accepts formats such as:
        '0917-123-4567', '+63 917 123 4567', '639171234567', '9171234567'

    Returns:
        str | None: Normalized '09XXXXXXXXX' string, or None if invalid.
    """
    if not phone_number:
        return None

    # Strip all non-digit characters (spaces, hyphens, parentheses, plus sign)
    digits = re.sub(r"\D", "", str(phone_number))

    if digits.startswith("639") and len(digits) == 12:
        digits = "0" + digits[2:]
    elif digits.startswith("9") and len(digits) == 10:
        digits = "0" + digits

    if len(digits) == 11 and digits.startswith("09"):
        return digits
    return None


def _to_textbee_recipient(normalized_phone: str) -> str:
    """
    Converts a validated '09XXXXXXXXX' number to TextBee's international format.
    """
    return "+63" + normalized_phone[1:]


def _extract_textbee_batch_id(res_data: dict) -> str | None:
    """Safely extracts TextBee's SMS batch ID from a successful response."""
    data_block = res_data.get("data")
    if isinstance(data_block, dict):
        batch_id = data_block.get("smsBatchId")
        return str(batch_id)[:100] if batch_id is not None else None
    return None


def _log_sms_audit(
    recipient_number: str,
    message: str,
    notification_type: str,
    order_id,
    customer_id,
    provider_msg_id,
    status: str,
    error_msg: str | None,
) -> None:
    """
    Persists every SMS attempt (success or failure) to sms_notifications.
    Reuses the existing legacy-named provider columns to keep Messages and
    Reports compatible without a database migration.
    """
    safe_recipient = str(recipient_number or "")[:20]
    safe_type = (
        notification_type if notification_type in _VALID_SMS_TYPES else "other"
    )

    try:
        with get_db_cursor(commit=True) as cursor:
            cursor.execute(
                """
                INSERT INTO sms_notifications
                (
                    recipient_number,
                    message_content,
                    notification_type,
                    order_id,
                    customer_id,
                    philsms_message_id,
                    philsms_status,
                    philsms_error
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    safe_recipient,
                    message,
                    safe_type,
                    order_id,
                    customer_id,
                    provider_msg_id,
                    status,
                    error_msg,
                ),
            )
    except Exception as db_err:
        logger.error("[SMS DB LOG ERROR] Failed to log SMS audit record: %s", db_err)


def send_sms_notification(
    phone_number: str,
    message: str,
    customer_id=None,
    order_id=None,
    notification_type: str = "order_ready",
) -> bool:
    """
    Sends an SMS via TextBee and logs the result to sms_notifications.
    Designed to fail gracefully during offline demos without crashing POS routes.

    Args:
        phone_number: Customer mobile number (auto-normalized to 09XXXXXXXXX,
                      then formatted as +639XXXXXXXXX for TextBee).
        message: SMS body text.
        customer_id: Optional linked customer_id.
        order_id: Optional linked order_id.
        notification_type: One of 'order_ready', 'payment_received', 'other'.

    Returns:
        bool: True if TextBee accepted the message, False otherwise.
    """
    # Read from active Flask config when in app context, fallback to Config class
    try:
        api_key = current_app.config.get("TEXTBEE_API_KEY", Config.TEXTBEE_API_KEY)
        device_id = current_app.config.get(
            "TEXTBEE_DEVICE_ID", Config.TEXTBEE_DEVICE_ID
        )
        api_url = current_app.config.get("TEXTBEE_API_URL", Config.TEXTBEE_API_URL)
    except RuntimeError:
        api_key = Config.TEXTBEE_API_KEY
        device_id = Config.TEXTBEE_DEVICE_ID
        api_url = Config.TEXTBEE_API_URL

    normalized_phone = normalize_ph_phone(phone_number)
    if not normalized_phone:
        error_msg = f"Invalid Philippine mobile number format: '{phone_number}'"
        logger.warning("[SMS] %s", error_msg)
        _log_sms_audit(
            phone_number, message, notification_type, order_id, customer_id,
            None, "failed", error_msg,
        )
        return False

    if not api_key:
        error_msg = "TEXTBEE_API_KEY is missing in .env configuration."
        logger.warning("[SMS] %s", error_msg)
        _log_sms_audit(
            normalized_phone, message, notification_type, order_id, customer_id,
            None, "failed", error_msg,
        )
        return False

    textbee_recipient = _to_textbee_recipient(normalized_phone)
    headers = {
        "x-api-key": api_key,
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    payload = {
        "recipients": [textbee_recipient],
        "message": message,
    }
    if device_id:
        payload["deviceId"] = device_id

    status = "failed"
    provider_msg_id = None
    error_msg = None

    try:
        # Bound provider latency so an outage cannot stall POS routes.
        response = requests.post(api_url, json=payload, headers=headers, timeout=8)

        try:
            res_data = response.json()
        except ValueError:
            res_data = None

        data_block = res_data.get("data") if isinstance(res_data, dict) else None
        if (
            response.ok
            and isinstance(data_block, dict)
            and data_block.get("success") is True
        ):
            provider_msg_id = _extract_textbee_batch_id(res_data)
            status = "sent"
            logger.info(
                "[TEXTBEE SUCCESS] Sent to %s (batch_id=%s)",
                textbee_recipient,
                provider_msg_id,
            )
        else:
            api_msg = (
                data_block.get("message")
                if isinstance(data_block, dict)
                else None
            )
            api_msg = (
                api_msg
                or (
                    res_data.get("message")
                    if isinstance(res_data, dict)
                    else None
                )
                or response.text[:300]
            )
            error_msg = (
                f"TextBee rejected message (HTTP {response.status_code}): "
                f"{api_msg}"
            )
            logger.error("[TEXTBEE ERROR] %s", error_msg)

    except requests.exceptions.RequestException as exc:
        error_msg = f"Network/Timeout error: {exc}"
        logger.error("[TEXTBEE EXCEPTION] %s", error_msg)

    _log_sms_audit(
        normalized_phone,
        message,
        notification_type,
        order_id,
        customer_id,
        provider_msg_id,
        status,
        error_msg,
    )

    return status == "sent"