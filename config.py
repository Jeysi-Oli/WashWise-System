"""
MODULE: config.py
DESCRIPTION: Central configuration loaded securely from environment variables.
             Acts as the single source of truth for Flask, MySQL, Biometrics,
             and third-party integrations (PhilSMS, Xendit, Mail, OAuth).
"""

import logging
import os
import secrets
from datetime import timedelta

from cryptography.fernet import Fernet
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)


def _get_bool_env(key: str, default: bool = False) -> bool:
    """Safely parses a boolean environment variable (handles empty strings)."""
    val = os.environ.get(key)
    if val is None or val.strip() == "":
        return default
    return val.strip().lower() in ("true", "1", "yes", "on")


def _get_int_env(key: str, default: int) -> int:
    """Safely parses an integer environment variable without crashing on blanks."""
    val = os.environ.get(key)
    if val is None or val.strip() == "":
        return default
    try:
        return int(val.strip())
    except ValueError:
        logger.warning(
            "[CONFIG] Invalid integer for %s='%s'. Falling back to default: %d",
            key,
            val,
            default,
        )
        return default


def _load_secret_key(is_production: bool) -> tuple[str, bool]:
    """
    Loads SECRET_KEY from environment.
    - Production: Fails fast if missing or weak.
    - Development: Uses a random ephemeral key if missing (never a static string).
    Returns: (secret_key, is_ephemeral)
    """
    env_key = os.environ.get("SECRET_KEY", "").strip()
    if env_key and len(env_key) >= 16:
        return env_key, False

    if is_production:
        raise RuntimeError(
            "CRITICAL: SECRET_KEY must be set in .env (min 16 chars) for production."
        )

    # Cryptographically secure fallback for local dev only (sessions reset on restart)
    return secrets.token_hex(32), True


class Config:
    """Base configuration shared across all WashWise modules."""

    # --- Environment Mode (supports APP_ENV and legacy FLASK_ENV) ---
    APP_ENV = (
        os.environ.get("APP_ENV")
        or os.environ.get("FLASK_ENV")
        or "development"
    ).strip().lower()
    IS_PRODUCTION = APP_ENV == "production"
    DEBUG = _get_bool_env("FLASK_DEBUG", default=not IS_PRODUCTION)

    # --- Flask Core & Upload DoS Protection ---
    SECRET_KEY, _IS_EPHEMERAL_SECRET = _load_secret_key(IS_PRODUCTION)
    # 16 MB cap: safely fits 3 Base64 webcam frames + Valid ID upload, blocks memory DoS
    MAX_CONTENT_LENGTH = _get_int_env("MAX_CONTENT_LENGTH_MB", 16) * 1024 * 1024

    # --- Database (MySQL) ---
    DB_HOST = os.environ.get("DB_HOST", "localhost").strip() or "localhost"
    DB_PORT = _get_int_env("DB_PORT", 3306)
    DB_USER = os.environ.get("DB_USER", "root").strip() or "root"
    DB_PASSWORD = os.environ.get("DB_PASSWORD", "")
    DB_NAME = os.environ.get("DB_NAME", "washwise_db").strip() or "washwise_db"
    DB_POOL_SIZE = _get_int_env("DB_POOL_SIZE", 10)

    # --- Biometric Encryption (Offline Fernet) ---
    FERNET_KEY = os.environ.get("FERNET_KEY", "").strip()

    # --- Google OAuth 2.0 (Optional — safely disabled if blank/offline) ---
    GOOGLE_CLIENT_ID = os.environ.get("GOOGLE_CLIENT_ID", "").strip()
    GOOGLE_CLIENT_SECRET = os.environ.get("GOOGLE_CLIENT_SECRET", "").strip()

    # --- External Business APIs ---
    # Primary SMS Provider: PhilSMS API v3
    PHILSMS_API_TOKEN = os.environ.get("PHILSMS_API_TOKEN", "").strip()
    PHILSMS_SENDER_ID = (
        os.environ.get("PHILSMS_SENDER_ID", "PhilSMS").strip() or "PhilSMS"
    )
    PHILSMS_API_URL = (
        os.environ.get(
            "PHILSMS_API_URL", "https://app.philsms.com/api/v3/sms/send"
        ).strip()
        or "https://app.philsms.com/api/v3/sms/send"
    )
    # Legacy fallback kept defined for backwards compatibility
    PHILSMS_API_TOKEN = os.environ.get("PHILSMS_API_TOKEN", "").strip()
    XENDIT_SECRET_KEY = os.environ.get("XENDIT_SECRET_KEY", "").strip()

    # --- Mail (Flask-Mail) ---
    MAIL_SERVER = (
        os.environ.get("MAIL_SERVER", "smtp.gmail.com").strip() or "smtp.gmail.com"
    )
    MAIL_PORT = _get_int_env("MAIL_PORT", 587)
    MAIL_USE_TLS = _get_bool_env("MAIL_USE_TLS", default=True)
    MAIL_USERNAME = os.environ.get("MAIL_USERNAME", "").strip()
    MAIL_PASSWORD = os.environ.get("MAIL_PASSWORD", "").strip()
    MAIL_DEFAULT_SENDER = (
        os.environ.get("MAIL_DEFAULT_SENDER", "").strip()
        or MAIL_USERNAME
        or "noreply@washwise.local"
    )

    # --- Session & Cookie Security ---
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = _get_bool_env(
        "SESSION_COOKIE_SECURE", default=IS_PRODUCTION
    )
    PERMANENT_SESSION_LIFETIME = timedelta(
        seconds=_get_int_env("SESSION_LIFETIME_SECONDS", 3600)
    )

    @classmethod
    def validate(cls) -> None:
        """
        Validates critical startup secrets before the Flask server accepts traffic.
        Called inside create_app() to prevent mid-demo crashes.
        """
        if cls._IS_EPHEMERAL_SECRET:
            logger.warning(
                "[SECURITY] SECRET_KEY is missing or too short in .env. "
                "Using a temporary random key (user sessions will reset on restart)."
            )

        # Verify FERNET_KEY format upfront so biometric enrollment/login never crashes mid-demo
        if not cls.FERNET_KEY:
            raise RuntimeError(
                "CRITICAL: FERNET_KEY is missing in .env. "
                "Generate one via: python -c \"from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())\""
            )
        try:
            Fernet(cls.FERNET_KEY.encode("utf-8"))
        except (ValueError, TypeError) as exc:
            raise RuntimeError(
                "CRITICAL: FERNET_KEY in .env is invalid. "
                "It must be a 32-byte url-safe base64-encoded key."
            ) from exc

        # Warn if optional cloud integrations are unconfigured (safe for offline demos)
        if not cls.PHILSMS_API_TOKEN:
            logger.warning(
                "[CONFIG] PHILSMS_API_TOKEN not set. SMS notifications will fail gracefully."
            )
        if not (cls.GOOGLE_CLIENT_ID and cls.GOOGLE_CLIENT_SECRET):
            logger.info(
                "[CONFIG] Google OAuth credentials not set. Google login will be skipped."
            )