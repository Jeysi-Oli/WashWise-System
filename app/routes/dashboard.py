"""
==============================================================================
MODULE: app/routes/dashboard.py
DESCRIPTION: Role-Based Daily Operations Dashboard (Owner vs. Staff), Live
             San Jose Batangas Weather & Drying Advisory (with offline cache),
             Priority Pickup/Unpaid Queue, Global Search API, Live Notification
             Engine, Sidebar Profile Context, Dedicated Owner Settings,
             Protected Valid ID Inspection, and Security Audit Logging.
==============================================================================
"""

import json
import logging
import os
import time
import urllib.error
import urllib.request
from datetime import datetime

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    jsonify,
    make_response,
    redirect,
    render_template,
    request,
    send_from_directory,
    session,
    url_for,
)

from app.db import get_db_cursor
from app.utils import login_required, role_required

logger = logging.getLogger(__name__)

bp = Blueprint("dashboard", __name__)

MAX_SMS_TEMPLATE_LENGTH = 300
MAX_GLOBAL_SEARCH_LEN = 80
GLOBAL_SEARCH_LIMIT = 5
DEFAULT_SMS_TEMPLATE = (
    "Your laundry order at BM's Laundry Shop is now ready for pickup. Thank you!"
)

# Open-Meteo configuration locked to San Jose, Batangas (no API key required)
WEATHER_LOCATION_NAME = "San Jose, Batangas"
WEATHER_API_URL = (
    "https://api.open-meteo.com/v1/forecast"
    "?latitude=13.8778&longitude=121.1047"
    "&current=temperature_2m,relative_humidity_2m,precipitation,weather_code"
    "&daily=precipitation_probability_max"
    "&timezone=Asia%2FManila&forecast_days=1"
)
WEATHER_CACHE_KEY = "cached_weather_batangas"
WEATHER_CACHE_TTL_SECONDS = 900  # 15 minutes
_WEATHER_MEM_CACHE = {"fetched_at": 0.0, "data": None}


def _get_client_ip() -> str:
    """Returns the client IP address for security audit logging."""
    return (request.remote_addr or "127.0.0.1").strip()[:45]


def _escape_like_pattern(raw_term: str) -> str:
    """Escapes SQL LIKE wildcards so literal %, _, and \\ characters are searched safely."""
    escaped = raw_term.replace("\\", "\\\\")
    escaped = escaped.replace("%", "\\%")
    escaped = escaped.replace("_", "\\_")
    return f"%{escaped}%"


def _get_time_greeting() -> str:
    """Returns a time-of-day greeting for the Dashboard welcome capsule."""
    hour = datetime.now().hour
    if hour < 12:
        return "Good morning"
    if hour < 18:
        return "Good afternoon"
    return "Good evening"


def _describe_weather_code(code: int) -> str:
    """Maps a standard WMO weather interpretation code to a concise label."""
    if code == 0:
        return "Clear Sky"
    if code in (1, 2):
        return "Partly Cloudy"
    if code == 3:
        return "Overcast"
    if code in (45, 48):
        return "Foggy"
    if code in (51, 53, 55, 56, 57):
        return "Light Drizzle"
    if code in (61, 63, 65, 66, 67):
        return "Rain"
    if code in (80, 81, 82):
        return "Rain Showers"
    if code in (95, 96, 99):
        return "Thunderstorm"
    return "Cloudy"


def _build_drying_advisory(rain_prob: int, humidity: int, weather_code: int) -> tuple[str, str]:
    """
    Translates weather metrics into a practical laundry drying & demand advisory.

    Returns:
        tuple[str, str]: (severity_tone, advisory_message)
    """
    if rain_prob >= 60 or weather_code >= 61:
        return (
            "rain",
            "High rain risk — expect heavier drop-off volume and prioritize dryer scheduling.",
        )
    if humidity >= 80 or rain_prob >= 35:
        return (
            "humid",
            "Elevated humidity — allow extra dryer cycle time for heavy fabrics and comforters.",
        )
    return (
        "clear",
        "Favorable drying conditions — standard 24-hour laundry turnaround on track.",
    )


