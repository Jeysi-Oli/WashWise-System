from flask import (
    Blueprint, render_template, request, redirect,
    url_for, session, flash, current_app
)
from app import oauth, mail
from app.db import get_db_cursor
from werkzeug.security import generate_password_hash, check_password_hash
from flask_mail import Message
from itsdangerous import URLSafeTimedSerializer
import base64
import json
import numpy as np
import cv2
import face_recognition
import mysql.connector

bp = Blueprint('auth', __name__)


# ==============================================================================
# FACE RECOGNITION HELPERS
# ==============================================================================

def _extract_face_encoding(base64_data):
    """
    Decodes a base64 data-URI image and returns the 128-D face encoding
    as a Python list of floats. Returns None if no face is detected or on error.
    """
    if not base64_data:
        return None
    try:
        encoded = base64_data.split(',', 1)[1]
        decoded = base64.b64decode(encoded)
        np_arr = np.frombuffer(decoded, np.uint8)
        img = cv2.imdecode(np_arr, cv2.IMREAD_COLOR)
        if img is None:
            return None
        rgb_img = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
        encodings = face_recognition.face_encodings(rgb_img)
        if not encodings:
            return None
        return encodings[0].tolist()
    except Exception as e:
        print(f"[FACE EXTRACT ERROR] {e}")
        return None


def _match_face_to_user(unknown_encoding, users):
    """
    Returns the first user whose stored face encoding matches within
    tolerance 0.5 (strict — mitigates false acceptance).
    """
    for user in users:
        raw = user.get('face_encoding')
        if not raw:
            continue
        try:
            known_list = json.loads(raw) if isinstance(raw, str) else raw
            known_arr = np.array(known_list, dtype=np.float64)
            result = face_recognition.compare_faces(
                [known_arr], unknown_encoding, tolerance=0.5
            )
            if result[0]:
                return user
        except Exception as e:
            print(f"[FACE MATCH ERROR] user_id={user.get('user_id')}: {e}")
            continue
    return None


def _start_session(user):
    """Populates the Flask session after successful authentication."""
    session.permanent = True
    session['user_id'] = user['user_id']
    session['first_name'] = user['first_name']
    session['last_name'] = user['last_name']
    session['role'] = user['role']


def _record_login(user_id):
    """Updates the last_login_at timestamp for the authenticated user."""
    with get_db_cursor(commit=True) as cursor:
        cursor.execute(
            "UPDATE users SET last_login_at = NOW() WHERE user_id = %s",
            (user_id,)
        )


# ==============================================================================
# REGISTRATION
# ==============================================================================

