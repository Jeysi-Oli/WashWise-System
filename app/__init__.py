# ==============================================================================
# MODULE: __init__.py (Application Factory & Configuration)
# DESCRIPTION: Initializes the Flask application instance, loads environment
# credentials securely, and orchestrates third-party integrations including 
# Google OAuth 2.0 and SMTP Flask-Mail.
# ==============================================================================

from flask import Flask
from dotenv import load_dotenv
from authlib.integrations.flask_client import OAuth
from flask_mail import Mail
import mysql.connector
import os

# ==========================================
# ENVIRONMENT & CORE CONFIGURATION
# ==========================================

# Securely load environment variables from the .env vault
load_dotenv()

# Initialize the Flask application
app = Flask(__name__)

# Cryptographic key for session management and token generation
app.secret_key = os.getenv('SECRET_KEY')

# Database connection credentials
app.config['DB_HOST'] = os.getenv('DB_HOST')
app.config['DB_USER'] = os.getenv('DB_USER')
app.config['DB_PASSWORD'] = os.getenv('DB_PASSWORD')
app.config['DB_NAME'] = os.getenv('DB_NAME')


# ==========================================
# OAUTH 2.0 INTEGRATION (Google Sign-In)
# ==========================================

oauth = OAuth(app)
oauth.register(
    name='google',
    client_id=os.getenv('GOOGLE_CLIENT_ID'),
    client_secret=os.getenv('GOOGLE_CLIENT_SECRET'),
    server_metadata_url='https://accounts.google.com/.well-known/openid-configuration',
    client_kwargs={'scope': 'openid email profile'}
)


# ==========================================
# SMTP MAILER INTEGRATION (Flask-Mail)
# ==========================================

app.config['MAIL_SERVER'] = os.getenv('MAIL_SERVER')
app.config['MAIL_PORT'] = int(os.getenv('MAIL_PORT', 587))
app.config['MAIL_USE_TLS'] = os.getenv('MAIL_USE_TLS') == 'True'
app.config['MAIL_USERNAME'] = os.getenv('MAIL_USERNAME')
app.config['MAIL_PASSWORD'] = os.getenv('MAIL_PASSWORD')
app.config['MAIL_DEFAULT_SENDER'] = os.getenv('MAIL_USERNAME')

# Initialize the mail server instance
mail = Mail(app)


# ==========================================
# DATABASE HELPER METHODS
# ==========================================

def get_db_connection():
    """
    Establishes and returns a secure connection to the MySQL database 
    using the configured environment credentials.
    """
    return mysql.connector.connect(
        host=app.config['DB_HOST'],
        user=app.config['DB_USER'],
        password=app.config['DB_PASSWORD'],
        database=app.config['DB_NAME']
    )


# ==========================================
# APPLICATION ROUTING REGISTRY
# ==========================================

# Imported at the bottom of the file to prevent circular dependency errors
from app import routes