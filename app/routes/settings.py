"""
MODULE: app/routes/settings.py
DESCRIPTION: Manage account approvals, SMS templates, dynamic pricing rules,
             Shop GCash QR, and dynamic shop location settings for live
             weather & forecasting.
"""

import json
import logging
import math
import os
import secrets
import urllib.error
import urllib.parse
import urllib.request

import cv2
import numpy as np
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
from app.pricing import (
    MAX_ALLOWED_CHARGE,
    MIN_ALLOWED_CHARGE,
    PRICING_SETTING_KEY,
    SERVICE_TYPE_LABELS,
    SERVICE_TYPE_ORDER,
    get_default_pricing_settings,
    get_pricing_settings,
    serialize_pricing_rules,
    validate_pricing_rules,
)
from app.routes.dashboard import (
    DEFAULT_SHOP_LOCATION,
    SHOP_LOCATION_SETTING_KEY,
    WEATHER_CACHE_KEY,
    get_shop_location,
    invalidate_weather_cache,
)
from app.services.ml_forecast import invalidate_forecast_weather_cache
from app.utils import login_required, role_required

logger = logging.getLogger(__name__)

bp = Blueprint("settings", __name__)

MAX_SMS_TEMPLATE_LENGTH = 300
DEFAULT_SMS_TEMPLATE = (
    "Your laundry order at BM's Laundry Shop is now ready for pickup. Thank you!"
)

GCASH_QR_SETTING_KEY = "gcash_qr_path"
ALLOWED_QR_EXTENSIONS = frozenset({".png", ".jpg", ".jpeg", ".webp"})
MAX_QR_FILE_MB = 5
MAX_QR_FILE_BYTES = MAX_QR_FILE_MB * 1024 * 1024
MIN_QR_DIMENSION = 100
MAX_QR_DIMENSION = 1200

GEOCODE_API_BASE = "https://geocoding-api.open-meteo.com/v1/search"
MAX_LOCATION_QUERY_LEN = 80
MAX_LOCATION_NAME_LEN = 120


def _get_client_ip() -> str:
    """Returns the client IP address for security audit logging."""
    return (request.remote_addr or "127.0.0.1").strip()[:45]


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


def _format_eligible_types_summary(type_list: list[str]) -> str:
    """Formats a list of service type keys into a readable label for logs and flash notes."""
    if not type_list:
        return "None (disabled)"
    short_names = {
        "per_kg": "Per Kilogram",
        "per_piece": "Per Piece",
        "fixed": "Fixed Rate",
    }
    return ", ".join(short_names.get(t, t) for t in type_list)


def _clean_admin_label(raw_label: str) -> str:
    """Normalizes verbose geocoder labels like 'Province of Batangas' to 'Batangas'."""
    cleaned = (raw_label or "").strip()
    if cleaned.lower().startswith("province of "):
        return cleaned[12:].strip()
    return cleaned


def _query_open_meteo_geocode(
    query: str, country_code: str | None = None, count: int = 6
) -> list[dict]:
    """Queries Open-Meteo's free Geocoding API with a strict timeout."""
    params = {
        "name": query,
        "count": count,
        "language": "en",
        "format": "json",
    }
    if country_code:
        params["countryCode"] = country_code

    url = f"{GEOCODE_API_BASE}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "WashWise-POS/2.0"},
    )
    with urllib.request.urlopen(req, timeout=3.0) as resp:
        payload = json.loads(resp.read().decode("utf-8"))

    raw_results = payload.get("results") or []
    return raw_results if isinstance(raw_results, list) else []