@bp.route('/register', methods=['GET', 'POST'])
def register():
    """
    Creates a new user account with mandatory biometric (e-KYC) enrollment.
    Handles Registration Status, Google OAuth flow, and Role Approval logic.
    """
    with get_db_cursor() as cursor:
        cursor.execute("SELECT setting_value FROM system_settings WHERE setting_key = 'registration_open'")
        res = cursor.fetchone()
        is_open = res['setting_value'] == 'true' if res else False

    if not is_open and request.method == 'GET':
        flash("Registration is currently closed. Please contact the Owner.", "error")
        return redirect(url_for('auth.login'))

    # ---------------------------------------------------------
    # Google OAuth Session Handling
    # ---------------------------------------------------------
    if request.method == 'GET' and request.args.get('from_google') != '1':
        for key in ('google_email', 'google_fname', 'google_lname', 'google_id'):
            session.pop(key, None)

    is_google_flow = 'google_email' in session

    # ---------------------------------------------------------
    # Form Submission (POST Request)
    # ---------------------------------------------------------
    if request.method == 'POST':
        if not is_open:
            flash("Registration is closed.", "error")
            return redirect(url_for('auth.login'))

        # --- Collect Form Data ---
        first_name = request.form['first_name'].strip()
        middle_name = request.form.get('middle_name', '').strip() or None
        last_name = request.form['last_name'].strip()
        username = request.form['username'].strip()
        requested_role = request.form.get('role', 'Staff')

        if is_google_flow:
            email = session['google_email'].lower()
            google_id = session.get('google_id')
            auth_provider = 'google'
            email_verified = True
            password = request.form.get('password', '').strip() or None
        else:
            email = request.form['email'].strip().lower()
            google_id = None
            auth_provider = 'local'
            email_verified = False
            password = request.form.get('password', '').strip()

        # --- Basic Validation ---
        if not (first_name and last_name and username):
            flash("First name, last name, and username are required.", "error")
            return redirect(url_for('auth.register'))

        if not is_google_flow:
            if not email:
                flash("Email is required for local registration.", "error")
                return redirect(url_for('auth.register'))
            if not password or len(password) < 8:
                flash("Password must be at least 8 characters.", "error")
                return redirect(url_for('auth.register'))

        hashed_password = generate_password_hash(password) if password else None

        # ---------------------------------------------------------
        # Biometric Enrollment
        # ---------------------------------------------------------
        face_encoding = _extract_face_encoding(request.form.get('face_image_data'))
        if face_encoding is None:
            flash("Registration failed: Face scan is mandatory for e-KYC.", "error")
            return redirect(url_for('auth.register'))

        # ---------------------------------------------------------
        # Role & Account Status Logic
        # ---------------------------------------------------------
        with get_db_cursor() as cursor:
            cursor.execute("SELECT COUNT(*) AS cnt FROM users")
            user_count = cursor.fetchone()['cnt']

        # First user = Owner and automatically Active. New users = Pending.
        if user_count == 0:
            final_role = 'Owner'
            is_active = True
        else:
            final_role = requested_role
            is_active = False

        # ---------------------------------------------------------
        # Persist User to Database
        # ---------------------------------------------------------
        try:
            with get_db_cursor(commit=True) as cursor:
                cursor.execute("""
                    INSERT INTO users
                    (first_name, middle_name, last_name, email, username,
                     password, role, auth_provider, google_id, email_verified,
                     face_encoding, is_active)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """, (
                    first_name, middle_name, last_name, email, username,
                    hashed_password, final_role, auth_provider, google_id,
                    email_verified, json.dumps(face_encoding), is_active
                ))

            # Clear Google OAuth session data post-registration
            if is_google_flow:
                for key in ('google_email', 'google_fname', 'google_lname', 'google_id'):
                    session.pop(key, None)

            if is_active:
                flash("Registration successful! You are registered as Owner. You may now log in.", "success")
            else:
                flash("Registration submitted! Your account is pending approval from the Owner.", "success")
                
            return redirect(url_for('auth.login'))

        except mysql.connector.Error as e:
            if e.errno == 1062:
                flash("Username or email already registered.", "error")
            else:
                print(f"[DB ERROR] {e}")
                flash("Server error. Please try again.", "error")
            return redirect(url_for('auth.register'))

    # ---------------------------------------------------------
    # Render Page (GET Request)
    # ---------------------------------------------------------
    return render_template(
        'auth/register.html',
        prefill={
            'is_google': is_google_flow,
            'first_name': session.get('google_fname', ''),
            'last_name': session.get('google_lname', ''),
            'email': session.get('google_email', ''),
        }
    )

# ==============================================================================
# LOGIN
# ==============================================================================

@bp.route('/login', methods=['GET', 'POST'])
def login():
    """
    Multi-modal authentication gateway:
      Modality 1 — Biometric (Face ID)
      Modality 2 — Username + password
    """
    if request.method == 'POST':
        face_image_login = request.form.get('face_image_login')
        username = request.form.get('username')
        password = request.form.get('password')

        # ---------------------------------------------------------
        # Modality 1: Biometric Login
        # ---------------------------------------------------------
        if face_image_login:
            encoding = _extract_face_encoding(face_image_login)
            if encoding is None:
                flash("No face detected. Please align with the camera.", "error")
                return redirect(url_for('auth.login'))

            with get_db_cursor() as cursor:
                cursor.execute("""
                    SELECT * FROM users
                    WHERE face_encoding IS NOT NULL AND is_active = TRUE
                """)
                users = cursor.fetchall()

            match = _match_face_to_user(np.array(encoding), users)
            if match:
                _start_session(match)
                _record_login(match['user_id'])
                flash(
                    f"Welcome back, {match['first_name']}! Biometric login successful.",
                    "success"
                )
                return redirect(url_for('public.index'))

            flash("Biometric match failed. Try standard credentials.", "error")
            return redirect(url_for('auth.login'))

        # ---------------------------------------------------------
        # Modality 2: Username + Password Login
        # ---------------------------------------------------------
        if username and password:
            with get_db_cursor() as cursor:
                cursor.execute(
                    "SELECT * FROM users WHERE username = %s",
                    (username,)
                )
                user = cursor.fetchone()

            if user and user['password'] and check_password_hash(user['password'], password):
                
                if not user['is_active']:
                    flash("Your account is pending approval. Please wait for the Owner to activate it.", "error")
                    return redirect(url_for('auth.login'))

                _start_session(user)
                _record_login(user['user_id'])
                flash("Login successful!", "success")
                return redirect(url_for('public.index'))

            flash("Invalid credentials. Please try again.", "error")
            return redirect(url_for('auth.login'))

        flash("Please provide credentials or a face scan.", "error")
        return redirect(url_for('auth.login'))

    return render_template('auth/login.html')


