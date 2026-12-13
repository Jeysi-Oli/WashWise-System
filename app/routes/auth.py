"""
MODULE: app/routes/auth.py
DESCRIPTION: Implement credential, biometric, and Google OAuth 2.0 authentication
             (with live Google profile photo sync), registration, and account recovery.
"""

import json
import logging
import os
import random
import re
import secrets
import threading
import time
import uuid
from urllib.parse import urlparse

import mysql.connector
from flask import (
    Blueprint,
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_mail import Message
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from werkzeug.security import check_password_hash, generate_password_hash

from app import mail, oauth
from app.biometric_utils import (
    analyze_face,
    base64_to_image,
    check_liveness,
    cosine_similarity,
    decode_image_bytes,
    decrypt_encoding,
    encrypt_encoding,
    is_sface_encoding,
    sanitize_and_save_image,
    verify_head_turn_liveness,
    verify_three_angle_geometry,
)
from app.db import get_db_cursor

logger = logging.getLogger(__name__)

bp = Blueprint("auth", __name__)

# SFace 128-D cosine similarity thresholds (higher values indicate stronger similarity)
LOGIN_MATCH_SIMILARITY = 0.42      # Live frontal scan against enrolled database templates
DUPLICATE_FACE_SIMILARITY = 0.38   # Prevents re-registering an already enrolled face or ID
ID_MATCH_SIMILARITY = 0.30         # Live frontal scan against printed or aged Valid ID portrait
ANGLE_MATCH_SIMILARITY = 0.28      # Same-person identity consistency across head-turn angles

# Server-side 3-attempt lockout policy
MAX_FACE_ATTEMPTS = 3
FACE_LOCKOUT_SECONDS = 180         # 3-minute cooldown after 3 failed Face ID attempts
MAX_PASSWORD_ATTEMPTS = 3
PASSWORD_LOCKOUT_SECONDS = 60      # 1-minute cooldown after 3 failed credential attempts

# Liveness challenge token lifetime and upload constraints
LIVENESS_TOKEN_MAX_AGE = 180       # 3 minutes to complete webcam challenge before expiry
ALLOWED_ID_EXTENSIONS = {".jpg", ".jpeg", ".png"}
EMAIL_REGEX = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
USERNAME_REGEX = re.compile(r"^[A-Za-z0-9_.-]{3,50}$")

# Zero-migration key in system_settings storing user_id -> verified Google picture URL
GOOGLE_AVATARS_SETTING_KEY = "user_google_avatars"
MAX_AVATAR_URL_LENGTH = 500

# Session keys cleared after Google OAuth signup or registration completion
_GOOGLE_SESSION_KEYS = (
    "google_email",
    "google_fname",
    "google_mname",
    "google_lname",
    "google_id",
    "google_uname",
    "google_picture",
)


class _ServerRateLimiter:
    """Thread-safe in-memory rate limiter enforcing lockouts independent of client cookies."""

    def __init__(self):
        self._lock = threading.Lock()
        self._records = {}

    def _prune_stale(self, now: float) -> None:
        """Removes expired records to keep memory usage bounded."""
        stale_keys = [
            key
            for key, entry in self._records.items()
            if entry["lockout_until"] <= now and (now - entry["last_attempt"]) > 900
        ]
        for key in stale_keys:
            self._records.pop(key, None)

    def get_remaining_lockout(self, key: str) -> int:
        """Returns remaining lockout seconds for the key, or 0 if not locked."""
        now = time.time()
        with self._lock:
            entry = self._records.get(key)
            if not entry:
                return 0
            remaining = entry["lockout_until"] - now
            if remaining > 0:
                return int(remaining) + 1
            if entry["lockout_until"] > 0:
                self._records.pop(key, None)
            return 0

    def record_failure(self, key: str, max_attempts: int, lockout_seconds: int) -> tuple[bool, int]:
        """
        Increments the failure counter for a key and activates lockout on threshold.

        Returns:
            tuple[bool, int]: (is_now_locked, remaining_attempts_before_lockout)
        """
        now = time.time()
        with self._lock:
            if len(self._records) > 2000:
                self._prune_stale(now)

            entry = self._records.get(key)
            if not entry or (now - entry["last_attempt"]) > 900:
                entry = {"count": 0, "lockout_until": 0.0, "last_attempt": now}

            entry["count"] += 1
            entry["last_attempt"] = now

            if entry["count"] >= max_attempts:
                entry["lockout_until"] = now + lockout_seconds
                self._records[key] = entry
                return True, 0

            self._records[key] = entry
            return False, max_attempts - entry["count"]

    def reset(self, key: str) -> None:
        """Clears failure history after a successful authentication."""
        with self._lock:
            self._records.pop(key, None)


class _OneTimeNonceStore:
    """Tracks consumed liveness challenge nonces in memory to prevent token replay attacks."""

    def __init__(self):
        self._lock = threading.Lock()
        self._consumed = {}

    def consume(self, nonce: str, ttl_seconds: int = LIVENESS_TOKEN_MAX_AGE + 60) -> bool:
        """Marks a nonce as used. Returns False if the nonce was already consumed."""
        now = time.time()
        with self._lock:
            expired = [n for n, exp in self._consumed.items() if exp <= now]
            for n in expired:
                self._consumed.pop(n, None)

            if nonce in self._consumed:
                return False

            self._consumed[nonce] = now + ttl_seconds
            return True


_RATE_LIMITER = _ServerRateLimiter()
_NONCE_STORE = _OneTimeNonceStore()


def _get_client_ip() -> str:
    """Returns the client IP address used for rate limiting and audit logging."""
    return (request.remote_addr or "127.0.0.1").strip()[:45]


def _get_serializer() -> URLSafeTimedSerializer:
    """Creates a URLSafeTimedSerializer bound to the active Flask SECRET_KEY."""
    return URLSafeTimedSerializer(current_app.config["SECRET_KEY"])


def _sanitize_google_picture_url(raw_url: str | None) -> str | None:
    """Validates that a Google profile photo URL is a safe HTTPS link."""
    url = (raw_url or "").strip()
    if not url or len(url) > MAX_AVATAR_URL_LENGTH:
        return None
    try:
        parsed = urlparse(url)
    except ValueError:
        return None
    if parsed.scheme != "https" or not parsed.netloc:
        return None
    return url


def _load_google_avatars_map(cursor) -> dict[str, str]:
    """Reads the JSON mapping of user_id -> Google photo URL from system_settings."""
    try:
        cursor.execute(
            "SELECT setting_value FROM system_settings WHERE setting_key = %s LIMIT 1",
            (GOOGLE_AVATARS_SETTING_KEY,),
        )
        row = cursor.fetchone()
        raw_val = (row.get("setting_value") or "").strip() if row else ""
        if not raw_val:
            return {}
        parsed = json.loads(raw_val)
        return parsed if isinstance(parsed, dict) else {}
    except Exception as exc:
        logger.warning("[AUTH] Could not load Google avatar map: %s", exc)
        return {}


def get_user_google_avatar(user_id: int) -> str | None:
    """Returns the persisted Google profile photo URL for a user, if available."""
    if not user_id:
        return None
    try:
        with get_db_cursor() as cursor:
            avatars = _load_google_avatars_map(cursor)
            return _sanitize_google_picture_url(avatars.get(str(user_id)))
    except Exception as exc:
        logger.warning("[AUTH] Failed fetching Google avatar for user_id=%s: %s", user_id, exc)
        return None


def _save_user_google_avatar(user_id: int, picture_url: str | None) -> None:
    """Persists or refreshes a user's Google photo URL inside system_settings."""
    clean_url = _sanitize_google_picture_url(picture_url)
    if not user_id or not clean_url:
        return

    try:
        with get_db_cursor(commit=True) as cursor:
            avatars = _load_google_avatars_map(cursor)
            if avatars.get(str(user_id)) == clean_url:
                return

            avatars[str(user_id)] = clean_url
            serialized = json.dumps(avatars)

            cursor.execute(
                "SELECT setting_key FROM system_settings WHERE setting_key = %s LIMIT 1",
                (GOOGLE_AVATARS_SETTING_KEY,),
            )
            if cursor.fetchone():
                cursor.execute(
                    "UPDATE system_settings SET setting_value = %s WHERE setting_key = %s",
                    (serialized, GOOGLE_AVATARS_SETTING_KEY),
                )
            else:
                cursor.execute(
                    "INSERT INTO system_settings (setting_key, setting_value) VALUES (%s, %s)",
                    (GOOGLE_AVATARS_SETTING_KEY, serialized),
                )
    except Exception as exc:
        logger.warning("[AUTH] Failed saving Google avatar for user_id=%s: %s", user_id, exc)


def _issue_liveness_challenge(mode: str) -> dict:
    """Generates a server-signed, time-bound, single-use liveness challenge payload."""
    nonce = secrets.token_urlsafe(16)
    if mode == "register":
        sequence = random.choice(
            [
                ["FRONT", "RIGHT", "LEFT"],
                ["RIGHT", "FRONT", "LEFT"],
                ["LEFT", "FRONT", "RIGHT"],
            ]
        )
        challenge_data = {"mode": "register", "sequence": sequence, "nonce": nonce}
    else:
        direction = random.choice(["LEFT", "RIGHT"])
        challenge_data = {"mode": "login", "direction": direction, "nonce": nonce}

    token = _get_serializer().dumps(challenge_data, salt="washwise-liveness-challenge")
    return {
        "token": token,
        "mode": challenge_data["mode"],
        "direction": challenge_data.get("direction"),
        "sequence": challenge_data.get("sequence"),
        "expires_in": LIVENESS_TOKEN_MAX_AGE,
    }


def _verify_liveness_token(token: str, expected_mode: str) -> tuple[bool, str]:
    """
    Validates the cryptographic signature, expiration, mode, and single-use nonce
    of a submitted liveness challenge token.
    """
    if not token or not isinstance(token, str):
        return False, "Missing biometric session token. Please start a fresh face scan."

    try:
        payload = _get_serializer().loads(
            token,
            salt="washwise-liveness-challenge",
            max_age=LIVENESS_TOKEN_MAX_AGE,
        )
    except SignatureExpired:
        return False, "Your face scan session expired. Please scan your face again."
    except BadSignature:
        return False, "Invalid biometric session token. Please scan your face again."

    if not isinstance(payload, dict) or payload.get("mode") != expected_mode:
        return False, "Mismatched biometric challenge token. Please scan again."

    nonce = payload.get("nonce")
    if not nonce or not _NONCE_STORE.consume(str(nonce)):
        return False, "This face scan has already been submitted. Please start a new scan."

    return True, ""


def _format_wait_time(seconds: int) -> str:
    """Formats a duration in seconds as a human-readable countdown string."""
    mins, secs = divmod(max(1, int(seconds)), 60)
    if mins > 0:
        return f"{mins}m {secs}s"
    return f"{secs}s"


def _start_session(user: dict, avatar_url: str | None = None) -> None:
    """
    Regenerates session state to prevent session fixation, initializes authenticated
    user keys (including Google avatar & link status), and resets lockout counters.
    """
    resolved_avatar = _sanitize_google_picture_url(avatar_url) or get_user_google_avatar(
        user["user_id"]
    )
    is_google_linked = bool(
        user.get("google_id") or (user.get("auth_provider") or "").strip().lower() == "google"
    )

    session.clear()
    session.permanent = True
    session["user_id"] = user["user_id"]
    session["first_name"] = user["first_name"]
    session["last_name"] = user["last_name"]
    session["role"] = user["role"]
    session["google_linked"] = is_google_linked
    if resolved_avatar:
        session["avatar_url"] = resolved_avatar

    client_ip = _get_client_ip()
    _RATE_LIMITER.reset(f"face:{client_ip}")
    _RATE_LIMITER.reset(f"pwd:{client_ip}")


def _record_login(user_id: int) -> None:
    """Updates the authenticated user's last_login_at timestamp."""
    with get_db_cursor(commit=True) as cursor:
        cursor.execute(
            "UPDATE users SET last_login_at = NOW() WHERE user_id = %s",
            (user_id,),
        )


def _log_audit(
    action: str,
    entity_type: str = "auth",
    status: str = "failed",
    details: str = "",
    user_id=None,
) -> None:
    """Records authentication and biometric security events in the audit_log table."""
    ip = _get_client_ip()
    ua = request.user_agent.string[:255] if request.user_agent and request.user_agent.string else None

    try:
        with get_db_cursor(commit=True) as cursor:
            cursor.execute(
                """
                INSERT INTO audit_log
                (user_id, action, entity_type, entity_id, ip_address, user_agent, new_values)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    user_id,
                    action[:50],
                    entity_type[:50],
                    user_id,
                    ip,
                    ua,
                    json.dumps({"status": status, "details": details}),
                ),
            )
    except Exception as exc:
        logger.error("[AUDIT LOG ERROR] Failed to record audit event '%s': %s", action, exc)


def _split_google_name(given_name: str, family_name: str) -> tuple[str, str, str]:
    """
    Extracts middle initials or middle names bundled by Google OAuth into either
    family_name (e.g., 'M. Oli') or given_name (e.g., 'John Clarence M.').
    """
    first = (given_name or "").strip()
    middle = ""
    last = (family_name or "").strip()

    match_last = re.match(r"^([A-Za-z]{1,2}\.?)\s+(.+)$", last)
    if match_last:
        middle = match_last.group(1)
        last = match_last.group(2).strip()
        return first, middle, last

    match_first = re.match(r"^(.+?)\s+([A-Za-z]{1,2}\.?)$", first)
    if match_first:
        first = match_first.group(1).strip()
        middle = match_first.group(2)

    return first, middle, last


def _save_register_draft(first_name, middle_name, last_name, email, username, role) -> None:
    """Stores non-sensitive Step 1 registration inputs in session across validation redirects."""
    session["reg_draft"] = {
        "first_name": first_name,
        "middle_name": middle_name or "",
        "last_name": last_name,
        "email": email,
        "username": username,
        "role": role,
    }


def _register_failed_face_attempt(reason_detail: str, user_message: str) -> None:
    """Increments the server-side failed Face ID counter and enforces 3-minute lockout."""
    client_ip = _get_client_ip()
    is_locked, remaining = _RATE_LIMITER.record_failure(
        f"face:{client_ip}",
        MAX_FACE_ATTEMPTS,
        FACE_LOCKOUT_SECONDS,
    )

    if is_locked:
        _log_audit(
            "Face Login Lockout",
            entity_type="biometrics",
            details=f"3 failed Face ID attempts ({reason_detail}). Locked for {FACE_LOCKOUT_SECONDS}s.",
        )
        flash(
            "Face ID is temporarily locked after 3 failed attempts. "
            "Please sign in with your password or wait 3 minutes.",
            "error",
        )
    else:
        attempt_num = MAX_FACE_ATTEMPTS - remaining
        _log_audit(
            "Face Login Failed",
            entity_type="biometrics",
            details=f"{reason_detail} (Attempt {attempt_num}/{MAX_FACE_ATTEMPTS})",
        )
        suffix = "attempt" if remaining == 1 else "attempts"
        flash(f"{user_message} ({remaining} {suffix} left)", "error")


def _password_fingerprint(password_hash) -> str:
    """Derives a short fingerprint from the current password hash to make reset links single-use."""
    if not password_hash:
        return "no-password"
    return str(password_hash)[-16:]


# ==============================================================================
# SERVER-SIGNED LIVENESS CHALLENGE API
# ==============================================================================

@bp.route("/api/auth/liveness-challenge", methods=["GET"])
def liveness_challenge():
    """Issues a fresh server-signed random liveness challenge for Face Login or Sign Up."""
    mode = request.args.get("mode", "login").strip().lower()
    if mode not in ("login", "register"):
        return jsonify({"success": False, "error": "Invalid challenge mode."}), 400

    if mode == "login":
        wait_secs = _RATE_LIMITER.get_remaining_lockout(f"face:{_get_client_ip()}")
        if wait_secs > 0:
            return (
                jsonify(
                    {
                        "success": False,
                        "locked": True,
                        "error": f"Face ID is temporarily locked. Try again in {_format_wait_time(wait_secs)}.",
                    }
                ),
                429,
            )

    challenge = _issue_liveness_challenge(mode)
    return jsonify({"success": True, **challenge}), 200


# ==============================================================================
# SIGN UP (REGISTRATION, 3-ANGLE LIVENESS & VALID ID VERIFICATION)
# ==============================================================================

@bp.route("/register", methods=["GET", "POST"])
def register():
    with get_db_cursor() as cursor:
        cursor.execute(
            "SELECT setting_value FROM system_settings WHERE setting_key = 'registration_open'"
        )
        res = cursor.fetchone()
        is_open = res["setting_value"] == "true" if res else False

    if not is_open and request.method == "GET":
        flash("Sign up is currently closed. Please contact the shop owner.", "error")
        return redirect(url_for("auth.login"))

    if request.method == "GET" and request.args.get("from_google") != "1":
        for key in _GOOGLE_SESSION_KEYS:
            session.pop(key, None)

    is_google_flow = "google_email" in session

    if request.method == "POST":
        if not is_open:
            flash("Sign up is currently closed.", "error")
            return redirect(url_for("auth.login"))

        first_name = request.form.get("first_name", "").strip()
        middle_name = request.form.get("middle_name", "").strip() or None
        last_name = request.form.get("last_name", "").strip()
        username = request.form.get("username", "").strip()
        requested_role = request.form.get("role", "Staff").strip()
        if requested_role not in ("Owner", "Staff"):
            requested_role = "Staff"

        # Password and confirmation are mandatory for both local and Google-assisted sign-ups
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        if is_google_flow:
            email = session["google_email"].strip().lower()
            google_id = session.get("google_id")
            google_picture = _sanitize_google_picture_url(session.get("google_picture"))
            auth_provider = "google"
            email_verified = True
        else:
            email = request.form.get("email", "").strip().lower()
            google_id = None
            google_picture = None
            auth_provider = "local"
            email_verified = False

        _save_register_draft(first_name, middle_name, last_name, email, username, requested_role)
        redirect_target = url_for("auth.register", from_google="1" if is_google_flow else None)

        # 1. Account Detail, Schema Bound & Password Validation
        if not (first_name and last_name and username):
            flash("Please fill in your first name, last name, and username.", "error")
            return redirect(redirect_target)

        if len(first_name) > 100 or len(last_name) > 100 or (middle_name and len(middle_name) > 100):
            flash("Name fields must not exceed 100 characters.", "error")
            return redirect(redirect_target)

        if not email or len(email) > 150 or not EMAIL_REGEX.match(email):
            flash("Please enter a valid email address.", "error")
            return redirect(redirect_target)

        if not USERNAME_REGEX.match(username):
            flash(
                "Username must be 3 to 50 characters and use only letters, numbers, dots, hyphens, or underscores.",
                "error",
            )
            return redirect(redirect_target)

        if not password or len(password) < 8:
            flash("Password must be at least 8 characters long.", "error")
            return redirect(redirect_target)

        if password != confirm_password:
            flash("Passwords do not match. Please re-enter your confirmation password.", "error")
            return redirect(redirect_target)

        # 2. Server-Signed Liveness Token & Biometric Input Validation
        liveness_token = request.form.get("liveness_token", "").strip()
        token_ok, token_err = _verify_liveness_token(liveness_token, expected_mode="register")
        if not token_ok:
            _log_audit("Registration Failed", entity_type="biometrics", details=token_err)
            flash(token_err, "error")
            return redirect(redirect_target)

        front_b64 = request.form.get("face_image_front")
        right_b64 = request.form.get("face_image_right")
        left_b64 = request.form.get("face_image_left")
        id_file = request.files.get("id_image")

        if not (front_b64 and right_b64 and left_b64):
            flash("Please finish all 3 face scan steps before submitting.", "error")
            return redirect(redirect_target)

        if not id_file or not id_file.filename:
            flash("Please upload a clear photo of the front of your valid ID.", "error")
            return redirect(redirect_target)

        file_ext = os.path.splitext(id_file.filename)[1].lower()
        if file_ext not in ALLOWED_ID_EXTENSIONS:
            flash("Unsupported ID format. Please upload a JPG or PNG image.", "error")
            return redirect(redirect_target)

        img_front = base64_to_image(front_b64)
        img_right = base64_to_image(right_b64)
        img_left = base64_to_image(left_b64)

        if img_front is None or img_right is None or img_left is None:
            flash("We couldn't read your camera scan. Please scan your face again.", "error")
            return redirect(redirect_target)

        # 3. Multi-Angle Motion & 3D Head-Pose Liveness Verification
        motion_ok = check_liveness(img_front, img_right, threshold=1200) and check_liveness(
            img_front, img_left, threshold=1200
        )
        if not motion_ok:
            del img_front, img_right, img_left
            _log_audit(
                "Registration Failed",
                entity_type="biometrics",
                details=f"Spoofing suspected (insufficient multi-angle motion) for username: {username}",
            )
            flash("Face scan failed liveness check. Please turn your head clearly as instructed.", "error")
            return redirect(redirect_target)

        front_res = analyze_face(img_front, is_id_card=False)
        right_res = analyze_face(img_right, is_id_card=False)
        left_res = analyze_face(img_left, is_id_card=False)
        del img_front, img_right, img_left

        for label, result in (("frontal", front_res), ("right-turn", right_res), ("left-turn", left_res)):
            if not result.ok:
                _log_audit(
                    "Registration Failed",
                    entity_type="biometrics",
                    details=f"Quality gate failed on {label} frame ({result.error_code}) for {username}",
                )
                flash(result.error_message or "Face scan quality check failed. Please try again.", "error")
                return redirect(redirect_target)

        if not verify_three_angle_geometry(front_res, left_res, right_res):
            _log_audit(
                "Registration Failed",
                entity_type="biometrics",
                details=(
                    f"3D head-pose geometry failed "
                    f"(L={left_res.yaw_ratio:.3f}, F={front_res.yaw_ratio:.3f}, R={right_res.yaw_ratio:.3f})"
                ),
            )
            flash(
                "Could not verify genuine left and right head turns. Please follow the on-screen directions clearly.",
                "error",
            )
            return redirect(redirect_target)

        sim_front_right = cosine_similarity(front_res.encoding, right_res.encoding)
        sim_front_left = cosine_similarity(front_res.encoding, left_res.encoding)
        if sim_front_right < ANGLE_MATCH_SIMILARITY or sim_front_left < ANGLE_MATCH_SIMILARITY:
            _log_audit(
                "Registration Failed",
                entity_type="biometrics",
                details=f"Face identity mismatch across 3 angles (R={sim_front_right:.3f}, L={sim_front_left:.3f})",
            )
            flash("Face inconsistency detected across scan steps. Ensure only you are in front of the camera.", "error")
            return redirect(redirect_target)

        # 4. Valid ID Decoding, Sharpness Gating, and SFace Identity Match
        id_raw_bytes = id_file.read()
        id_img = decode_image_bytes(id_raw_bytes)
        if id_img is None:
            flash("We couldn't open the ID image. Please upload a valid, non-corrupted JPG or PNG file.", "error")
            return redirect(redirect_target)

        id_res = analyze_face(id_img, is_id_card=True)
        if not id_res.ok:
            del id_img
            _log_audit(
                "Registration Failed",
                entity_type="biometrics",
                details=f"ID face analysis failed ({id_res.error_code}) for username: {username}",
            )
            flash(id_res.error_message or "Could not verify the portrait on your Valid ID.", "error")
            return redirect(redirect_target)

        id_similarity = cosine_similarity(front_res.encoding, id_res.encoding)
        if id_similarity < ID_MATCH_SIMILARITY:
            del id_img
            _log_audit(
                "Registration Failed",
                entity_type="biometrics",
                details=f"ID mismatch for username: {username} (cosine={id_similarity:.3f})",
            )
            flash(
                "The face on your Valid ID does not match your live camera scan. Please use your own clear ID.",
                "error",
            )
            return redirect(redirect_target)

        # 5. Anti-Duplicate Biometric Check (Compares Both Live Face & ID Portrait Against All Accounts)
        with get_db_cursor() as cursor:
            cursor.execute("SELECT user_id, face_encoding FROM users WHERE face_encoding IS NOT NULL")
            existing_users = cursor.fetchall()

        for eu in existing_users:
            stored_enc = decrypt_encoding(eu["face_encoding"])
            if not is_sface_encoding(stored_enc):
                continue

            live_dup_sim = cosine_similarity(stored_enc, front_res.encoding)
            id_dup_sim = cosine_similarity(stored_enc, id_res.encoding)
            if live_dup_sim >= DUPLICATE_FACE_SIMILARITY or id_dup_sim >= DUPLICATE_FACE_SIMILARITY:
                del id_img
                _log_audit(
                    "Registration Failed",
                    entity_type="biometrics",
                    details=(
                        f"Duplicate face/ID blocked against user_id={eu['user_id']} "
                        f"(live={live_dup_sim:.3f}, id={id_dup_sim:.3f})"
                    ),
                )
                flash(
                    "This face or Valid ID is already linked to an existing account. Please sign in instead.",
                    "error",
                )
                return redirect(redirect_target)

        # 6. Encrypt Biometric Template & Save EXIF-Stripped Sanitized ID Image
        try:
            encrypted_face = encrypt_encoding(front_res.encoding)
        except Exception as exc:
            del id_img
            logger.error("[BIOMETRICS] Encryption error during registration: %s", exc)
            flash("An error occurred while securing your biometric scan. Please try again.", "error")
            return redirect(redirect_target)

        unique_filename = f"{uuid.uuid4().hex}{file_ext}"
        upload_dir = os.path.join(current_app.root_path, "..", "instance", "uploads", "ids")
        os.makedirs(upload_dir, exist_ok=True)
        file_path = os.path.join(upload_dir, unique_filename)

        saved_ok = sanitize_and_save_image(id_img, file_path, ext=file_ext)
        del id_img
        if not saved_ok:
            flash("Failed to save your Valid ID photo securely. Please try again.", "error")
            return redirect(redirect_target)

        db_id_path = f"uploads/ids/{unique_filename}"
        hashed_password = generate_password_hash(password)

        # 7. Role & Approval Policy (First user becomes active Main Owner; all others await Owner approval)
        try:
            with get_db_cursor(commit=True) as cursor:
                cursor.execute("SELECT COUNT(*) AS cnt FROM users")
                user_count = cursor.fetchone()["cnt"]

                if user_count == 0:
                    final_role, is_active = "Owner", True
                else:
                    final_role, is_active = requested_role, False

                cursor.execute(
                    """
                    INSERT INTO users
                    (
                        first_name, middle_name, last_name, email, username, password, role,
                        auth_provider, google_id, email_verified, email_verified_at,
                        face_encoding, id_image_path, is_active
                    )
                    VALUES (
                        %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                        CASE WHEN %s THEN NOW() ELSE NULL END, %s, %s, %s
                    )
                    """,
                    (
                        first_name,
                        middle_name,
                        last_name,
                        email,
                        username,
                        hashed_password,
                        final_role,
                        auth_provider,
                        google_id,
                        email_verified,
                        email_verified,
                        encrypted_face,
                        db_id_path,
                        is_active,
                    ),
                )
                new_user_id = cursor.lastrowid

            # Save Google profile photo if registration started via Google OAuth
            if google_picture:
                _save_user_google_avatar(new_user_id, google_picture)

            session.pop("reg_draft", None)
            if is_google_flow:
                for key in _GOOGLE_SESSION_KEYS:
                    session.pop(key, None)

            _log_audit(
                "Registration Success",
                entity_type="biometrics",
                status="success",
                details=(
                    f"User '{username}' registered as {final_role} "
                    f"(active={is_active}, id_sim={id_similarity:.3f})."
                ),
                user_id=new_user_id,
            )

            if is_active:
                flash(f"Account created! You can now sign in as {final_role}.", "success")
            else:
                flash(
                    "Account submitted! Please wait for the shop Owner to review your ID and approve your account.",
                    "success",
                )
            return redirect(url_for("auth.login"))

        except mysql.connector.Error as exc:
            if os.path.exists(file_path):
                try:
                    os.remove(file_path)
                except OSError:
                    pass

            if exc.errno == 1062:
                flash("That username or email is already registered. Please choose another one.", "error")
            else:
                logger.error("[AUTH DB ERROR] Registration insert failed: %s", exc)
                flash("Something went wrong on our end. Please try again.", "error")
            return redirect(redirect_target)

    # GET: Pre-populate from Google OAuth or recent validation draft
    draft = session.pop("reg_draft", {})
    prefill = {
        "is_google": is_google_flow,
        "first_name": session.get("google_fname") or draft.get("first_name", ""),
        "middle_name": session.get("google_mname") or draft.get("middle_name", ""),
        "last_name": session.get("google_lname") or draft.get("last_name", ""),
        "email": session.get("google_email") or draft.get("email", ""),
        "username": session.get("google_uname") or draft.get("username", ""),
        "role": draft.get("role", ""),
    }
    return render_template("auth/register.html", prefill=prefill)


# ==============================================================================
# SIGN IN (UNIFIED USERNAME/EMAIL + PASSWORD & OFFLINE FACE ID)
# ==============================================================================

@bp.route("/login", methods=["GET", "POST"])
def login():
    client_ip = _get_client_ip()

    if request.method == "POST":
        face_img_1 = request.form.get("face_image_login_1")
        face_img_2 = request.form.get("face_image_login_2")

        # --- 1. FACE ID SIGN IN ---
        if face_img_1 or face_img_2:
            wait_secs = _RATE_LIMITER.get_remaining_lockout(f"face:{client_ip}")
            if wait_secs > 0:
                flash(
                    f"Face ID is locked due to 3 failed attempts. Try again in {_format_wait_time(wait_secs)} or use your password.",
                    "error",
                )
                return redirect(url_for("auth.login"))

            liveness_token = request.form.get("liveness_token", "").strip()
            token_ok, token_err = _verify_liveness_token(liveness_token, expected_mode="login")
            if not token_ok:
                _register_failed_face_attempt(token_err, token_err)
                return redirect(url_for("auth.login"))

            if not (face_img_1 and face_img_2):
                _register_failed_face_attempt(
                    "Incomplete biometric frames submitted",
                    "Incomplete face scan received. Please complete both steps.",
                )
                return redirect(url_for("auth.login"))

            img_turn = base64_to_image(face_img_1)
            img_front = base64_to_image(face_img_2)

            if img_turn is None or img_front is None:
                _register_failed_face_attempt(
                    "Corrupted Base64 webcam payload",
                    "We couldn't read the camera scan. Please try again.",
                )
                return redirect(url_for("auth.login"))

            if not check_liveness(img_turn, img_front, threshold=1200):
                del img_turn, img_front
                _register_failed_face_attempt(
                    "Static photo or insufficient frame motion",
                    "Face scan failed liveness check. Please turn your head and blink when prompted.",
                )
                return redirect(url_for("auth.login"))

            turn_res = analyze_face(img_turn, is_id_card=False)
            front_res = analyze_face(img_front, is_id_card=False)
            del img_turn, img_front

            if not front_res.ok:
                _register_failed_face_attempt(
                    f"Frontal quality gate failed ({front_res.error_code})",
                    front_res.error_message or "We couldn't see your face clearly. Try again in good lighting.",
                )
                return redirect(url_for("auth.login"))

            if not turn_res.ok:
                _register_failed_face_attempt(
                    f"Head-turn quality gate failed ({turn_res.error_code})",
                    turn_res.error_message or "Head-turn frame was unclear. Please keep your face inside the oval.",
                )
                return redirect(url_for("auth.login"))

            if not verify_head_turn_liveness(turn_res, front_res):
                _register_failed_face_attempt(
                    f"3D yaw liveness failed (turn={turn_res.yaw_ratio:.3f}, front={front_res.yaw_ratio:.3f})",
                    "Head movement could not be verified. Please turn your head clearly, then look straight.",
                )
                return redirect(url_for("auth.login"))

            turn_similarity = cosine_similarity(turn_res.encoding, front_res.encoding)
            if turn_similarity < ANGLE_MATCH_SIMILARITY:
                _register_failed_face_attempt(
                    f"Frame swap detected between Step 1 and Step 2 (cosine={turn_similarity:.3f})",
                    "Face scan interrupted. Keep only your face steady inside the frame.",
                )
                return redirect(url_for("auth.login"))

            with get_db_cursor() as cursor:
                cursor.execute(
                    """
                    SELECT
                        user_id, first_name, last_name, role,
                        auth_provider, google_id, face_encoding, is_active
                    FROM users
                    WHERE face_encoding IS NOT NULL AND is_active = TRUE
                    """
                )
                active_users = cursor.fetchall()

            best_match_user = None
            highest_similarity = -1.0

            for user in active_users:
                stored_enc = decrypt_encoding(user["face_encoding"])
                if not is_sface_encoding(stored_enc):
                    continue

                sim = cosine_similarity(stored_enc, front_res.encoding)
                if sim >= LOGIN_MATCH_SIMILARITY and sim > highest_similarity:
                    highest_similarity = sim
                    best_match_user = user

            if best_match_user is not None:
                _start_session(best_match_user)
                _record_login(best_match_user["user_id"])
                _log_audit(
                    "Face Login Success",
                    entity_type="biometrics",
                    status="success",
                    details=(
                        f"User ID {best_match_user['user_id']} authenticated via Face ID "
                        f"(cosine={highest_similarity:.3f})."
                    ),
                    user_id=best_match_user["user_id"],
                )
                flash(f"Welcome back, {best_match_user['first_name']}!", "success")
                return redirect(url_for("dashboard.index"))

            _register_failed_face_attempt(
                "Unrecognized face or unauthorized user",
                "Face not recognized. Please try again in good lighting or sign in with your password.",
            )
            return redirect(url_for("auth.login"))

        # --- 2. UNIFIED USERNAME OR EMAIL + PASSWORD SIGN IN ---
        identifier = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        if not identifier or not password:
            flash("Please enter both your username/email and password.", "error")
            return redirect(url_for("auth.login"))

        pwd_key = f"pwd:{client_ip}"
        wait_secs = _RATE_LIMITER.get_remaining_lockout(pwd_key)
        if wait_secs > 0:
            flash(
                f"Too many failed sign-in attempts. Please wait {_format_wait_time(wait_secs)} before trying again.",
                "error",
            )
            return redirect(url_for("auth.login"))

        with get_db_cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    user_id, first_name, last_name, username, email,
                    password, role, auth_provider, google_id, is_active
                FROM users
                WHERE username = %s OR LOWER(email) = LOWER(%s)
                LIMIT 1
                """,
                (identifier, identifier),
            )
            user = cursor.fetchone()

        if user and user["password"] and check_password_hash(user["password"], password):
            if not user["is_active"]:
                _log_audit(
                    "Login Blocked (Inactive)",
                    entity_type="auth",
                    details=f"Inactive or pending account attempted login: {identifier}",
                    user_id=user["user_id"],
                )
                flash("Your account is deactivated or still awaiting Owner approval.", "error")
                return redirect(url_for("auth.login"))

            _start_session(user)
            _record_login(user["user_id"])
            _log_audit(
                "Password Login Success",
                entity_type="auth",
                status="success",
                details=f"User '{user['username']}' signed in via credentials.",
                user_id=user["user_id"],
            )
            flash(f"Welcome back, {user['first_name']}!", "success")
            return redirect(url_for("dashboard.index"))

        is_locked, remaining = _RATE_LIMITER.record_failure(
            pwd_key,
            MAX_PASSWORD_ATTEMPTS,
            PASSWORD_LOCKOUT_SECONDS,
        )
        if is_locked:
            _log_audit(
                "Password Login Lockout",
                entity_type="auth",
                details=f"3 failed password attempts for identifier: {identifier}",
                user_id=user["user_id"] if user else None,
            )
            flash(
                f"Too many failed attempts! Sign in is locked for {PASSWORD_LOCKOUT_SECONDS} seconds.",
                "error",
            )
        else:
            attempt_num = MAX_PASSWORD_ATTEMPTS - remaining
            _log_audit(
                "Password Login Failed",
                entity_type="auth",
                details=f"Invalid credentials for identifier: {identifier} ({attempt_num}/{MAX_PASSWORD_ATTEMPTS})",
                user_id=user["user_id"] if user else None,
            )
            suffix = "attempt" if remaining == 1 else "attempts"
            flash(f"Incorrect username/email or password. ({remaining} {suffix} left)", "error")

        return redirect(url_for("auth.login"))

    face_wait = _RATE_LIMITER.get_remaining_lockout(f"face:{client_ip}")
    return render_template(
        "auth/login.html",
        face_locked=face_wait > 0,
        face_lockout_remaining=face_wait,
    )


@bp.route("/logout")
def logout():
    user_id = session.get("user_id")
    if user_id:
        _log_audit(
            "User Logout",
            entity_type="auth",
            status="success",
            details="Session terminated.",
            user_id=user_id,
        )
    session.clear()
    flash("You have signed out.", "success")
    return redirect(url_for("auth.login"))


# ==============================================================================
# GOOGLE OAUTH 2.0 (OFFLINE-SAFE WITH VERIFIED EMAIL, GOOGLE_ID & PHOTO SYNC)
# ==============================================================================

@bp.route("/login/google")
def google_login():
    if not current_app.config.get("GOOGLE_OAUTH_ENABLED"):
        flash(
            "Google Sign-In is not configured on this server. Please use your credentials or Face ID.",
            "error",
        )
        return redirect(url_for("auth.login"))

    try:
        redirect_uri = url_for("auth.google_callback", _external=True)
        return oauth.google.authorize_redirect(redirect_uri)
    except Exception as exc:
        logger.warning("[AUTH] Google OAuth redirect failed (possibly offline): %s", exc)
        flash(
            "Google Sign-In is currently unavailable (no internet connection). "
            "Please sign in using your username/email or Face ID.",
            "error",
        )
        return redirect(url_for("auth.login"))


@bp.route("/login/google/callback")
def google_callback():
    if not current_app.config.get("GOOGLE_OAUTH_ENABLED"):
        flash("Google Sign-In is disabled.", "error")
        return redirect(url_for("auth.login"))

    try:
        token = oauth.google.authorize_access_token()
    except Exception as exc:
        logger.warning("[AUTH] Google OAuth callback failed: %s", exc)
        flash("Google sign-in was canceled or could not reach Google servers.", "error")
        return redirect(url_for("auth.login"))

    user_info = token.get("userinfo") if isinstance(token, dict) else None
    if not user_info:
        flash("We couldn't retrieve your profile details from Google.", "error")
        return redirect(url_for("auth.login"))

    email = (user_info.get("email") or "").strip().lower()
    google_id = (user_info.get("sub") or "").strip()
    is_email_verified = bool(user_info.get("email_verified"))
    picture_url = _sanitize_google_picture_url(user_info.get("picture"))

    if not email or not google_id or not is_email_verified:
        _log_audit(
            "Google OAuth Rejected",
            entity_type="auth",
            details=f"Unverified/incomplete Google profile for {email}",
        )
        flash("Your Google email address must be verified to sign in.", "error")
        return redirect(url_for("auth.login"))

    raw_given = user_info.get("given_name", "")
    raw_family = user_info.get("family_name", "")
    first_name, middle_name, last_name = _split_google_name(raw_given, raw_family)

    with get_db_cursor() as cursor:
        cursor.execute(
            """
            SELECT
                user_id, first_name, last_name, username, email,
                role, auth_provider, google_id, is_active
            FROM users
            WHERE google_id = %s OR LOWER(email) = LOWER(%s)
            LIMIT 1
            """,
            (google_id, email),
        )
        existing = cursor.fetchone()

    if existing:
        if not existing["is_active"]:
            _log_audit(
                "Google Login Blocked (Inactive)",
                entity_type="auth",
                details=f"Inactive account attempted Google sign-in: {email}",
                user_id=existing["user_id"],
            )
            flash("Your account is deactivated or waiting for Owner approval.", "error")
            return redirect(url_for("auth.login"))

        # Bind google_id to an existing verified local account on first Google login
        if not existing.get("google_id"):
            try:
                with get_db_cursor(commit=True) as cursor:
                    cursor.execute(
                        """
                        UPDATE users
                        SET google_id = %s, email_verified = TRUE,
                            email_verified_at = COALESCE(email_verified_at, NOW())
                        WHERE user_id = %s
                        """,
                        (google_id, existing["user_id"]),
                    )
                existing["google_id"] = google_id
            except mysql.connector.Error as exc:
                logger.warning("[AUTH] Could not bind google_id for user_id=%s: %s", existing["user_id"], exc)

        # Persist and refresh the user's latest Google profile picture
        if picture_url:
            _save_user_google_avatar(existing["user_id"], picture_url)

        _start_session(existing, avatar_url=picture_url)
        _record_login(existing["user_id"])
        _log_audit(
            "Google Login Success",
            entity_type="auth",
            status="success",
            details=f"User '{existing['username']}' authenticated via Google OAuth 2.0.",
            user_id=existing["user_id"],
        )
        flash(f"Welcome back, {existing['first_name']}!", "success")
        return redirect(url_for("dashboard.index"))

    # New Google user: autofill Step 1 details and proceed to mandatory password, face & ID registration
    suggested_uname = re.sub(r"[^a-zA-Z0-9_]", "", email.split("@")[0])[:25]
    session["google_email"] = email
    session["google_fname"] = first_name
    session["google_mname"] = middle_name
    session["google_lname"] = last_name
    session["google_uname"] = suggested_uname
    session["google_id"] = google_id
    if picture_url:
        session["google_picture"] = picture_url

    flash("Google email verified! Please set a password and complete your face & ID scan.", "success")
    return redirect(url_for("auth.register", from_google="1"))


# ==============================================================================
# PASSWORD RECOVERY (SINGLE-USE FINGERPRINTED RESET TOKENS)
# ==============================================================================

@bp.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        if not email or not EMAIL_REGEX.match(email):
            flash("Please enter a valid email address.", "error")
            return redirect(url_for("auth.forgot_password"))

        with get_db_cursor() as cursor:
            cursor.execute(
                "SELECT user_id, first_name, password FROM users WHERE LOWER(email) = LOWER(%s) AND is_active = TRUE LIMIT 1",
                (email,),
            )
            user = cursor.fetchone()

        if user:
            if not (current_app.config.get("MAIL_USERNAME") and current_app.config.get("MAIL_PASSWORD")):
                logger.warning("[MAIL] SMTP credentials not configured; skipped password reset email.")
            else:
                token_payload = {
                    "uid": user["user_id"],
                    "email": email,
                    "fp": _password_fingerprint(user["password"]),
                }
                token = _get_serializer().dumps(token_payload, salt="password-reset-salt")
                reset_url = url_for("auth.reset_password", token=token, _external=True)
                try:
                    msg = Message("WashWise - Password Reset", recipients=[email])
                    msg.body = (
                        f"Hello {user['first_name']},\n\n"
                        f"Click the link below to reset your WashWise password:\n{reset_url}\n\n"
                        "This single-use link expires in 15 minutes. If you did not request this, please ignore this email."
                    )
                    mail.send(msg)
                    _log_audit(
                        "Password Reset Requested",
                        entity_type="auth",
                        status="success",
                        details=f"Reset email dispatched to {email}.",
                        user_id=user["user_id"],
                    )
                except Exception as exc:
                    logger.error("[SMTP ERROR] Failed to send password reset email: %s", exc)

        # Generic confirmation prevents account email enumeration
        flash("If that email is registered and active, we've sent a password reset link.", "success")
        return redirect(url_for("auth.login"))

    return render_template("auth/forgot_password.html")


@bp.route("/reset-password/<token>", methods=["GET", "POST"])
def reset_password(token):
    try:
        payload = _get_serializer().loads(token, salt="password-reset-salt", max_age=900)
        if not isinstance(payload, dict) or "uid" not in payload or "fp" not in payload:
            raise BadSignature("Malformed reset payload")
    except Exception:
        flash("This reset link is invalid or has expired. Please request a new one.", "error")
        return redirect(url_for("auth.forgot_password"))

    with get_db_cursor() as cursor:
        cursor.execute(
            "SELECT user_id, email, password, is_active FROM users WHERE user_id = %s LIMIT 1",
            (payload["uid"],),
        )
        user = cursor.fetchone()

    # Invalidate token immediately if account is inactive or password has already changed
    if (
        not user
        or not user["is_active"]
        or _password_fingerprint(user["password"]) != payload["fp"]
    ):
        flash("This reset link has already been used or is no longer valid.", "error")
        return redirect(url_for("auth.forgot_password"))

    if request.method == "POST":
        new_password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password")

        if len(new_password) < 8:
            flash("Your new password must be at least 8 characters long.", "error")
            return redirect(url_for("auth.reset_password", token=token))

        if confirm_password is not None and new_password != confirm_password:
            flash("Passwords do not match. Please re-enter your confirmation password.", "error")
            return redirect(url_for("auth.reset_password", token=token))

        hashed = generate_password_hash(new_password)
        try:
            with get_db_cursor(commit=True) as cursor:
                cursor.execute(
                    """
                    UPDATE users
                    SET password = %s
                    WHERE user_id = %s AND password = %s
                    """,
                    (hashed, user["user_id"], user["password"]),
                )
                if cursor.rowcount != 1:
                    flash(
                        "This reset link has already been used or is no longer valid.",
                        "error",
                    )
                    return redirect(url_for("auth.forgot_password"))
            _log_audit(
                "Password Reset Completed",
                entity_type="auth",
                status="success",
                details="Password updated via single-use reset link.",
                user_id=user["user_id"],
            )
            flash("Your password has been updated! You can now sign in.", "success")
            return redirect(url_for("auth.login"))
        except Exception as exc:
            logger.error("[AUTH DB ERROR] Password update failed: %s", exc)
            flash("We couldn't update your password right now. Please try again.", "error")

    return render_template("auth/reset_password.html")