def _format_geocode_item(item: dict) -> dict | None:
    """Converts a raw Open-Meteo geocoding record into a clean UI dropdown item."""
    name = str(item.get("name") or "").strip()
    if not name:
        return None

    try:
        lat = round(float(item["latitude"]), 4)
        lon = round(float(item["longitude"]), 4)
    except (KeyError, TypeError, ValueError):
        return None

    if not (math.isfinite(lat) and math.isfinite(lon)):
        return None
    if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
        return None

    admin2 = _clean_admin_label(item.get("admin2") or "")
    admin1 = _clean_admin_label(item.get("admin1") or "")
    country = str(item.get("country") or "").strip()
    country_code = str(item.get("country_code") or "").strip().upper()

    # Build a crisp display label (e.g., "San Jose, Batangas" or "Lipa City, Batangas")
    secondary = ""
    if admin2 and admin2.lower() != name.lower():
        secondary = admin2
    elif admin1 and admin1.lower() != name.lower():
        secondary = admin1
    elif country and country.lower() != name.lower():
        secondary = country

    if (
        country_code
        and country_code != "PH"
        and country
        and secondary.lower() != country.lower()
    ):
        display_name = f"{name}, {country}"
    elif secondary:
        display_name = f"{name}, {secondary}"
    else:
        display_name = name

    # Full regional context shown in the search dropdown subtitle
    subtitle_parts = []
    for part in (admin2, admin1, country):
        if part and part.lower() != name.lower() and part not in subtitle_parts:
            subtitle_parts.append(part)

    return {
        "name": display_name[:MAX_LOCATION_NAME_LEN],
        "subtitle": ", ".join(subtitle_parts) or country or "Philippines",
        "latitude": lat,
        "longitude": lon,
        "country_code": country_code,
    }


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


def _get_qr_storage_dir() -> str:
    """Returns the canonical disk path for Shop GCash QR images (static/images/qr)."""
    return os.path.realpath(os.path.join(current_app.static_folder, "images", "qr"))


def _resolve_shop_gcash_qr_url(cursor) -> str | None:
    """
    Looks up the owner-uploaded Shop GCash QR filename in system_settings and
    verifies the image exists on disk under static/images/qr/.
    """
    try:
        cursor.execute(
            """
            SELECT setting_value
            FROM system_settings
            WHERE setting_key = %s
            LIMIT 1
            """,
            (GCASH_QR_SETTING_KEY,),
        )
        row = cursor.fetchone()
    except Exception as exc:
        logger.warning("[SETTINGS] Could not query %s: %s", GCASH_QR_SETTING_KEY, exc)
        return None

    raw_val = (row.get("setting_value") or "").strip() if row else ""
    if not raw_val:
        return None

    safe_name = os.path.basename(raw_val)
    if not safe_name or safe_name in (".", ".."):
        return None

    qr_dir = _get_qr_storage_dir()
    candidate_path = os.path.realpath(os.path.join(qr_dir, safe_name))
    try:
        if os.path.commonpath([qr_dir, candidate_path]) != qr_dir:
            return None
    except ValueError:
        return None

    if os.path.isfile(candidate_path):
        return url_for("static", filename=f"images/qr/{safe_name}")

    return None


def _delete_qr_file_if_exists(stored_filename: str) -> None:
    """Safely removes an obsolete Shop GCash QR file strictly inside static/images/qr."""
    if not stored_filename or not isinstance(stored_filename, str):
        return

    safe_name = os.path.basename(stored_filename.strip())
    if not safe_name or safe_name in (".", ".."):
        return

    qr_dir = _get_qr_storage_dir()
    candidate_path = os.path.realpath(os.path.join(qr_dir, safe_name))

    try:
        if os.path.commonpath([qr_dir, candidate_path]) != qr_dir:
            return
        if os.path.isfile(candidate_path):
            os.remove(candidate_path)
    except (ValueError, OSError) as exc:
        logger.warning("[SETTINGS] Could not remove old GCash QR '%s': %s", safe_name, exc)


