"""
MODULE: app/routes/dashboard.py
DESCRIPTION: Render the owner and staff dashboard summary, dynamic shop weather,
             live auto-refresh API, notifications, and global search.
"""

import json
import logging
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

from flask import (
    Blueprint,
    jsonify,
    render_template,
    request,
    session,
    url_for,
)

from app.db import get_db_cursor
from app.utils import login_required

logger = logging.getLogger(__name__)

bp = Blueprint("dashboard", __name__)

# Philippine Standard Time (UTC+8) for accurate greetings and daily SQL cutoffs on UTC servers
PHT = timezone(timedelta(hours=8))

MAX_GLOBAL_SEARCH_LEN = 80
GLOBAL_SEARCH_LIMIT = 5
RECENT_ORDERS_LIMIT = 10
PRIORITY_QUEUE_LIMIT = 10

# Dynamic shop location & Open-Meteo weather cache settings (defaults to San Jose, Batangas)
SHOP_LOCATION_SETTING_KEY = "shop_location"
DEFAULT_SHOP_LOCATION = {
    "name": "San Jose, Batangas",
    "latitude": 13.8778,
    "longitude": 121.1047,
}
WEATHER_CACHE_KEY = "cached_weather_batangas"
WEATHER_CACHE_TTL_SECONDS = 900  # 15 minutes
_WEATHER_MEM_CACHE = {"fetched_at": 0.0, "location_key": "", "data": None}


def _escape_like_pattern(raw_term: str) -> str:
    """Escapes SQL LIKE wildcards so literal %, _, and \\ characters are searched safely."""
    escaped = raw_term.replace("\\", "\\\\")
    escaped = escaped.replace("%", "\\%")
    escaped = escaped.replace("_", "\\_")
    return f"%{escaped}%"


def _get_time_greeting() -> str:
    """Returns a PHT time-of-day greeting for the Dashboard welcome capsule."""
    hour = datetime.now(PHT).hour
    if hour < 12:
        return "Good morning"
    if hour < 18:
        return "Good afternoon"
    return "Good evening"

def _get_pht_today_bounds() -> tuple[str, str]:
    """
    Returns today's inclusive-start and exclusive-end PHT (+08:00) midnight
    boundaries matching app/db.py's session timezone lock so index-friendly
    SQL range queries align 100% across Local MySQL, TiDB Cloud, and Reports.
    """
    today_pht = datetime.now(PHT).date()
    tomorrow_pht = today_pht + timedelta(days=1)
    return (
        today_pht.strftime("%Y-%m-%d 00:00:00"),
        tomorrow_pht.strftime("%Y-%m-%d 00:00:00"),
    )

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


def get_shop_location() -> dict:
    """
    Loads the Owner-configured shop location (name, latitude, longitude) from
    system_settings, falling back cleanly to San Jose, Batangas when unset.
    """
    try:
        with get_db_cursor() as cursor:
            cursor.execute(
                "SELECT setting_value FROM system_settings WHERE setting_key = %s LIMIT 1",
                (SHOP_LOCATION_SETTING_KEY,),
            )
            row = cursor.fetchone()
            if row and row.get("setting_value"):
                parsed = json.loads(row["setting_value"])
                name = str(parsed.get("name") or "").strip()
                lat = float(parsed["latitude"])
                lon = float(parsed["longitude"])
                if name and -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0:
                    return {
                        "name": name[:120],
                        "latitude": round(lat, 4),
                        "longitude": round(lon, 4),
                    }
    except Exception as exc:
        logger.debug("[WEATHER] Using default shop location due to read issue: %s", exc)

    return dict(DEFAULT_SHOP_LOCATION)


def invalidate_weather_cache() -> None:
    """Clears the in-memory weather cache immediately when the Owner changes shop location."""
    _WEATHER_MEM_CACHE["fetched_at"] = 0.0
    _WEATHER_MEM_CACHE["location_key"] = ""
    _WEATHER_MEM_CACHE["data"] = None


