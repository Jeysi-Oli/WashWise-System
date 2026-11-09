"""
==============================================================================
MODULE: app/routes/__init__.py
DESCRIPTION: Central blueprint registration. Imports are kept inside the
function to avoid circular dependency errors.
==============================================================================
"""


def init_app(app):
    from .public import bp as public_bp
    from .auth import bp as auth_bp
    from .dashboard import bp as dashboard_bp
    from .customers import bp as customers_bp
    from .orders import bp as orders_bp
    from .payments import bp as payments_bp
    from .services import bp as services_bp
    from .analytics import bp as analytics_bp

    app.register_blueprint(public_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(dashboard_bp)
    app.register_blueprint(customers_bp)
    app.register_blueprint(orders_bp)
    app.register_blueprint(payments_bp)
    app.register_blueprint(services_bp)
    app.register_blueprint(analytics_bp)