def _process_and_save_gcash_qr(file_storage) -> tuple[str | None, bool, str | None]:
    """
    Validates, decodes, composites onto a white background, strips all EXIF
    metadata via OpenCV PNG re-encoding, runs a soft QR readability check, and
    saves the sanitized Shop GCash QR into static/images/qr/.

    Returns:
        tuple[str | None, bool, str | None]: (saved_filename, qr_detected, error_msg)
    """
    if not file_storage or not file_storage.filename:
        return None, False, "Please select a GCash QR image file to upload."

    _, ext = os.path.splitext(file_storage.filename.strip().lower())
    if ext not in ALLOWED_QR_EXTENSIONS:
        return (
            None,
            False,
            "Invalid file format. Please upload a PNG, JPG, JPEG, or WEBP image.",
        )

    # Read 1 byte past the ceiling to detect oversized files safely without exhausting RAM
    raw_bytes = file_storage.read(MAX_QR_FILE_BYTES + 1)
    if not raw_bytes:
        return None, False, "The uploaded file is empty. Please choose a valid QR image."
    if len(raw_bytes) > MAX_QR_FILE_BYTES:
        return (
            None,
            False,
            f"Image exceeds the {MAX_QR_FILE_MB} MB limit. Please upload a smaller QR image.",
        )

    np_buf = np.frombuffer(raw_bytes, dtype=np.uint8)
    decoded = cv2.imdecode(np_buf, cv2.IMREAD_UNCHANGED)
    if decoded is None or decoded.size == 0:
        return (
            None,
            False,
            "Could not read the uploaded file as a valid image. Please upload a clear PNG or JPG.",
        )

    height, width = decoded.shape[:2]
    if height < MIN_QR_DIMENSION or width < MIN_QR_DIMENSION:
        return (
            None,
            False,
            f"Image is too small ({width}x{height}px). Please upload a clearer QR image (at least {MIN_QR_DIMENSION}x{MIN_QR_DIMENSION}px).",
        )

    # Normalize to 3-channel BGR; composite transparent PNG/WEBP onto pure white for reliable scanning
    if decoded.ndim == 2:
        bgr_img = cv2.cvtColor(decoded, cv2.COLOR_GRAY2BGR)
    elif decoded.shape[2] == 4:
        alpha = decoded[:, :, 3:4].astype(np.float32) / 255.0
        fg = decoded[:, :, :3].astype(np.float32)
        bg = np.full_like(fg, 255.0)
        bgr_img = np.clip(fg * alpha + bg * (1.0 - alpha), 0, 255).astype(np.uint8)
    else:
        bgr_img = decoded[:, :, :3]

    # Downscale overly large screenshots proportionally while preserving crisp module edges
    max_side = max(height, width)
    if max_side > MAX_QR_DIMENSION:
        scale = MAX_QR_DIMENSION / float(max_side)
        new_w = max(1, int(round(width * scale)))
        new_h = max(1, int(round(height * scale)))
        bgr_img = cv2.resize(bgr_img, (new_w, new_h), interpolation=cv2.INTER_AREA)

    # Soft QR check: stylized GCash / QR Ph posters with center logos are still allowed
    qr_detected = False
    try:
        detector = cv2.QRCodeDetector()
        qr_text, points, _ = detector.detectAndDecode(bgr_img)
        qr_detected = bool(qr_text) or (points is not None)
    except cv2.error as exc:
        logger.debug("[SETTINGS] OpenCV QR detector soft-check skipped: %s", exc)

    qr_dir = _get_qr_storage_dir()
    os.makedirs(qr_dir, exist_ok=True)

    # Unique filename ensures instant browser cache-busting on /payments after updates
    new_filename = f"shop_gcash_qr_{secrets.token_hex(4)}.png"
    dest_path = os.path.join(qr_dir, new_filename)

    # Fresh PNG re-encoding guarantees all EXIF / GPS / camera metadata is stripped
    saved_ok = cv2.imwrite(dest_path, bgr_img)
    if not saved_ok or not os.path.isfile(dest_path):
        return None, False, "Failed to save the QR image on the server. Please try again."

    return new_filename, qr_detected, None


# ==============================================================================
# OWNER SETTINGS & KYC ACCOUNT APPROVALS (/settings)
# ==============================================================================

@bp.route("/settings")
@login_required
@role_required("Owner")
def settings():
    """
    Renders the organized 3-tab Owner Settings page:
    - Team & Access: User Sign-Up Access, Pending KYC Approvals & Active Directory
    - Pricing & Payments: Dynamic Pricing Rules & Shop GCash QR Code
    - SMS & Location: TextBee Pickup Greeting & Open-Meteo Shop Weather
    """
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

        gcash_qr_url = _resolve_shop_gcash_qr_url(cursor)
        pricing_rules = get_pricing_settings(cursor)

    shop_location = get_shop_location()
    default_pricing_rules = get_default_pricing_settings()

    return render_template(
        "dashboard/settings.html",
        pending_users=pending_users,
        active_users=active_users,
        registration_open=registration_open,
        sms_template=sms_template,
        max_sms_length=MAX_SMS_TEMPLATE_LENGTH,
        gcash_qr_url=gcash_qr_url,
        max_qr_mb=MAX_QR_FILE_MB,
        shop_location=shop_location,
        default_shop_location=DEFAULT_SHOP_LOCATION,
        pricing_rules=pricing_rules,
        default_pricing_rules=default_pricing_rules,
        pricing_service_type_order=SERVICE_TYPE_ORDER,
        pricing_service_type_labels=SERVICE_TYPE_LABELS,
        min_allowed_charge=float(MIN_ALLOWED_CHARGE),
        max_allowed_charge=float(MAX_ALLOWED_CHARGE),
    )


