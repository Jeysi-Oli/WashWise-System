"""
==============================================================================
MODULE: __init__.py (Application Factory & Configuration)
DESCRIPTION: Initializes the Flask application, loads environment variables,
and configures third-party integrations (OAuth, SMTP).
==============================================================================
"""

import os
from flask import Flask
from dotenv import load_dotenv
from authlib.integrations.flask_client import OAuth
from flask_mail import Mail

# Securely load environment variables from the .env vault
load_dotenv()

# Initialize the Flask application instance
app = Flask(__name__)

# Cryptographic key for session management and token generation
app.secret_key = os.getenv('SECRET_KEY', 'default-dev-key-change-in-production')

# NOTE: Database credentials (DB_HOST, DB_USER, etc.) are now exclusively 
# managed inside db.py via Connection Pooling for optimal performance.

# --- OAUTH 2.0 INTEGRATION (Google Sign-In) ---
oauth = OAuth(app)
oauth.register(
    name='google',
    client_id=os.getenv('GOOGLE_CLIENT_ID'),
    client_secret=os.getenv('GOOGLE_CLIENT_SECRET'),
    server_metadata_url='https://accounts.google.com/.well-known/openid-configuration',
    client_kwargs={'scope': 'openid email profile'}
)

# --- SMTP MAILER INTEGRATION (Flask-Mail) ---
app.config['MAIL_SERVER'] = os.getenv('MAIL_SERVER')
app.config['MAIL_PORT'] = int(os.getenv('MAIL_PORT', 587))
app.config['MAIL_USE_TLS'] = os.getenv('MAIL_USE_TLS') == 'True'
app.config['MAIL_USERNAME'] = os.getenv('MAIL_USERNAME')
app.config['MAIL_PASSWORD'] = os.getenv('MAIL_PASSWORD')
app.config['MAIL_DEFAULT_SENDER'] = os.getenv('MAIL_USERNAME')

# Initialize the mail server instance
mail = Mail(app)

# --- APPLICATION ROUTING REGISTRY ---
# Imported at the bottom to prevent circular dependency errors
from app import routes