def _build_open_meteo_url(latitude: float, longitude: float) -> str:
    """Constructs the Open-Meteo current + daily rain probability URL for any coordinate pair."""
    return (
        "https://api.open-meteo.com/v1/forecast"
        f"?latitude={latitude:.4f}&longitude={longitude:.4f}"
        "&current=temperature_2m,relative_humidity_2m,precipitation,weather_code"
        "&daily=precipitation_probability_max"
        "&timezone=Asia%2FManila&forecast_days=1"
    )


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


def _build_drying_advisory(
    rain_prob: int, humidity: int, weather_code: int
) -> tuple[str, str]:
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


def _get_shop_weather() -> dict:
    """
    Fetches live weather and daily rain probability for the configured shop location
    from Open-Meteo with a 15-minute memory cache and database offline fallback.
    """
    loc = get_shop_location()
    location_name = loc["name"]
    latitude = loc["latitude"]
    longitude = loc["longitude"]
    location_key = f"{location_name}|{latitude:.4f}|{longitude:.4f}"

    now_ts = time.time()
    if (
        _WEATHER_MEM_CACHE["data"] is not None
        and _WEATHER_MEM_CACHE["location_key"] == location_key
        and (now_ts - _WEATHER_MEM_CACHE["fetched_at"]) < WEATHER_CACHE_TTL_SECONDS
    ):
        return _WEATHER_MEM_CACHE["data"]

    try:
        req = urllib.request.Request(
            _build_open_meteo_url(latitude, longitude),
            headers={"User-Agent": "WashWise-POS/2.0"},
        )
        with urllib.request.urlopen(req, timeout=2.5) as resp:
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
            "location": location_name,
            "latitude": latitude,
            "longitude": longitude,
            "temp_c": temp_c,
            "humidity": humidity,
            "rain_prob": rain_prob,
            "condition": condition,
            "advisory_tone": advisory_tone,
            "advisory": advisory_text,
            "updated_at": datetime.now(PHT).strftime("%I:%M %p").lstrip("0"),
        }

        _WEATHER_MEM_CACHE["fetched_at"] = now_ts
        _WEATHER_MEM_CACHE["location_key"] = location_key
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

    # Offline fallback: load last persisted reading only if it matches the active shop location
    try:
        with get_db_cursor() as cursor:
            cursor.execute(
                "SELECT setting_value FROM system_settings WHERE setting_key = %s LIMIT 1",
                (WEATHER_CACHE_KEY,),
            )
            row = cursor.fetchone()
            if row and row.get("setting_value"):
                cached = json.loads(row["setting_value"])
                if (cached.get("location") or "").strip().lower() == location_name.lower():
                    cached["is_cached"] = True
                    cached["available"] = True
                    return cached
    except Exception as cache_exc:
        logger.debug("[WEATHER] Failed reading persisted weather cache: %s", cache_exc)

    return {
        "available": False,
        "is_cached": True,
        "location": location_name,
        "latitude": latitude,
        "longitude": longitude,
        "temp_c": None,
        "humidity": None,
        "rain_prob": None,
        "condition": "Offline Mode",
        "advisory_tone": "neutral",
        "advisory": "Live weather forecast will sync automatically once internet is available.",
        "updated_at": "",
    }