# ==============================================================================
# DYNAMIC PRICING RULES CONFIGURATION (OWNER ONLY)
# ==============================================================================

@bp.route("/settings/pricing", methods=["POST"])
@login_required
@role_required("Owner")
def update_pricing_rules():
    """
    Validates and saves the shop's live default minimum-charge pricing rules
    into system_settings. Changes apply immediately to newly created orders
    while leaving historical orders, receipts, and per-service overrides intact.
    """
    redirect_url = f"{url_for('settings.settings')}#pricingRulesSection"
    is_reset = request.form.get("reset_default") == "1"

    if is_reset:
        new_pricing = get_default_pricing_settings()
    else:
        raw_min_charge = request.form.get("minimum_item_charge", "")
        raw_service_types = request.form.getlist("eligible_service_types")

        new_pricing, error_msg = validate_pricing_rules(
            raw_min_charge, raw_service_types
        )
        if error_msg or new_pricing is None:
            flash(error_msg or "Invalid pricing settings submitted.", "error")
            return redirect(redirect_url)

    with get_db_cursor(commit=True) as cursor:
        old_pricing = get_pricing_settings(cursor)

        # Skip redundant DB writes and audit spam when values have not changed
        if (
            old_pricing["minimum_item_charge"] == new_pricing["minimum_item_charge"]
            and old_pricing["eligible_service_types"]
            == new_pricing["eligible_service_types"]
        ):
            flash(
                "Pricing rules are already set to these values.",
                "info",
            )
            return redirect(redirect_url)

        _upsert_setting(
            cursor,
            PRICING_SETTING_KEY,
            serialize_pricing_rules(new_pricing),
        )

    old_types_label = _format_eligible_types_summary(
        old_pricing["eligible_service_types_list"]
    )
    new_types_label = _format_eligible_types_summary(
        new_pricing["eligible_service_types_list"]
    )

    _log_audit(
        action="Pricing Rules Reset" if is_reset else "Pricing Rules Updated",
        entity_type="settings",
        status="success",
        details=(
            f"Minimum charge: ₱{old_pricing['minimum_item_charge_display']} -> "
            f"₱{new_pricing['minimum_item_charge_display']} | "
            f"Eligible types: {old_types_label} -> {new_types_label}."
        ),
    )

    if is_reset:
        flash(
            f"Pricing rules reset to default (₱{new_pricing['minimum_item_charge_display']} for {new_types_label}).",
            "success",
        )
    elif not new_pricing["is_enabled"]:
        flash(
            "Minimum item charge disabled (₱0.00). New orders will be billed strictly by exact service rate.",
            "success",
        )
    else:
        flash(
            f"Dynamic pricing saved! New orders now use a ₱{new_pricing['minimum_item_charge_display']} minimum charge for {new_types_label}.",
            "success",
        )
    return redirect(redirect_url)


# ==============================================================================
# DYNAMIC SHOP LOCATION & WEATHER GEOCODING (OWNER ONLY)
# ==============================================================================

