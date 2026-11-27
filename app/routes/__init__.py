"""
==============================================================================
MODULE: app/routes/__init__.py
DESCRIPTION: Central blueprint registry that connects all WashWise route
             modules (Operations, Analytics API, SMS Messages, Owner Reports
             & Logs, and Owner Settings) to the Flask application instance.
==============================================================================
"""

from .analytics import bp as analytics_bp
from .auth import bp as auth_bp
from .customers import bp as customers_bp
from .customer import customer_bp
from .dashboard import bp as dashboard_bp
from .messages import bp as messages_bp
from .orders import bp as orders_bp
from .payments import bp as payments_bp
from .public import bp as public_bp
from .reports import bp as reports_bp
from .services import bp as services_bp
from .settings import bp as settings_bp


def init_app(app):
    """Registers all route blueprints with the main Flask application instance."""
    # Public landing page and authentication routes
    app.register_blueprint(public_bp)
    app.register_blueprint(auth_bp)

    # Core operational modules
    app.register_blueprint(dashboard_bp)
    app.register_blueprint(customers_bp)
    app.register_blueprint(customer_bp)
    app.register_blueprint(services_bp)
    app.register_blueprint(orders_bp)
    app.register_blueprint(payments_bp)

    # Business intelligence API routes (powers the 4 Chart.js graphs)
    app.register_blueprint(analytics_bp)

    # Customer SMS notification center
    app.register_blueprint(messages_bp)

    # Owner-only reporting, audit logs, and system administration
    app.register_blueprint(reports_bp)
    app.register_blueprint(settings_bp)