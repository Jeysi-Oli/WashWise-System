"""
==============================================================================
MODULE: app/__init__.py
DESCRIPTION: Application factory. Initializes Flask, extensions, OAuth,
blueprints, and global error handlers.
==============================================================================
"""

from flask import Flask, render_template
from authlib.integrations.flask_client import OAuth
from flask_mail import Mail
from config import Config

# Extension singletons — created once, bound to app inside create_app().
# This avoids circular imports and is the standard Flask pattern.
oauth = OAuth()
mail = Mail()


def create_app(config_class=Config):
    """Builds and configures the Flask application instance."""
    app = Flask(__name__)
    app.config.from_object(config_class)

    # --- Bind Extensions ---
    oauth.init_app(app)
    mail.init_app(app)

    # --- Register Google OAuth 2.0 Provider ---
    # client_id and client_secret are required; without them Google login fails.
    oauth.register(
        name='google',
        client_id=app.config['GOOGLE_CLIENT_ID'],
        client_secret=app.config['GOOGLE_CLIENT_SECRET'],
        server_metadata_url='https://accounts.google.com/.well-known/openid-configuration',
        client_kwargs={'scope': 'openid email profile'}
    )

    # --- Register Blueprints ---
    from app.routes import init_app as init_routes
    init_routes(app)

    # --- Global Error Handlers ---
    @app.errorhandler(404)
    def not_found(error):
        return render_template('errors/404.html'), 404

    @app.errorhandler(500)
    def server_error(error):
        return render_template('errors/500.html'), 500

    return app