@bp.route("/api/settings/geocode")
@login_required
@role_required("Owner")
def geocode_shop_location():
    """
    Searches cities and municipalities via Open-Meteo's free Geocoding API
    (prioritizing Philippines matches first, then falling back to global results).
    """
    query = (request.args.get("q") or "").strip()[:MAX_LOCATION_QUERY_LEN]
    if len(query) < 2:
        return jsonify({"ok": True, "query": query, "results": []})

    try:
        # Prioritize Philippine municipalities/cities first so common names match locally
        raw_results = _query_open_meteo_geocode(query, country_code="PH", count=6)
        if not raw_results:
            raw_results = _query_open_meteo_geocode(query, country_code=None, count=6)

        formatted = []
        seen_keys = set()
        for item in raw_results:
            entry = _format_geocode_item(item)
            if not entry:
                continue
            dedup_key = (
                entry["name"].lower(),
                round(entry["latitude"], 2),
                round(entry["longitude"], 2),
            )
            if dedup_key in seen_keys:
                continue
            seen_keys.add(dedup_key)
            formatted.append(entry)
            if len(formatted) >= 6:
                break

        response = jsonify({"ok": True, "query": query, "results": formatted})
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, private"
        return response

    except (urllib.error.URLError, TimeoutError, ValueError, KeyError, OSError) as exc:
        logger.warning("[SETTINGS GEOCODE] Search failed for '%s': %s", query, exc)
        return (
            jsonify(
                {
                    "ok": False,
                    "query": query,
                    "results": [],
                    "error": "Location search is temporarily unavailable. Check your internet connection.",
                }
            ),
            503,
        )


@bp.route("/settings/shop-location", methods=["POST"])
@login_required
@role_required("Owner")
def update_shop_location():
    """
    Validates and saves the shop's active weather location (name + coordinates),
    clears stale weather caches, and logs the change in audit_log.
    """
    redirect_url = f"{url_for('settings.settings')}#shopLocationSection"

    if request.form.get("reset_default") == "1":
        location_payload = dict(DEFAULT_SHOP_LOCATION)
    else:
        location_name = (request.form.get("location_name") or "").strip()[
            :MAX_LOCATION_NAME_LEN
        ]
        raw_lat = (request.form.get("latitude") or "").strip()
        raw_lon = (request.form.get("longitude") or "").strip()

        if len(location_name) < 2:
            flash(
                "Please search and select a valid city or municipality from the list.",
                "error",
            )
            return redirect(redirect_url)

        try:
            lat = round(float(raw_lat), 4)
            lon = round(float(raw_lon), 4)
        except ValueError:
            flash(
                "Invalid location coordinates. Please pick a location from the search suggestions.",
                "error",
            )
            return redirect(redirect_url)

        if not (
            math.isfinite(lat)
            and math.isfinite(lon)
            and -90.0 <= lat <= 90.0
            and -180.0 <= lon <= 180.0
        ):
            flash("Location coordinates are out of valid geographic range.", "error")
            return redirect(redirect_url)

        location_payload = {
            "name": location_name,
            "latitude": lat,
            "longitude": lon,
        }

    with get_db_cursor(commit=True) as cursor:
        _upsert_setting(
            cursor,
            SHOP_LOCATION_SETTING_KEY,
            json.dumps(location_payload),
        )
        # Clear persisted offline weather cache so stale readings from the old city are never reused
        _upsert_setting(cursor, WEATHER_CACHE_KEY, "")

    # Invalidate in-memory caches in both Dashboard and AI Forecast immediately
    invalidate_weather_cache()
    invalidate_forecast_weather_cache()

    _log_audit(
        action="Shop Location Updated",
        entity_type="settings",
        status="success",
        details=(
            f"Updated shop weather location to '{location_payload['name']}' "
            f"({location_payload['latitude']:.4f}, {location_payload['longitude']:.4f})."
        ),
    )

    flash(
        f"Shop weather location updated to {location_payload['name']}! Dashboard and AI Forecast are now synced.",
        "success",
    )
    return redirect(redirect_url)


@bp.route("/settings/gcash-qr/upload", methods=["POST"])
@login_required
@role_required("Owner")
def upload_gcash_qr():
    """
    Validates, sanitizes (OpenCV re-encode + EXIF strip), and stores the shop's
    official GCash QR code, replacing any previous QR file on disk.
    """
    redirect_url = f"{url_for('settings.settings')}#gcashQrSection"
    qr_file = request.files.get("gcash_qr_image")
    new_filename, qr_detected, error_msg = _process_and_save_gcash_qr(qr_file)

    if error_msg or not new_filename:
        flash(error_msg or "Unable to process the GCash QR image.", "error")
        return redirect(redirect_url)

    old_filename = ""
    with get_db_cursor(commit=True) as cursor:
        cursor.execute(
            "SELECT setting_value FROM system_settings WHERE setting_key = %s LIMIT 1",
            (GCASH_QR_SETTING_KEY,),
        )
        existing_row = cursor.fetchone()
        if existing_row and existing_row.get("setting_value"):
            old_filename = existing_row["setting_value"].strip()

        _upsert_setting(cursor, GCASH_QR_SETTING_KEY, new_filename)

    if old_filename and old_filename != new_filename:
        _delete_qr_file_if_exists(old_filename)

    _log_audit(
        action="Shop GCash QR Updated",
        entity_type="settings",
        status="success",
        details=(
            f"Uploaded sanitized Shop GCash QR '{new_filename}' "
            f"(OpenCV QR pattern detected: {'yes' if qr_detected else 'soft-warning'})."
        ),
    )

    if qr_detected:
        flash(
            "Shop GCash QR code saved and verified! It is now active on the Payments page.",
            "success",
        )
    else:
        flash(
            "Shop GCash QR code saved! Please test-scan it once with your GCash app to confirm readability.",
            "success",
        )
    return redirect(redirect_url)