# Backward-compatible alias in case external helpers reference the previous name
_get_batangas_weather = _get_shop_weather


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
                            "url": url_for("settings.settings"),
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
    Fetches the signed-in user's full name, first name, username, email,
    Google link status, and verified Google OAuth avatar URL for the sidebar.
    """
    fallback_first = (session.get("first_name") or "").strip()
    fallback_last = (session.get("last_name") or "").strip()
    fallback_name = " ".join(part for part in (fallback_first, fallback_last) if part)
    fallback_username = (session.get("username") or "").strip()
    fallback_email = (session.get("email") or "").strip()
    fallback_google_linked = bool(session.get("google_linked"))

    # Accept Google OAuth profile photo URL only when safely HTTPS-prefixed
    raw_avatar = (session.get("picture") or session.get("avatar_url") or "").strip()
    safe_avatar = raw_avatar if raw_avatar.startswith("https://") else ""

    display_name = fallback_name or fallback_username or "Staff"

    try:
        with get_db_cursor() as cursor:
            cursor.execute(
                """
                SELECT first_name, last_name, username, email, auth_provider, google_id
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
                google_linked = bool(
                    row.get("google_id")
                    or (row.get("auth_provider") or "").strip().lower() == "google"
                )
                session["google_linked"] = google_linked

                # Hydrate persisted Google avatar once if session does not carry it yet
                if not safe_avatar and google_linked:
                    from app.routes.auth import get_user_google_avatar

                    persisted_avatar = get_user_google_avatar(user_id)
                    if persisted_avatar:
                        safe_avatar = persisted_avatar
                        session["avatar_url"] = persisted_avatar

                return {
                    "current_user_name": full_name or username or display_name,
                    "current_user_first_name": first_name or username or "Team",
                    "current_user_username": username or fallback_username,
                    "current_user_email": email or fallback_email,
                    "current_user_avatar": safe_avatar,
                    "current_user_google_linked": google_linked,
                }
    except Exception as exc:
        logger.error("[SIDEBAR] Failed to resolve profile display details: %s", exc)

    return {
        "current_user_name": display_name,
        "current_user_first_name": fallback_first or fallback_username or "Team",
        "current_user_username": fallback_username,
        "current_user_email": fallback_email,
        "current_user_avatar": safe_avatar,
        "current_user_google_linked": fallback_google_linked,
    }