def _get_batangas_weather() -> dict:
    """
    Fetches current weather and daily rain probability for San Jose, Batangas
    from Open-Meteo with a 15-minute memory cache and database offline fallback.
    """
    now_ts = time.time()
    if (
        _WEATHER_MEM_CACHE["data"] is not None
        and (now_ts - _WEATHER_MEM_CACHE["fetched_at"]) < WEATHER_CACHE_TTL_SECONDS
    ):
        return _WEATHER_MEM_CACHE["data"]

    try:
        req = urllib.request.Request(
            WEATHER_API_URL,
            headers={"User-Agent": "WashWise-POS/1.0"},
        )
        with urllib.request.urlopen(req, timeout=2.0) as resp:
            payload = json.loads(resp.read().decode("utf-8"))

        current = payload.get("current") or {}
        daily = payload.get("daily") or {}
        rain_probs = daily.get("precipitation_probability_max") or [0]

        temp_c = round(float(current.get("temperature_2m", 0)), 1)
        humidity = int(round(float(current.get("relative_humidity_2m", 0))))
        weather_code = int(current.get("weather_code", 0))
        rain_prob = int(round(float(rain_probs[0] or 0)))

        condition = _describe_weather_code(weather_code)
        advisory_tone, advisory_text = _build_drying_advisory(
            rain_prob, humidity, weather_code
        )

        weather_data = {
            "available": True,
            "is_cached": False,
            "location": WEATHER_LOCATION_NAME,
            "temp_c": temp_c,
            "humidity": humidity,
            "rain_prob": rain_prob,
            "condition": condition,
            "advisory_tone": advisory_tone,
            "advisory": advisory_text,
            "updated_at": datetime.now().strftime("%I:%M %p"),
        }

        _WEATHER_MEM_CACHE["fetched_at"] = now_ts
        _WEATHER_MEM_CACHE["data"] = weather_data

        # Persist latest reading so offline mode still displays recent local weather
        try:
            with get_db_cursor(commit=True) as cursor:
                _upsert_setting(cursor, WEATHER_CACHE_KEY, json.dumps(weather_data))
        except Exception as db_exc:
            logger.debug("[WEATHER] Could not persist weather cache: %s", db_exc)

        return weather_data

    except (urllib.error.URLError, TimeoutError, ValueError, KeyError, OSError) as exc:
        logger.info("[WEATHER] Live weather unavailable, checking local cache: %s", exc)

    # Offline fallback: load last persisted weather reading from system_settings
    try:
        with get_db_cursor() as cursor:
            cursor.execute(
                "SELECT setting_value FROM system_settings WHERE setting_key = %s LIMIT 1",
                (WEATHER_CACHE_KEY,),
            )
            row = cursor.fetchone()
            if row and row.get("setting_value"):
                cached = json.loads(row["setting_value"])
                cached["is_cached"] = True
                cached["available"] = True
                return cached
    except Exception as cache_exc:
        logger.debug("[WEATHER] Failed reading persisted weather cache: %s", cache_exc)

    return {
        "available": False,
        "is_cached": True,
        "location": WEATHER_LOCATION_NAME,
        "temp_c": None,
        "humidity": None,
        "rain_prob": None,
        "condition": "Offline Mode",
        "advisory_tone": "neutral",
        "advisory": "Live weather forecast will sync automatically once internet is available.",
        "updated_at": "",
    }


