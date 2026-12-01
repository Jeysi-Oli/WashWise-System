"""
MODULE: app/__init__.py
DESCRIPTION: WashWise Flask Application Factory.
             Binds extensions, validates startup secrets, enforces global CSRF
             and HTTP security headers, registers blueprints, and provides
             API-aware error handlers.
"""

import hmac
import logging
import secrets
from urllib.parse import urlparse

from authlib.integrations.flask_client import OAuth
from flask import (
    Flask,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_mail import Mail
from jinja2 import TemplateNotFound
from werkzeug.middleware.proxy_fix import ProxyFix

from config import Config

# Extension singletons — created once, bound to app inside create_app().
# Avoids circular imports and follows the standard Flask factory pattern.
oauth = OAuth()
mail = Mail()

logger = logging.getLogger(__name__)

# HTTP methods that mutate server/database state and require CSRF verification
_STATE_CHANGING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}

# Even while False, Same-Origin/Referer checks block cross-site requests immediately,
# and any submitted token is strictly verified.
_CSRF_STRICT_TOKEN = False


def _configure_logging(app: Flask) -> None:
    """Configures consistent, timestamped logging across all WashWise modules."""
    level = logging.DEBUG if app.config.get("DEBUG") else logging.INFO
    root_logger = logging.getLogger()

    if not root_logger.handlers:
        logging.basicConfig(
            level=level,
            format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
    else:
        root_logger.setLevel(level)


def get_csrf_token() -> str:
    """
    Returns the current session's cryptographic CSRF token, generating one
    lazily on first use. Exposed to all Jinja2 templates as {{ csrf_token() }}.
    """
    token = session.get("_csrf_token")
    if not token:
        token = secrets.token_hex(32)
        session["_csrf_token"] = token
    return token


def _is_same_origin(url_value: str, expected_host: str) -> bool:
    """Checks whether an Origin or Referer URL matches the current Flask host."""
    try:
        parsed = urlparse(url_value)
        return bool(parsed.netloc) and parsed.netloc.lower() == expected_host.lower()
    except ValueError:
        return False


def create_app(config_class=Config) -> Flask:
    """Builds, validates, and hardens the WashWise Flask application instance."""
    app = Flask(__name__)
    app.config.from_object(config_class)

    # Trust reverse-proxy headers (e.g., Render HTTPS) so OAuth redirect URIs
    # and Same-Origin CSRF checks use the public https:// domain cleanly.
    app.wsgi_app = ProxyFix(
        app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1
    )

    # --- 1. Configure Logging & Validate Startup Secrets ---
    _configure_logging(app)
    config_class.validate()

    # --- 2. Bind Extensions ---
    oauth.init_app(app)
    mail.init_app(app)

    # --- 3. Conditional Google OAuth 2.0 Registration (Offline-Safe) ---
    google_id = app.config.get("GOOGLE_CLIENT_ID", "")
    google_secret = app.config.get("GOOGLE_CLIENT_SECRET", "")
    if google_id and google_secret:
        oauth.register(
            name="google",
            client_id=google_id,
            client_secret=google_secret,
            server_metadata_url="https://accounts.google.com/.well-known/openid-configuration",
            client_kwargs={"scope": "openid email profile"},
        )
        app.config["GOOGLE_OAUTH_ENABLED"] = True
        logger.info("[AUTH] Google OAuth 2.0 provider registered.")
    else:
        app.config["GOOGLE_OAUTH_ENABLED"] = False
        logger.info("[AUTH] Google OAuth 2.0 disabled (missing credentials).")

    # --- 4. Expose CSRF Helper to All Jinja2 Templates ---
    @app.context_processor
    def inject_security_helpers():
        return {
            "csrf_token": get_csrf_token,
            "google_oauth_enabled": app.config.get("GOOGLE_OAUTH_ENABLED", False),
        }

    # Lazy import inside factory to guarantee zero circular imports
    from app.utils import _is_api_request

    # --- 5. Global CSRF Guard (Before Every State-Changing Request) ---
    @app.before_request
    def protect_csrf():
        if request.method not in _STATE_CHANGING_METHODS:
            return None

        # External payment webhooks (e.g., Xendit) use token/signature verification, not browser sessions
        if "/webhook" in request.path.lower():
            return None

        # Layer A: Strict Same-Origin verification via Origin / Referer headers
        origin = request.headers.get("Origin")
        referer = request.headers.get("Referer")

        if origin and not _is_same_origin(origin, request.host):
            logger.warning(
                "[SECURITY] Blocked cross-origin %s to %s (Origin=%s)",
                request.method,
                request.path,
                origin,
            )
            return _csrf_error_response(_is_api_request)

        if not origin and referer and not _is_same_origin(referer, request.host):
            logger.warning(
                "[SECURITY] Blocked cross-referer %s to %s (Referer=%s)",
                request.method,
                request.path,
                referer,
            )
            return _csrf_error_response(_is_api_request)

        # Layer B: Synchronizer Token verification (header or form field)
        submitted_token = (
            request.headers.get("X-CSRF-Token")
            or request.headers.get("X-CSRFToken")
            or request.form.get("csrf_token")
        )
        expected_token = session.get("_csrf_token")

        if submitted_token is not None:
            if not expected_token or not hmac.compare_digest(
                str(submitted_token), str(expected_token)
            ):
                logger.warning(
                    "[SECURITY] Invalid CSRF token on %s %s",
                    request.method,
                    request.path,
                )
                return _csrf_error_response(_is_api_request)
        elif _CSRF_STRICT_TOKEN:
            logger.warning(
                "[SECURITY] Missing CSRF token on %s %s",
                request.method,
                request.path,
            )
            return _csrf_error_response(_is_api_request)

        return None

    # --- 6. HTTP Security & Anti-Cache Headers (After Every Response) ---
    @app.after_request
    def apply_security_headers(response):
        # Prevent clickjacking and MIME-type sniffing
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault(
            "Referrer-Policy", "strict-origin-when-cross-origin"
        )
        # Allow local webcam for MediaPipe Face Mesh on self; block mic & geolocation
        response.headers.setdefault(
            "Permissions-Policy", "camera=(self), microphone=(), geolocation=()"
        )

        # Prevent Browser Back-Button from displaying cached Dashboard/POS pages after logout
        # Keep /static/ assets cacheable so local MediaPipe WASM/models load smoothly
        if not request.path.startswith("/static/"):
            response.headers["Cache-Control"] = (
                "no-store, no-cache, must-revalidate, max-age=0, private"
            )
            response.headers["Pragma"] = "no-cache"
            response.headers["Expires"] = "0"

        return response

    # --- 7. Register Blueprints ---
    from app.routes import init_app as init_routes

    init_routes(app)

    # --- 8. Global API-Aware Error Handlers ---
    @app.errorhandler(400)
    def bad_request(error):
        if _is_api_request():
            return jsonify({"success": False, "error": "Bad or malformed request."}), 400
        flash("Invalid request. Please refresh the page and try again.", "error")
        return redirect(request.referrer or url_for("public.index"))

    @app.errorhandler(403)
    def forbidden(error):
        if _is_api_request():
            return jsonify({"success": False, "error": "Access forbidden."}), 403
        flash("You do not have permission to access this resource.", "error")
        target = "dashboard.index" if "user_id" in session else "auth.login"
        return redirect(url_for(target))

    @app.errorhandler(404)
    def not_found(error):
        if _is_api_request():
            return jsonify({"success": False, "error": "Resource not found."}), 404
        try:
            return render_template("errors/404.html"), 404
        except TemplateNotFound:
            return "404 Not Found", 404

    @app.errorhandler(413)
    def payload_too_large(error):
        max_mb = app.config.get("MAX_CONTENT_LENGTH", 16 * 1024 * 1024) // (1024 * 1024)
        msg = f"Upload exceeds the maximum allowed size of {max_mb} MB."
        if _is_api_request():
            return jsonify({"success": False, "error": msg}), 413
        flash(msg, "error")
        return redirect(request.referrer or url_for("dashboard.index"))

    @app.errorhandler(500)
    def server_error(error):
        logger.exception("[HTTP 500] Unhandled server exception: %s", error)
        if _is_api_request():
            return (
                jsonify(
                    {
                        "success": False,
                        "error": "An internal server error occurred. Please try again.",
                    }
                ),
                500,
            )
        try:
            return render_template("errors/500.html"), 500
        except TemplateNotFound:
            return "500 Internal Server Error", 500

    return app


def _csrf_error_response(is_api_fn):
    """Returns a consistent 403 response for rejected CSRF requests."""
    msg = "Security verification failed (CSRF). Please refresh the page and try again."
    if is_api_fn():
        return jsonify({"success": False, "error": msg}), 403
    flash(msg, "error")
    return redirect(request.referrer or url_for("auth.login"))