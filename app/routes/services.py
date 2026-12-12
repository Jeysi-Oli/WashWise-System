"""
MODULE: app/routes/services.py
DESCRIPTION: Manage laundry services, sanitized images, live shop pricing
             visibility, and per-service minimum charge overrides.
"""

import json
import logging
import os
import uuid
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

import cv2
import numpy as np
from flask import (
    Blueprint,
    current_app,
    flash,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.utils import secure_filename

from app.db import get_db_cursor
from app.pricing import (
    MAX_ALLOWED_CHARGE,
    MIN_ALLOWED_CHARGE,
    SERVICE_TYPE_LABELS,
    get_pricing_settings,
    get_service_pricing_overrides,
    resolve_service_pricing,
    save_service_pricing_override,
    validate_service_pricing_override,
)
from app.utils import login_required, role_required

logger = logging.getLogger(__name__)

bp = Blueprint("services", __name__)

ALLOWED_SERVICE_TYPES = frozenset({"per_kg", "per_piece", "fixed"})
ALLOWED_IMAGE_EXTENSIONS = frozenset({".jpg", ".jpeg", ".png", ".webp"})
MAX_IMAGE_BYTES = 5 * 1024 * 1024  # 5 MB
MAX_IMAGE_DIMENSION = 1200
MAX_PRICE_VALUE = 100000.0
MAX_NAME_LENGTH = 100
MAX_UNIT_LENGTH = 30
MAX_DESC_LENGTH = 500


def _get_client_ip() -> str:
    """Returns the client IP address for security audit logging."""
    return (request.remote_addr or "127.0.0.1").strip()[:45]


def _get_service_upload_dir() -> str:
    """Returns the canonical absolute path to static/images/services."""
    return os.path.realpath(
        os.path.join(current_app.root_path, "static", "images", "services")
    )


def _format_pricing_rule_summary(override_config: dict | None) -> str:
    """Formats a per-service minimum-charge override for readable audit logs."""
    cfg = override_config or {}
    mode = str(cfg.get("mode") or "default").strip().lower()
    if mode == "none":
        return "No Minimum Charge"
    if mode == "custom":
        display_val = cfg.get("minimum_charge_display")
        if not display_val and cfg.get("minimum_charge") is not None:
            display_val = f"{float(cfg['minimum_charge']):,.2f}"
        return f"Custom Min PHP {display_val or '0.00'}"
    return "Shop Default"


def _log_audit(
    action: str,
    status: str = "success",
    details: str = "",
    entity_id=None,
) -> None:
    """Records service catalog changes in the audit_log table."""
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
                VALUES (%s, %s, 'services', %s, %s, %s, %s)
                """,
                (
                    actor_id,
                    action[:50],
                    entity_id,
                    ip,
                    ua,
                    json.dumps({"status": status, "details": details}),
                ),
            )
    except Exception as exc:
        logger.error("[AUDIT LOG] Failed to record service action '%s': %s", action, exc)


def _parse_valid_price(raw_price: str) -> Decimal | None:
    """Parses a finite, non-negative service price with ROUND_HALF_UP centavos."""
    try:
        raw_dec = Decimal(str(raw_price or "").strip())
    except (InvalidOperation, TypeError, ValueError):
        return None

    max_price = Decimal(str(MAX_PRICE_VALUE))
    if not raw_dec.is_finite() or raw_dec < Decimal("0.00") or raw_dec > max_price:
        return None

    return raw_dec.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _save_sanitized_service_image(file) -> tuple[str | None, str | None]:
    """
    Validates, resizes if oversized, strips EXIF metadata via OpenCV
    re-encoding, and saves an uploaded service photo.

    Returns:
        tuple[str | None, str | None]: (saved_filename, error_message)
        Returns (None, None) when no file was provided.
    """
    if not file or not file.filename or not file.filename.strip():
        return None, None

    safe_original = secure_filename(file.filename)
    ext = os.path.splitext(safe_original)[1].lower()
    if ext not in ALLOWED_IMAGE_EXTENSIONS:
        return None, "Invalid image format. Please upload a JPG, PNG, or WEBP file."

    # Read up to MAX_IMAGE_BYTES + 1 to enforce size ceiling without loading huge payloads
    raw_bytes = file.read(MAX_IMAGE_BYTES + 1)
    if not raw_bytes:
        return None, "Uploaded image file is empty."
    if len(raw_bytes) > MAX_IMAGE_BYTES:
        return None, "Service photo must not exceed 5 MB."

    np_buffer = np.frombuffer(raw_bytes, dtype=np.uint8)
    decoded = cv2.imdecode(np_buffer, cv2.IMREAD_UNCHANGED)
    if decoded is None or decoded.size == 0:
        return None, "Invalid or corrupted image file. Please upload a real photo."

    # Downscale oversized photos proportionally so service flip cards load smoothly
    height, width = decoded.shape[:2]
    max_side = max(height, width)
    if max_side > MAX_IMAGE_DIMENSION:
        scale = MAX_IMAGE_DIMENSION / float(max_side)
        new_size = (max(1, int(width * scale)), max(1, int(height * scale)))
        decoded = cv2.resize(decoded, new_size, interpolation=cv2.INTER_AREA)

    # Re-encode through OpenCV to strip camera EXIF and GPS metadata
    target_ext = ".jpg" if ext in (".jpg", ".jpeg") else ext
    if target_ext == ".jpg":
        # Flatten alpha channel onto white background if needed before JPEG encoding
        if decoded.ndim == 3 and decoded.shape[2] == 4:
            alpha = decoded[:, :, 3:4].astype(np.float32) / 255.0
            rgb = decoded[:, :, :3].astype(np.float32)
            white = np.full_like(rgb, 255.0)
            decoded = (rgb * alpha + white * (1.0 - alpha)).astype(np.uint8)
        encode_params = [int(cv2.IMWRITE_JPEG_QUALITY), 88]
    elif target_ext == ".webp":
        encode_params = [int(cv2.IMWRITE_WEBP_QUALITY), 88]
    else:
        encode_params = [int(cv2.IMWRITE_PNG_COMPRESSION), 6]

    ok, encoded = cv2.imencode(target_ext, decoded, encode_params)
    if not ok:
        return None, "Unable to process uploaded image. Please try another photo."

    filename = f"{uuid.uuid4().hex}{target_ext}"
    upload_dir = _get_service_upload_dir()
    os.makedirs(upload_dir, exist_ok=True)
    target_path = os.path.join(upload_dir, filename)

    try:
        with open(target_path, "wb") as out_file:
            out_file.write(encoded.tobytes())
    except OSError as exc:
        logger.error("[SERVICES] Failed writing sanitized image '%s': %s", filename, exc)
        return None, "Could not save the service photo on the server."

    return filename, None


def _remove_service_image(stored_filename: str | None) -> None:
    """Safely removes a replaced service photo inside static/images/services."""
    if not stored_filename or not isinstance(stored_filename, str):
        return

    clean_name = os.path.basename(stored_filename.strip())
    if not clean_name or clean_name in (".", ".."):
        return

    upload_dir = _get_service_upload_dir()
    candidate = os.path.realpath(os.path.join(upload_dir, clean_name))

    try:
        if os.path.commonpath([upload_dir, candidate]) != upload_dir:
            return
    except ValueError:
        return

    if os.path.isfile(candidate):
        try:
            os.remove(candidate)
        except OSError as exc:
            logger.warning("[SERVICES] Could not remove old photo '%s': %s", clean_name, exc)


@bp.route("/services")
@login_required
def services():
    """
    Renders the active laundry service catalog (full CRUD for Owner, read-only
    for Staff), enriched with each service's effective minimum-charge rule.
    """
    with get_db_cursor() as cursor:
        cursor.execute(
            """
            SELECT
                service_id, service_name, service_type,
                price, unit_label, description, image_path, is_active
            FROM services
            WHERE is_active = TRUE
            ORDER BY service_name ASC
            """
        )
        laundry_services = cursor.fetchall()
        pricing_rules = get_pricing_settings(cursor)
        service_overrides = get_service_pricing_overrides(cursor)

    # Resolve each service's live minimum-charge policy for flip cards and Edit modals
    for svc in laundry_services:
        effective = resolve_service_pricing(
            service_id=svc["service_id"],
            service_type=svc.get("service_type") or "per_kg",
            pricing_config=pricing_rules,
            service_overrides=service_overrides,
        )
        svc["pricing_mode"] = effective["mode"]
        svc["pricing_min_enabled"] = effective["is_enabled"]
        svc["pricing_min_str"] = effective["minimum_item_charge_str"]
        svc["pricing_min_display"] = effective["minimum_item_charge_display"]
        svc["pricing_source"] = effective["source"]
        svc["custom_min_input_val"] = (
            effective["minimum_item_charge_str"] if effective["mode"] == "custom" else ""
        )

    return render_template(
        "dashboard/services.html",
        services_data=laundry_services,
        pricing_rules=pricing_rules,
        pricing_service_type_labels=SERVICE_TYPE_LABELS,
        min_allowed_charge=float(MIN_ALLOWED_CHARGE),
        max_allowed_charge=float(MAX_ALLOWED_CHARGE),
    )


@bp.route("/services/add", methods=["POST"])
@login_required
@role_required("Owner")
def add_service():
    """
    Creates a new active laundry service with validated pricing, optional
    per-service minimum charge override, and optional sanitized photo.
    """
    service_name = request.form.get("service_name", "").strip()
    service_type = request.form.get("service_type", "").strip()
    unit_label = request.form.get("unit_label", "").strip()
    description = request.form.get("description", "").strip() or None
    price = _parse_valid_price(request.form.get("price", ""))
    raw_min_mode = request.form.get("min_charge_mode", "default")
    raw_custom_min = request.form.get("custom_min_charge", "")

    if not service_name or len(service_name) > MAX_NAME_LENGTH:
        flash(f"Service name is required (max {MAX_NAME_LENGTH} characters).", "error")
        return redirect(url_for("services.services"))

    if service_type not in ALLOWED_SERVICE_TYPES:
        flash("Please select a valid pricing type.", "error")
        return redirect(url_for("services.services"))

    if not unit_label or len(unit_label) > MAX_UNIT_LENGTH:
        flash(f"Unit label is required (max {MAX_UNIT_LENGTH} characters).", "error")
        return redirect(url_for("services.services"))

    if price is None:
        flash("Please enter a valid non-negative price.", "error")
        return redirect(url_for("services.services"))

    if description and len(description) > MAX_DESC_LENGTH:
        flash(f"Description must not exceed {MAX_DESC_LENGTH} characters.", "error")
        return redirect(url_for("services.services"))

    override_config, override_err = validate_service_pricing_override(
        raw_min_mode, raw_custom_min
    )
    if override_err or override_config is None:
        flash(override_err or "Invalid minimum charge rule selected.", "error")
        return redirect(url_for("services.services"))

    image_file = request.files.get("service_image")
    image_path, img_error = _save_sanitized_service_image(image_file)
    if img_error:
        flash(img_error, "error")
        return redirect(url_for("services.services"))

    try:
        with get_db_cursor(commit=True) as cursor:
            cursor.execute(
                """
                SELECT service_id FROM services
                WHERE LOWER(service_name) = LOWER(%s) AND is_active = TRUE
                LIMIT 1
                """,
                (service_name,),
            )
            if cursor.fetchone():
                _remove_service_image(image_path)
                flash(f"An active service named '{service_name}' already exists.", "error")
                return redirect(url_for("services.services"))

            cursor.execute(
                """
                INSERT INTO services
                (service_name, service_type, price, unit_label, description, image_path, is_active)
                VALUES (%s, %s, %s, %s, %s, %s, TRUE)
                """,
                (service_name, service_type, price, unit_label, description, image_path),
            )
            new_service_id = cursor.lastrowid

            # Persist per-service pricing rule atomically when customized
            if override_config["mode"] != "default":
                save_service_pricing_override(cursor, new_service_id, override_config)
    except Exception as exc:
        _remove_service_image(image_path)
        logger.error("[SERVICES] Failed adding service '%s': %s", service_name, exc)
        flash("Unable to save the new service right now.", "error")
        return redirect(url_for("services.services"))

    rule_summary = _format_pricing_rule_summary(override_config)
    _log_audit(
        action="Service Added",
        details=(
            f"Created '{service_name}' at PHP {price:.2f} / {unit_label} "
            f"({service_type}) | Min Rule: {rule_summary}."
        ),
        entity_id=new_service_id,
    )
    flash(f"Service '{service_name}' added successfully.", "success")
    return redirect(url_for("services.services"))


@bp.route("/services/edit/<int:service_id>", methods=["POST"])
@login_required
@role_required("Owner")
def edit_service(service_id):
    """
    Updates an existing active service's pricing, unit, description,
    per-service minimum charge override, and optional photo.
    """
    unit_label = request.form.get("unit_label", "").strip()
    description = request.form.get("description", "").strip() or None
    price = _parse_valid_price(request.form.get("price", ""))
    raw_min_mode = request.form.get("min_charge_mode", "default")
    raw_custom_min = request.form.get("custom_min_charge", "")

    if not unit_label or len(unit_label) > MAX_UNIT_LENGTH:
        flash(f"Unit label is required (max {MAX_UNIT_LENGTH} characters).", "error")
        return redirect(url_for("services.services"))

    if price is None:
        flash("Please enter a valid non-negative price.", "error")
        return redirect(url_for("services.services"))

    if description and len(description) > MAX_DESC_LENGTH:
        flash(f"Description must not exceed {MAX_DESC_LENGTH} characters.", "error")
        return redirect(url_for("services.services"))

    override_config, override_err = validate_service_pricing_override(
        raw_min_mode, raw_custom_min
    )
    if override_err or override_config is None:
        flash(override_err or "Invalid minimum charge rule selected.", "error")
        return redirect(url_for("services.services"))

    image_file = request.files.get("service_image")
    new_image_path, img_error = _save_sanitized_service_image(image_file)
    if img_error:
        flash(img_error, "error")
        return redirect(url_for("services.services"))

    old_image = None
    existing_service = None
    old_rule_summary = "Shop Default"

    try:
        with get_db_cursor(commit=True) as cursor:
            cursor.execute(
                """
                SELECT service_id, service_name, price, unit_label, image_path
                FROM services
                WHERE service_id = %s AND is_active = TRUE
                LIMIT 1
                """,
                (service_id,),
            )
            existing_service = cursor.fetchone()
            if not existing_service:
                _remove_service_image(new_image_path)
                flash("Service not found or already deleted.", "error")
                return redirect(url_for("services.services"))

            old_overrides = get_service_pricing_overrides(cursor)
            old_rule_summary = _format_pricing_rule_summary(old_overrides.get(service_id))

            old_image = existing_service.get("image_path")
            final_image_path = new_image_path if new_image_path else old_image

            cursor.execute(
                """
                UPDATE services
                SET price = %s, unit_label = %s, description = %s, image_path = %s
                WHERE service_id = %s AND is_active = TRUE
                """,
                (price, unit_label, description, final_image_path, service_id),
            )

            # Save or clear per-service override atomically in the same transaction
            save_service_pricing_override(cursor, service_id, override_config)
    except Exception as exc:
        _remove_service_image(new_image_path)
        logger.error("[SERVICES] Failed updating service_id=%s: %s", service_id, exc)
        flash("Unable to update service right now.", "error")
        return redirect(url_for("services.services"))

    # Remove replaced photo from disk only after the database update has committed
    if new_image_path and old_image and old_image != new_image_path:
        _remove_service_image(old_image)

    old_price = float(existing_service.get("price") or 0)
    new_rule_summary = _format_pricing_rule_summary(override_config)
    _log_audit(
        action="Service Updated",
        details=(
            f"Updated '{existing_service['service_name']}': "
            f"PHP {old_price:.2f} -> PHP {price:.2f} / {unit_label} | "
            f"Min Rule: {old_rule_summary} -> {new_rule_summary}."
        ),
        entity_id=service_id,
    )
    flash(f"Service '{existing_service['service_name']}' updated successfully.", "success")
    return redirect(url_for("services.services"))


@bp.route("/services/deactivate/<int:service_id>", methods=["POST"])
@login_required
@role_required("Owner")
def deactivate_service(service_id):
    """Soft-deactivates a service so past order records and analytics remain intact."""
    with get_db_cursor(commit=True) as cursor:
        cursor.execute(
            """
            SELECT service_id, service_name
            FROM services
            WHERE service_id = %s AND is_active = TRUE
            LIMIT 1
            """,
            (service_id,),
        )
        existing_service = cursor.fetchone()
        if not existing_service:
            flash("Service not found or already deleted.", "error")
            return redirect(url_for("services.services"))

        cursor.execute(
            "UPDATE services SET is_active = FALSE WHERE service_id = %s AND is_active = TRUE",
            (service_id,),
        )

    _log_audit(
        action="Service Deactivated",
        details=f"Soft-deactivated service '{existing_service['service_name']}'.",
        entity_id=service_id,
    )
    flash(f"Service '{existing_service['service_name']}' deleted.", "success")
    return redirect(url_for("services.services"))