def _log_audit(
    action: str,
    entity_type: str = "settings",
    status: str = "success",
    details: str = "",
    entity_id=None,
) -> None:
    """Records administrative and security events in the audit_log table."""
    actor_id = session.get("user_id")
    ip = _get_client_ip()
    ua = (
        request.user_agent.string[:255]
        if request.user_agent and request.user_agent.string
        else None
    )

    try:
        with get_db_cursor(commit=True) as cursor:
            cursor.execute(
                """
                INSERT INTO audit_log
                (user_id, action, entity_type, entity_id, ip_address, user_agent, new_values)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    actor_id,
                    action[:50],
                    entity_type[:50],
                    entity_id,
                    ip,
                    ua,
                    json.dumps({"status": status, "details": details}),
                ),
            )
    except Exception as exc:
        logger.error("[AUDIT LOG] Failed to record '%s': %s", action, exc)


def _upsert_setting(cursor, setting_key: str, setting_value: str) -> None:
    """Inserts or updates a key-value record inside system_settings safely."""
    cursor.execute(
        "SELECT setting_key FROM system_settings WHERE setting_key = %s LIMIT 1",
        (setting_key,),
    )
    if cursor.fetchone():
        cursor.execute(
            "UPDATE system_settings SET setting_value = %s WHERE setting_key = %s",
            (setting_value, setting_key),
        )
    else:
        cursor.execute(
            "INSERT INTO system_settings (setting_key, setting_value) VALUES (%s, %s)",
            (setting_key, setting_value),
        )


def _resolve_safe_id_file(db_id_path: str):
    """
    Validates and resolves a stored user ID image path strictly inside
    instance/uploads/ids to prevent directory traversal attacks.

    Returns:
        tuple[str | None, str | None]: (upload_dir, safe_filename) if valid and present.
    """
    if not db_id_path or not isinstance(db_id_path, str):
        return None, None

    filename = os.path.basename(db_id_path.strip())
    if not filename or filename in (".", ".."):
        return None, None

    upload_dir = os.path.realpath(
        os.path.join(current_app.root_path, "..", "instance", "uploads", "ids")
    )
    candidate_path = os.path.realpath(os.path.join(upload_dir, filename))

    try:
        if os.path.commonpath([upload_dir, candidate_path]) != upload_dir:
            return None, None
    except ValueError:
        return None, None

    if not os.path.isfile(candidate_path):
        return None, None

    return upload_dir, filename


def _build_notifications_for_user(user_id: int, role: str) -> list[dict]:
    """Builds a role-scoped live notification feed for the topbar dropdown."""
    notifications = []

    try:
        with get_db_cursor() as cursor:
            if role == "Owner":
                cursor.execute(
                    "SELECT COUNT(*) AS cnt FROM users WHERE is_active = FALSE"
                )
                pending_user_cnt = int(cursor.fetchone()["cnt"])
                if pending_user_cnt > 0:
                    notifications.append(
                        {
                            "title": (
                                "New Account Request"
                                if pending_user_cnt == 1
                                else f"{pending_user_cnt} Account Requests"
                            ),
                            "message": "A team member is waiting for your approval in Settings.",
                            "time": "Needs approval",
                            "tone": "amber",
                            "url": url_for("dashboard.settings"),
                        }
                    )

            # Ready orders (shop-wide for Owner, assigned for Staff)
            if role == "Owner":
                cursor.execute(
                    """
                    SELECT o.order_number, c.first_name, c.last_name, o.ready_at, o.created_at
                    FROM orders o
                    JOIN customers c ON o.customer_id = c.customer_id
                    WHERE o.status = 'ready'
                    ORDER BY COALESCE(o.ready_at, o.created_at) DESC
                    LIMIT 3
                    """
                )
            else:
                cursor.execute(
                    """
                    SELECT o.order_number, c.first_name, c.last_name, o.ready_at, o.created_at
                    FROM orders o
                    JOIN customers c ON o.customer_id = c.customer_id
                    WHERE o.status = 'ready' AND o.user_id = %s
                    ORDER BY COALESCE(o.ready_at, o.created_at) DESC
                    LIMIT 3
                    """,
                    (user_id,),
                )

            for row in cursor.fetchall():
                ts = row.get("ready_at") or row.get("created_at")
                notifications.append(
                    {
                        "title": f"Ready for Pickup: {row['order_number']}",
                        "message": f"{row['first_name']} {row['last_name']}'s laundry is ready.",
                        "time": ts.strftime("%b %d, %I:%M %p") if ts else "Today",
                        "tone": "teal",
                        "url": url_for("orders.orders", q=row["order_number"]),
                    }
                )

            # Pending orders (shop-wide for Owner, assigned for Staff)
            if role == "Owner":
                cursor.execute(
                    """
                    SELECT o.order_number, c.first_name, c.last_name, o.created_at
                    FROM orders o
                    JOIN customers c ON o.customer_id = c.customer_id
                    WHERE o.status = 'pending'
                    ORDER BY o.created_at DESC
                    LIMIT 3
                    """
                )
            else:
                cursor.execute(
                    """
                    SELECT o.order_number, c.first_name, c.last_name, o.created_at
                    FROM orders o
                    JOIN customers c ON o.customer_id = c.customer_id
                    WHERE o.status = 'pending' AND o.user_id = %s
                    ORDER BY o.created_at DESC
                    LIMIT 3
                    """,
                    (user_id,),
                )

            for row in cursor.fetchall():
                ts = row.get("created_at")
                notifications.append(
                    {
                        "title": f"Pending Order: {row['order_number']}",
                        "message": f"Order for {row['first_name']} {row['last_name']} is waiting.",
                        "time": ts.strftime("%b %d, %I:%M %p") if ts else "Today",
                        "tone": "blue",
                        "url": url_for("orders.orders", q=row["order_number"]),
                    }
                )
    except Exception as exc:
        logger.error("[NOTIFICATIONS] Failed to build notification feed: %s", exc)

    return notifications[:8]


def _resolve_sidebar_user_display(user_id: int) -> dict:
    """
    Fetches the signed-in user's full name, first name, username, email, and
    optional Google OAuth avatar URL for the minimalist sidebar profile popover.
    """
    fallback_first = (session.get("first_name") or "").strip()
    fallback_last = (session.get("last_name") or "").strip()
    fallback_name = " ".join(part for part in (fallback_first, fallback_last) if part)
    fallback_username = (session.get("username") or "").strip()
    fallback_email = (session.get("email") or "").strip()

    # Accept Google OAuth profile photo URL only when safely HTTPS-prefixed
    raw_avatar = (session.get("picture") or session.get("avatar_url") or "").strip()
    safe_avatar = raw_avatar if raw_avatar.startswith("https://") else ""

    display_name = fallback_name or fallback_username or "Staff"

    try:
        with get_db_cursor() as cursor:
            cursor.execute(
                """
                SELECT first_name, last_name, username, email
                FROM users
                WHERE user_id = %s
                LIMIT 1
                """,
                (user_id,),
            )
            row = cursor.fetchone()
            if row:
                first_name = (row.get("first_name") or "").strip()
                last_name = (row.get("last_name") or "").strip()
                full_name = " ".join(part for part in (first_name, last_name) if part)
                username = (row.get("username") or "").strip()
                email = (row.get("email") or "").strip()
                return {
                    "current_user_name": full_name or username or display_name,
                    "current_user_first_name": first_name or username or "Team",
                    "current_user_username": username or fallback_username,
                    "current_user_email": email or fallback_email,
                    "current_user_avatar": safe_avatar,
                }
    except Exception as exc:
        logger.error("[SIDEBAR] Failed to resolve profile display details: %s", exc)

    return {
        "current_user_name": display_name,
        "current_user_first_name": fallback_first or fallback_username or "Team",
        "current_user_username": fallback_username,
        "current_user_email": fallback_email,
        "current_user_avatar": safe_avatar,
    }


@bp.app_context_processor
def inject_global_notifications():
    """Injects notifications, badge count, and sidebar profile details into all templates."""
    user_id = session.get("user_id")
    if not user_id:
        return {
            "notifications": [],
            "notif_count": 0,
            "current_user_name": "",
            "current_user_first_name": "",
            "current_user_username": "",
            "current_user_email": "",
            "current_user_avatar": "",
        }

    role = session.get("role", "Staff")
    notif_items = _build_notifications_for_user(user_id, role)
    profile_ctx = _resolve_sidebar_user_display(user_id)
    return {
        "notifications": notif_items,
        "notif_count": len(notif_items),
        **profile_ctx,
    }


@bp.route("/dashboard")
@login_required
def index():
    """
    Renders the Daily Operations Dashboard:
    - Owner View: Today's paid sales, shop-wide order statuses, recent shop
                  orders, live Batangas weather advisory, and actionable
                  ready/unpaid priority queue.
    - Staff View: Personal assigned orders today, personal order statuses,
                  personal recent orders, live weather advisory, and personal
                  ready/unpaid priority queue.
    """
    user_id = session.get("user_id")
    role = session.get("role")

    today_sales = 0.0
    assigned_count = 0

    with get_db_cursor() as cursor:
        if role == "Owner":
            cursor.execute(
                """
                SELECT COALESCE(SUM(amount), 0) AS total
                FROM payments
                WHERE DATE(paid_at) = CURDATE() AND payment_status = 'paid'
                """
            )
            today_sales = float(cursor.fetchone()["total"])

            cursor.execute("SELECT COUNT(*) AS cnt FROM orders WHERE status = 'pending'")
            pending_count = int(cursor.fetchone()["cnt"])

            cursor.execute(
                "SELECT COUNT(*) AS cnt FROM orders WHERE status = 'in process'"
            )
            in_progress_count = int(cursor.fetchone()["cnt"])

            cursor.execute(
                """
                SELECT COUNT(*) AS cnt FROM orders
                WHERE status = 'completed'
                  AND DATE(COALESCE(claimed_at, updated_at, created_at)) = CURDATE()
                """
            )
            completed_count = int(cursor.fetchone()["cnt"])

            cursor.execute(
                """
                SELECT
                    o.order_id,
                    o.order_number,
                    c.customer_id,
                    c.first_name,
                    c.last_name,
                    c.address,
                    o.total_amount,
                    o.status,
                    o.created_at,
                    GROUP_CONCAT(DISTINCT oi.service_name SEPARATOR ', ') AS service_name
                FROM orders o
                JOIN customers c ON o.customer_id = c.customer_id
                LEFT JOIN order_items oi ON o.order_id = oi.order_id
                GROUP BY
                    o.order_id, o.order_number, c.customer_id, c.first_name,
                    c.last_name, c.address, o.total_amount, o.status, o.created_at
                ORDER BY o.created_at DESC
                LIMIT 8
                """
            )
            recent_orders = cursor.fetchall()

            # Actionable priority queue: orders ready for pickup or still awaiting payment
            cursor.execute(
                """
                SELECT
                    o.order_id,
                    o.order_number,
                    o.status,
                    o.total_amount,
                    o.created_at,
                    c.first_name,
                    c.last_name,
                    EXISTS(
                        SELECT 1 FROM payments p
                        WHERE p.order_id = o.order_id AND p.payment_status = 'paid'
                    ) AS is_paid
                FROM orders o
                JOIN customers c ON o.customer_id = c.customer_id
                WHERE o.status IN ('pending', 'in process', 'ready')
                  AND (
                      o.status = 'ready'
                      OR NOT EXISTS (
                          SELECT 1 FROM payments p
                          WHERE p.order_id = o.order_id AND p.payment_status = 'paid'
                      )
                  )
                ORDER BY
                    CASE WHEN o.status = 'ready' THEN 0 ELSE 1 END,
                    o.created_at ASC
                LIMIT 6
                """
            )
            priority_orders = cursor.fetchall()
        else:
            cursor.execute(
                """
                SELECT COUNT(*) AS cnt FROM orders
                WHERE user_id = %s AND DATE(created_at) = CURDATE()
                """,
                (user_id,),
            )
            assigned_count = int(cursor.fetchone()["cnt"])

            cursor.execute(
                "SELECT COUNT(*) AS cnt FROM orders WHERE user_id = %s AND status = 'pending'",
                (user_id,),
            )
            pending_count = int(cursor.fetchone()["cnt"])

            cursor.execute(
                "SELECT COUNT(*) AS cnt FROM orders WHERE user_id = %s AND status = 'in process'",
                (user_id,),
            )
            in_progress_count = int(cursor.fetchone()["cnt"])

            cursor.execute(
                """
                SELECT COUNT(*) AS cnt FROM orders
                WHERE user_id = %s AND status = 'completed'
                  AND DATE(COALESCE(claimed_at, updated_at, created_at)) = CURDATE()
                """,
                (user_id,),
            )
            completed_count = int(cursor.fetchone()["cnt"])

            cursor.execute(
                """
                SELECT
                    o.order_id,
                    o.order_number,
                    c.customer_id,
                    c.first_name,
                    c.last_name,
                    c.address,
                    o.total_amount,
                    o.status,
                    o.created_at,
                    GROUP_CONCAT(DISTINCT oi.service_name SEPARATOR ', ') AS service_name
                FROM orders o
                JOIN customers c ON o.customer_id = c.customer_id
                LEFT JOIN order_items oi ON o.order_id = oi.order_id
                WHERE o.user_id = %s
                GROUP BY
                    o.order_id, o.order_number, c.customer_id, c.first_name,
                    c.last_name, c.address, o.total_amount, o.status, o.created_at
                ORDER BY o.created_at DESC
                LIMIT 8
                """,
                (user_id,),
            )
            recent_orders = cursor.fetchall()

            cursor.execute(
                """
                SELECT
                    o.order_id,
                    o.order_number,
                    o.status,
                    o.total_amount,
                    o.created_at,
                    c.first_name,
                    c.last_name,
                    EXISTS(
                        SELECT 1 FROM payments p
                        WHERE p.order_id = o.order_id AND p.payment_status = 'paid'
                    ) AS is_paid
                FROM orders o
                JOIN customers c ON o.customer_id = c.customer_id
                WHERE o.user_id = %s
                  AND o.status IN ('pending', 'in process', 'ready')
                  AND (
                      o.status = 'ready'
                      OR NOT EXISTS (
                          SELECT 1 FROM payments p
                          WHERE p.order_id = o.order_id AND p.payment_status = 'paid'
                      )
                  )
                ORDER BY
                    CASE WHEN o.status = 'ready' THEN 0 ELSE 1 END,
                    o.created_at ASC
                LIMIT 6
                """,
                (user_id,),
            )
            priority_orders = cursor.fetchall()

    weather = _get_batangas_weather()

    return render_template(
        "dashboard/index.html",
        greeting=_get_time_greeting(),
        today_sales=today_sales,
        assigned_count=assigned_count,
        pending_count=pending_count,
        in_progress_count=in_progress_count,
        completed_count=completed_count,
        recent_orders=recent_orders,
        priority_orders=priority_orders,
        weather=weather,
    )


# ==============================================================================
# GLOBAL SEARCH API (OWNER & STAFF)
# ==============================================================================

@bp.route("/api/global-search")
@login_required
def global_search():
    """
    Searches active customers, orders, and payment records for the topbar
    Global Search popover. Accessible to authenticated Owner and Staff users.
    """
    query = (request.args.get("q") or "").strip()[:MAX_GLOBAL_SEARCH_LEN]
    if len(query) < 2:
        return jsonify(
            {
                "query": query,
                "customers": [],
                "orders": [],
                "payments": [],
            }
        )

    like_term = _escape_like_pattern(query)

    try:
        with get_db_cursor() as cursor:
            # 1. Active customers match (name, phone, address, or CUST-ID)
            cursor.execute(
                """
                SELECT customer_id, first_name, last_name, contact_number, address
                FROM customers
                WHERE is_active = TRUE
                  AND (
                      CONCAT(first_name, ' ', last_name) LIKE %s ESCAPE '\\\\'
                      OR contact_number LIKE %s ESCAPE '\\\\'
                      OR address LIKE %s ESCAPE '\\\\'
                      OR CONCAT('CUST-', customer_id) LIKE %s ESCAPE '\\\\'
                  )
                ORDER BY created_at DESC
                LIMIT %s
                """,
                (like_term, like_term, like_term, like_term, GLOBAL_SEARCH_LIMIT),
            )
            customer_rows = cursor.fetchall()

            # 2. Orders match (tracking number, customer name, phone, or status)
            cursor.execute(
                """
                SELECT
                    o.order_id,
                    o.order_number,
                    o.total_amount,
                    o.status,
                    c.first_name,
                    c.last_name
                FROM orders o
                JOIN customers c ON o.customer_id = c.customer_id
                WHERE o.order_number LIKE %s ESCAPE '\\\\'
                   OR CONCAT(c.first_name, ' ', c.last_name) LIKE %s ESCAPE '\\\\'
                   OR c.contact_number LIKE %s ESCAPE '\\\\'
                   OR o.status LIKE %s ESCAPE '\\\\'
                ORDER BY o.created_at DESC
                LIMIT %s
                """,
                (like_term, like_term, like_term, like_term, GLOBAL_SEARCH_LIMIT),
            )
            order_rows = cursor.fetchall()

            # 3. Payments match (order number, customer name, method, or receipt code)
            cursor.execute(
                """
                SELECT
                    p.payment_id,
                    p.amount,
                    p.payment_method,
                    p.payment_status,
                    p.paid_at,
                    o.order_number,
                    c.first_name,
                    c.last_name
                FROM payments p
                JOIN orders o    ON p.order_id    = o.order_id
                JOIN customers c ON o.customer_id = c.customer_id
                WHERE o.order_number LIKE %s ESCAPE '\\\\'
                   OR CONCAT(c.first_name, ' ', c.last_name) LIKE %s ESCAPE '\\\\'
                   OR p.payment_method LIKE %s ESCAPE '\\\\'
                   OR CONCAT('RCPT-', p.payment_id) LIKE %s ESCAPE '\\\\'
                ORDER BY COALESCE(p.paid_at, o.created_at) DESC
                LIMIT %s
                """,
                (like_term, like_term, like_term, like_term, GLOBAL_SEARCH_LIMIT),
            )
            payment_rows = cursor.fetchall()

        customers_payload = [
            {
                "id": row["customer_id"],
                "title": f"{row['first_name']} {row['last_name']}".strip(),
                "subtitle": f"CUST-{row['customer_id']} • {row['contact_number']}",
                "badge": "Customer",
                "url": url_for("customers.customer", q=f"CUST-{row['customer_id']}"),
            }
            for row in customer_rows
        ]

        orders_payload = [
            {
                "id": row["order_id"],
                "title": row["order_number"],
                "subtitle": (
                    f"{row['first_name']} {row['last_name']} • "
                    f"₱{float(row['total_amount'] or 0):,.2f}"
                ),
                "badge": (row["status"] or "").upper(),
                "url": url_for("orders.orders", q=row["order_number"]),
            }
            for row in order_rows
        ]

        payments_payload = [
            {
                "id": row["payment_id"],
                "title": f"{row['order_number']} ({(row['payment_method'] or '').upper()})",
                "subtitle": (
                    f"{row['first_name']} {row['last_name']} • "
                    f"₱{float(row['amount'] or 0):,.2f}"
                ),
                "badge": (row["payment_status"] or "").upper(),
                "url": url_for("payments.payments", q=row["order_number"]),
            }
            for row in payment_rows
        ]

        return jsonify(
            {
                "query": query,
                "customers": customers_payload,
                "orders": orders_payload,
                "payments": payments_payload,
            }
        )
    except Exception as exc:
        logger.error("[GLOBAL SEARCH] Query failed for '%s': %s", query, exc)
        return jsonify({"error": "Unable to complete search right now."}), 500


# ==============================================================================
# OWNER SETTINGS & KYC ACCOUNT APPROVALS (/settings)
# ==============================================================================

@bp.route("/settings")
@login_required
@role_required("Owner")
def settings():
    """Renders the Owner Settings page for Sign-Up access, ID review, approvals, and SMS."""
    with get_db_cursor() as cursor:
        cursor.execute(
            """
            SELECT
                user_id, first_name, last_name, username, email, role, created_at,
                CASE WHEN id_image_path IS NOT NULL AND id_image_path != '' THEN 1 ELSE 0 END AS has_id_image
            FROM users
            WHERE is_active = FALSE
            ORDER BY created_at DESC
            """
        )
        pending_users = cursor.fetchall()

        cursor.execute(
            """
            SELECT
                user_id, first_name, last_name, username, email, role, last_login_at,
                CASE WHEN id_image_path IS NOT NULL AND id_image_path != '' THEN 1 ELSE 0 END AS has_id_image
            FROM users
            WHERE is_active = TRUE
            ORDER BY role ASC, first_name ASC
            """
        )
        active_users = cursor.fetchall()

        cursor.execute(
            "SELECT setting_value FROM system_settings WHERE setting_key = 'registration_open'"
        )
        reg_setting = cursor.fetchone()
        registration_open = (
            reg_setting["setting_value"] == "true" if reg_setting else False
        )

        cursor.execute(
            "SELECT setting_value FROM system_settings WHERE setting_key = 'sms_template'"
        )
        sms_row = cursor.fetchone()
        raw_sms = (
            sms_row["setting_value"]
            if sms_row and sms_row.get("setting_value")
            else DEFAULT_SMS_TEMPLATE
        )
        sms_template = raw_sms.replace("{name}", "").replace("{order_num}", "").strip()

    return render_template(
        "dashboard/settings.html",
        pending_users=pending_users,
        active_users=active_users,
        registration_open=registration_open,
        sms_template=sms_template,
        max_sms_length=MAX_SMS_TEMPLATE_LENGTH,
    )


@bp.route("/settings/user-id/<int:user_id>")
@login_required
@role_required("Owner")
def view_user_id(user_id):
    """
    Serves a user's sanitized Valid ID image strictly to authenticated Owners
    with path-traversal protection and no-store cache headers.
    """
    with get_db_cursor() as cursor:
        cursor.execute(
            "SELECT user_id, username, id_image_path FROM users WHERE user_id = %s LIMIT 1",
            (user_id,),
        )
        target_user = cursor.fetchone()

    if not target_user:
        abort(404)

    upload_dir, safe_filename = _resolve_safe_id_file(target_user.get("id_image_path"))
    if not upload_dir or not safe_filename:
        abort(404)

    _log_audit(
        action="Viewed User ID",
        entity_type="biometrics",
        status="success",
        details=f"Owner inspected Valid ID image for user '{target_user['username']}'.",
        entity_id=user_id,
    )

    response = make_response(send_from_directory(upload_dir, safe_filename, max_age=0))
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, private"
    response.headers["Pragma"] = "no-cache"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@bp.route("/update_sms_template", methods=["POST"])
@login_required
@role_required("Owner")
def update_sms_template():
    """Validates and saves the shop's custom SMS pickup greeting."""
    new_template = request.form.get("sms_template", "").strip()
    if not new_template:
        flash("Please enter a text message before saving.", "error")
        return redirect(url_for("dashboard.settings"))

    if len(new_template) > MAX_SMS_TEMPLATE_LENGTH:
        flash(
            f"SMS greeting must not exceed {MAX_SMS_TEMPLATE_LENGTH} characters.",
            "error",
        )
        return redirect(url_for("dashboard.settings"))

    with get_db_cursor(commit=True) as cursor:
        _upsert_setting(cursor, "sms_template", new_template)

    _log_audit(
        action="SMS Template Updated",
        entity_type="settings",
        status="success",
        details=f"Updated pickup SMS greeting ({len(new_template)} chars).",
    )
    flash("Text message notification saved.", "success")
    return redirect(url_for("dashboard.settings"))


@bp.route("/approve_user/<int:user_id>", methods=["POST"])
@login_required
@role_required("Owner")
def approve_user(user_id):
    """Approves a pending team member account so they can sign in."""
    with get_db_cursor(commit=True) as cursor:
        cursor.execute(
            "SELECT user_id, username, role FROM users WHERE user_id = %s AND is_active = FALSE LIMIT 1",
            (user_id,),
        )
        pending_user = cursor.fetchone()
        if not pending_user:
            flash("Account request not found or already processed.", "error")
            return redirect(url_for("dashboard.settings"))

        cursor.execute(
            "UPDATE users SET is_active = TRUE WHERE user_id = %s AND is_active = FALSE",
            (user_id,),
        )

    _log_audit(
        action="User Approved",
        entity_type="users",
        status="success",
        details=f"Approved pending {pending_user['role']} account '{pending_user['username']}'.",
        entity_id=user_id,
    )
    flash("Team member approved! They can now sign in.", "success")
    return redirect(url_for("dashboard.settings"))


@bp.route("/reject_user/<int:user_id>", methods=["POST"])
@login_required
@role_required("Owner")
def reject_user(user_id):
    """Declines a pending account request and deletes its stored Valid ID image from disk."""
    with get_db_cursor(commit=True) as cursor:
        cursor.execute(
            """
            SELECT user_id, username, role, id_image_path
            FROM users
            WHERE user_id = %s AND is_active = FALSE
            LIMIT 1
            """,
            (user_id,),
        )
        pending_user = cursor.fetchone()
        if not pending_user:
            flash("Account request not found or already processed.", "error")
            return redirect(url_for("dashboard.settings"))

        cursor.execute(
            "DELETE FROM users WHERE user_id = %s AND is_active = FALSE",
            (user_id,),
        )
        deleted_rows = cursor.rowcount

    # Clean up the rejected applicant's Valid ID image so no orphaned personal data remains on disk
    if deleted_rows > 0 and pending_user.get("id_image_path"):
        upload_dir, safe_filename = _resolve_safe_id_file(pending_user["id_image_path"])
        if upload_dir and safe_filename:
            try:
                os.remove(os.path.join(upload_dir, safe_filename))
            except OSError as exc:
                logger.warning(
                    "[SETTINGS] Could not remove rejected ID file for user_id=%s: %s",
                    user_id,
                    exc,
                )

    _log_audit(
        action="User Rejected",
        entity_type="users",
        status="success",
        details=f"Declined and removed pending {pending_user['role']} request '{pending_user['username']}'.",
        entity_id=user_id,
    )
    flash("Account request declined and associated ID photo removed.", "success")
    return redirect(url_for("dashboard.settings"))


@bp.route("/toggle_registration", methods=["POST"])
@login_required
@role_required("Owner")
def toggle_registration():
    """Toggles the global user registration gate between open and closed."""
    with get_db_cursor(commit=True) as cursor:
        cursor.execute(
            "SELECT setting_value FROM system_settings WHERE setting_key = 'registration_open'"
        )
        row = cursor.fetchone()
        current_val = row["setting_value"] if row else "false"
        new_status = "false" if current_val == "true" else "true"
        _upsert_setting(cursor, "registration_open", new_status)

    _log_audit(
        action="Registration Toggled",
        entity_type="settings",
        status="success",
        details=f"User Sign-Up access set to {'OPEN' if new_status == 'true' else 'CLOSED'}.",
    )
    flash(
        f"Staff Sign Up is now {'OPEN' if new_status == 'true' else 'CLOSED'}.",
        "success",
    )
    return redirect(url_for("dashboard.settings"))