@bp.route("/settings/gcash-qr/remove", methods=["POST"])
@login_required
@role_required("Owner")
def remove_gcash_qr():
    """Clears the active Shop GCash QR setting and removes the stored QR image from disk."""
    redirect_url = f"{url_for('settings.settings')}#gcashQrSection"
    old_filename = ""
    with get_db_cursor(commit=True) as cursor:
        cursor.execute(
            "SELECT setting_value FROM system_settings WHERE setting_key = %s LIMIT 1",
            (GCASH_QR_SETTING_KEY,),
        )
        existing_row = cursor.fetchone()
        if existing_row and existing_row.get("setting_value"):
            old_filename = existing_row["setting_value"].strip()

        if not old_filename:
            flash("No Shop GCash QR code is currently configured.", "info")
            return redirect(redirect_url)

        _upsert_setting(cursor, GCASH_QR_SETTING_KEY, "")

    _delete_qr_file_if_exists(old_filename)

    _log_audit(
        action="Shop GCash QR Removed",
        entity_type="settings",
        status="success",
        details=f"Removed Shop GCash QR file '{old_filename}'.",
    )
    flash("Shop GCash QR code removed.", "success")
    return redirect(redirect_url)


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
    redirect_url = f"{url_for('settings.settings')}#smsTemplateSection"
    new_template = request.form.get("sms_template", "").strip()
    if not new_template:
        flash("Please enter a text message before saving.", "error")
        return redirect(redirect_url)

    if len(new_template) > MAX_SMS_TEMPLATE_LENGTH:
        flash(
            f"SMS greeting must not exceed {MAX_SMS_TEMPLATE_LENGTH} characters.",
            "error",
        )
        return redirect(redirect_url)

    with get_db_cursor(commit=True) as cursor:
        _upsert_setting(cursor, "sms_template", new_template)

    _log_audit(
        action="SMS Template Updated",
        entity_type="settings",
        status="success",
        details=f"Updated pickup SMS greeting ({len(new_template)} chars).",
    )
    flash("Text message notification saved.", "success")
    return redirect(redirect_url)


@bp.route("/approve_user/<int:user_id>", methods=["POST"])
@login_required
@role_required("Owner")
def approve_user(user_id):
    """Approves a pending team member account so they can sign in."""
    redirect_url = f"{url_for('settings.settings')}#teamAccessSection"
    with get_db_cursor(commit=True) as cursor:
        cursor.execute(
            "SELECT user_id, username, role FROM users WHERE user_id = %s AND is_active = FALSE LIMIT 1",
            (user_id,),
        )
        pending_user = cursor.fetchone()
        if not pending_user:
            flash("Account request not found or already processed.", "error")
            return redirect(redirect_url)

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
    return redirect(redirect_url)


@bp.route("/reject_user/<int:user_id>", methods=["POST"])
@login_required
@role_required("Owner")
def reject_user(user_id):
    """Declines a pending account request and deletes its stored Valid ID image from disk."""
    redirect_url = f"{url_for('settings.settings')}#teamAccessSection"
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
            return redirect(redirect_url)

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
    return redirect(redirect_url)


@bp.route("/toggle_registration", methods=["POST"])
@login_required
@role_required("Owner")
def toggle_registration():
    """Toggles the global user registration gate between open and closed."""
    redirect_url = f"{url_for('settings.settings')}#teamAccessSection"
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
    return redirect(redirect_url)