# ==============================================================================
# LOGOUT
# ==============================================================================

@bp.route('/logout')
def logout():
    """Clears the session and returns the user to the login gateway."""
    session.clear()
    flash("You have been securely logged out.", "success")
    return redirect(url_for('auth.login'))


# ==============================================================================
# GOOGLE OAUTH 2.0
# ==============================================================================

@bp.route('/login/google')
def google_login():
    """Initiates the Google OAuth 2.0 authorization flow."""
    redirect_uri = url_for('auth.google_callback', _external=True)
    return oauth.google.authorize_redirect(redirect_uri)


@bp.route('/login/google/callback')
def google_callback():
    """Handles the OAuth callback from Google."""
    try:
        token = oauth.google.authorize_access_token()
    except Exception as e:
        print(f"[OAUTH ERROR] {e}")
        flash("Google authentication failed. Please try again.", "error")
        return redirect(url_for('auth.login'))

    user_info = token.get('userinfo')
    if not user_info:
        flash("Google did not return user information.", "error")
        return redirect(url_for('auth.login'))

    email = user_info.get('email', '').lower()
    first_name = user_info.get('given_name', '')
    last_name = user_info.get('family_name', '')
    google_id = user_info.get('sub')

    with get_db_cursor() as cursor:
        cursor.execute("SELECT * FROM users WHERE email = %s", (email,))
        existing = cursor.fetchone()

    # Existing user — log them in
    if existing:
        if not existing['is_active']:
            flash("Your account has been deactivated.", "error")
            return redirect(url_for('auth.login'))
        _start_session(existing)
        _record_login(existing['user_id'])
        flash(f"Welcome back, {existing['first_name']}!", "success")
        return redirect(url_for('public.index'))

    # New user — hand off to registration with mandatory face scan
    session['google_email'] = email
    session['google_fname'] = first_name
    session['google_lname'] = last_name
    session['google_id'] = google_id

    flash(
        "Google identity verified. Complete your enrollment with a face scan.",
        "success"
    )
    return redirect(url_for('auth.register', from_google='1'))


# ==============================================================================
# PASSWORD RECOVERY
# ==============================================================================

@bp.route('/forgot-password', methods=['GET', 'POST'])
def forgot_password():
    """Sends a signed password-reset link to the registered email."""
    if request.method == 'POST':
        email = request.form.get('email', '').strip().lower()

        with get_db_cursor() as cursor:
            cursor.execute(
                "SELECT * FROM users WHERE email = %s AND is_active = TRUE",
                (email,)
            )
            user = cursor.fetchone()

        # Always show the same message (avoid leaking which emails exist)
        if user:
            serializer = URLSafeTimedSerializer(current_app.config['SECRET_KEY'])
            token = serializer.dumps(email, salt='password-reset-salt')
            reset_url = url_for('auth.reset_password', token=token, _external=True)

            try:
                msg = Message(
                    'WashWise — Password Reset Request',
                    recipients=[email]
                )
                msg.body = (
                    f"Hello {user['first_name']},\n\n"
                    "Click the secure link below to reset your password. "
                    "This link expires in 15 minutes.\n\n"
                    f"{reset_url}\n\n"
                    "If you did not request this, you can ignore this email."
                )
                mail.send(msg)
            except Exception as e:
                print(f"[SMTP ERROR] {e}")

        flash(
            "If your email is registered, you will receive a reset link shortly.",
            "success"
        )
        return redirect(url_for('auth.login'))

    return render_template('auth/forgot_password.html')


@bp.route('/reset-password/<token>', methods=['GET', 'POST'])
def reset_password(token):
    """Validates the reset token and updates the password."""
    serializer = URLSafeTimedSerializer(current_app.config['SECRET_KEY'])

    try:
        email = serializer.loads(token, salt='password-reset-salt', max_age=900)
    except Exception:
        flash(
            "Reset link is invalid or expired. Please request a new one.",
            "error"
        )
        return redirect(url_for('auth.forgot_password'))

    if request.method == 'POST':
        new_password = request.form.get('password', '')
        if len(new_password) < 8:
            flash("Password must be at least 8 characters.", "error")
            return redirect(url_for('auth.reset_password', token=token))

        hashed = generate_password_hash(new_password)
        try:
            with get_db_cursor(commit=True) as cursor:
                cursor.execute(
                    "UPDATE users SET password = %s WHERE email = %s",
                    (hashed, email)
                )
            flash("Password updated. You may now log in.", "success")
            return redirect(url_for('auth.login'))
        except Exception as e:
            print(f"[RESET ERROR] {e}")
            flash("Failed to update password. Please try again.", "error")

    return render_template('auth/reset_password.html')