def _fetch_dashboard_snapshot(user_id: int, role: str) -> dict:
    """
    Single source of truth for both the initial /dashboard render and the
    live /api/dashboard/live polling endpoint. Uses PHT daily bounds and
    excludes cancelled/voided orders from KPI totals.
    """
    today_start_pht, tomorrow_start_pht = _get_pht_today_bounds()

    # Initialize all local variables upfront to prevent UnboundLocalError
    today_sales = 0.0
    assigned_count = 0
    pending_count = 0
    in_progress_count = 0
    completed_count = 0
    recent_orders = []
    priority_orders = []

    with get_db_cursor() as cursor:
        if role == "Owner":
            cursor.execute(
                """
                SELECT COALESCE(SUM(p.amount), 0) AS total
                FROM payments p
                JOIN orders o ON p.order_id = o.order_id
                WHERE p.paid_at >= %s
                  AND p.paid_at < %s
                  AND p.payment_status = 'paid'
                  AND o.status NOT IN ('cancelled', 'voided')
                """,
                (today_start_pht, tomorrow_start_pht),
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
                  AND COALESCE(claimed_at, updated_at, created_at) >= %s
                  AND COALESCE(claimed_at, updated_at, created_at) < %s
                """,
                (today_start_pht, tomorrow_start_pht),
            )
            completed_count = int(cursor.fetchone()["cnt"])

            # Top 10 recent shop-wide orders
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
                LIMIT %s
                """,
                (RECENT_ORDERS_LIMIT,),
            )
            recent_orders = cursor.fetchall()

            # Actionable priority queue (up to 10 ready or unpaid orders)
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
                LIMIT %s
                """,
                (PRIORITY_QUEUE_LIMIT,),
            )
            priority_orders = cursor.fetchall()
        else:
            cursor.execute(
                """
                SELECT COUNT(*) AS cnt FROM orders
                WHERE user_id = %s
                  AND created_at >= %s
                  AND created_at < %s
                  AND status NOT IN ('cancelled', 'voided')
                """,
                (user_id, today_start_pht, tomorrow_start_pht),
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
                WHERE user_id = %s
                  AND status = 'completed'
                  AND COALESCE(claimed_at, updated_at, created_at) >= %s
                  AND COALESCE(claimed_at, updated_at, created_at) < %s
                """,
                (user_id, today_start_pht, tomorrow_start_pht),
            )
            completed_count = int(cursor.fetchone()["cnt"])

            # Top 10 recent orders assigned to this staff member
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
                LIMIT %s
                """,
                (user_id, RECENT_ORDERS_LIMIT),
            )
            recent_orders = cursor.fetchall()

            # Personal priority queue (up to 10 ready or unpaid orders)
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
                LIMIT %s
                """,
                (user_id, PRIORITY_QUEUE_LIMIT),
            )
            priority_orders = cursor.fetchall()

    weather = _get_shop_weather()

    return {
        "greeting": _get_time_greeting(),
        "today_sales": today_sales,
        "assigned_count": assigned_count,
        "pending_count": pending_count,
        "in_progress_count": in_progress_count,
        "completed_count": completed_count,
        "recent_orders": recent_orders,
        "priority_orders": priority_orders,
        "weather": weather,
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
            "current_user_google_linked": False,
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
    - Owner View: Today's paid sales, shop-wide order statuses, top 10 recent
                  shop orders, live shop weather advisory, and actionable
                  ready/unpaid priority queue.
    - Staff View: Personal assigned orders today, personal order statuses,
                  top 10 personal recent orders, live weather advisory, and
                  personal ready/unpaid priority queue.
    """
    user_id = session.get("user_id")
    role = session.get("role", "Staff")
    snapshot = _fetch_dashboard_snapshot(user_id, role)

    return render_template("dashboard/index.html", **snapshot)


@bp.route("/api/dashboard/live")
@login_required
def live_snapshot():
    """
    Lightweight JSON polling endpoint that keeps Dashboard KPIs, Top 10 Recent
    Orders, Counter Focus Priority Queue, and Shop Weather automatically synced
    without full page reloads.
    """
    user_id = session.get("user_id")
    role = session.get("role", "Staff")

    try:
        snapshot = _fetch_dashboard_snapshot(user_id, role)

        recent_payload = [
            {
                "order_id": int(row["order_id"]),
                "order_number": row["order_number"],
                "customer_name": f"{row['first_name']} {row['last_name']}".strip(),
                "service_name": row.get("service_name") or "—",
                "total_amount": round(float(row.get("total_amount") or 0.0), 2),
                "status": (row.get("status") or "").lower(),
                "url": url_for("orders.orders", q=row["order_number"]),
            }
            for row in snapshot["recent_orders"]
        ]

        priority_payload = []
        ready_cnt = 0
        unpaid_cnt = 0
        for row in snapshot["priority_orders"]:
            status_val = (row.get("status") or "").lower()
            is_paid = bool(int(row.get("is_paid") or 0))
            if status_val == "ready":
                ready_cnt += 1
            if not is_paid:
                unpaid_cnt += 1

            priority_payload.append(
                {
                    "order_id": int(row["order_id"]),
                    "order_number": row["order_number"],
                    "customer_name": f"{row['first_name']} {row['last_name']}".strip(),
                    "total_amount": round(float(row.get("total_amount") or 0.0), 2),
                    "status": status_val,
                    "is_paid": is_paid,
                    "url": (
                        url_for("payments.payments", q=row["order_number"])
                        if not is_paid
                        else url_for("orders.orders", q=row["order_number"])
                    ),
                }
            )

        response = jsonify(
            {
                "ok": True,
                "role": role,
                "greeting": snapshot["greeting"],
                "kpis": {
                    "today_sales": round(float(snapshot["today_sales"]), 2),
                    "assigned_count": int(snapshot["assigned_count"]),
                    "pending_count": int(snapshot["pending_count"]),
                    "in_progress_count": int(snapshot["in_progress_count"]),
                    "completed_count": int(snapshot["completed_count"]),
                },
                "recent_orders": recent_payload,
                "priority_orders": priority_payload,
                "queue_counts": {
                    "active": len(priority_payload),
                    "ready": ready_cnt,
                    "unpaid": unpaid_cnt,
                },
                "weather": snapshot["weather"],
                "synced_at": datetime.now(PHT).strftime("%I:%M:%S %p").lstrip("0"),
            }
        )
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, private"
        return response

    except Exception as exc:
        logger.error("[DASHBOARD LIVE] Failed to build live snapshot: %s", exc)
        return jsonify({"ok": False, "error": "Unable to refresh dashboard right now."}), 500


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