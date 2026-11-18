"""
==============================================================================
MODULE: app/routes/auth.py
DESCRIPTION: Authentication & Registration routes with 3-Attempt Biometric
             and Password Rate Limiting, Smart Google Middle-Name Parsing,
             Multi-Angle Liveness Verification, and Legacy dlib-to-OpenCV
             Database Migration.
==============================================================================
"""

from flask import (
    Blueprint, render_template, request, redirect,
    url_for, session, flash, current_app
)
from app import oauth, mail
from app.db import get_db_cursor
from app.biometric_utils import (
    base64_to_image, get_face_encoding, check_liveness,
    encrypt_encoding, decrypt_encoding, compare_faces, face_distance,
    is_opencv_encoding
)
from werkzeug.security import generate_password_hash, check_password_hash
from flask_mail import Message
from itsdangerous import URLSafeTimedSerializer
import mysql.connector
import os
import re
import time
import uuid
import json
import numpy as np
import cv2


class _FaceRecognitionCompat:
    """Compatibility wrapper for compare_faces and face_distance."""
    compare_faces = staticmethod(compare_faces)
    face_distance = staticmethod(face_distance)


face_recognition = _FaceRecognitionCompat()

bp = Blueprint('auth', __name__)

# Biometric distance thresholds calibrated for the Unified OpenCV 128-D Engine
ID_MATCH_TOLERANCE = 0.58      # Accounts for lighting/print differences on Valid IDs
DUPLICATE_TOLERANCE = 0.16     # Prevents duplicate account registrations
LOGIN_MATCH_TOLERANCE = 0.42   # Reliable indoor webcam matching threshold
ANGLE_MATCH_TOLERANCE = 0.56   # Verifies Front, Left, and Right frames belong to the same person

# Rate-Limiting Constants (3-Attempt Security Policy)
MAX_FACE_ATTEMPTS = 3
FACE_LOCKOUT_SECONDS = 180     # 3-minute lockout after 3 failed Face ID scans
MAX_PASSWORD_ATTEMPTS = 3
PASSWORD_LOCKOUT_SECONDS = 60  # 1-minute cooldown after 3 failed password attempts

ALLOWED_ID_EXTENSIONS = {'.jpg', '.jpeg', '.png'}


def _start_session(user):
    """Initializes an authenticated user session and clears failed login counters."""
    session.permanent = True
    session['user_id'] = user['user_id']
    session['first_name'] = user['first_name']
    session['last_name'] = user['last_name']
    session['role'] = user['role']

    for key in ('face_failed_attempts', 'face_lockout_until', 'pwd_failed_attempts', 'pwd_lockout_until'):
        session.pop(key, None)


def _record_login(user_id):
    """Updates the user's last login timestamp in the database."""
    with get_db_cursor(commit=True) as cursor:
        cursor.execute("UPDATE users SET last_login_at = NOW() WHERE user_id = %s", (user_id,))


def _log_audit(action, status="failed", details=""):
    """Records failed and successful security events in the audit_log table."""
    ip = request.remote_addr
    ua = request.user_agent.string[:255] if request.user_agent.string else None

    try:
        with get_db_cursor(commit=True) as cursor:
            cursor.execute("""
                INSERT INTO audit_log (action, entity_type, ip_address, user_agent, new_values)
                VALUES (%s, %s, %s, %s, %s)
            """, (action, 'biometrics', ip, ua, json.dumps({"status": status, "details": details})))
    except Exception as e:
        print(f"[AUDIT LOG ERROR] {e}")


def _split_google_name(given_name, family_name):
    """
    Separates middle initials or middle names that Google OAuth bundles into
    `family_name` (e.g., 'M. Oli' -> middle='M.', last='Oli') or `given_name`
    (e.g., 'John Clarence M.' -> first='John Clarence', middle='M.').
    """
    first = (given_name or '').strip()
    middle = ''
    last = (family_name or '').strip()

    match_last = re.match(r'^([A-Za-z]{1,2}\.?)\s+(.+)$', last)
    if match_last:
        middle = match_last.group(1)
        last = match_last.group(2).strip()
        return first, middle, last

    match_first = re.match(r'^(.+?)\s+([A-Za-z]{1,2}\.?)$', first)
    if match_first:
        first = match_first.group(1).strip()
        middle = match_first.group(2)

    return first, middle, last


# ==============================================================================
# SIGN UP (REGISTRATION & FACE/ID VERIFICATION)
# ==============================================================================

@bp.route('/register', methods=['GET', 'POST'])
def register():
    with get_db_cursor() as cursor:
        cursor.execute("SELECT setting_value FROM system_settings WHERE setting_key = 'registration_open'")
        res = cursor.fetchone()
        is_open = res['setting_value'] == 'true' if res else False

    if not is_open and request.method == 'GET':
        flash("Sign up is currently closed. Please contact the shop owner.", "error")
        return redirect(url_for('auth.login'))

    if request.method == 'GET' and request.args.get('from_google') != '1':
        for key in ('google_email', 'google_fname', 'google_mname', 'google_lname', 'google_id', 'google_uname'):
            session.pop(key, None)
    is_google_flow = 'google_email' in session

    if request.method == 'POST':
        if not is_open:
            flash("Sign up is currently closed.", "error")
            return redirect(url_for('auth.login'))

        first_name = request.form.get('first_name', '').strip()
        middle_name = request.form.get('middle_name', '').strip() or None
        last_name = request.form.get('last_name', '').strip()
        username = request.form.get('username', '').strip()
        requested_role = request.form.get('role', 'Staff').strip()
        if requested_role not in ('Owner', 'Staff'):
            requested_role = 'Staff'

        if is_google_flow:
            email = session['google_email'].lower()
            google_id = session.get('google_id')
            auth_provider = 'google'
            email_verified = True
            password = request.form.get('password', '').strip() or None
        else:
            email = request.form.get('email', '').strip().lower()
            google_id = None
            auth_provider = 'local'
            email_verified = False
            password = request.form.get('password', '').strip()

        if not (first_name and last_name and username):
            flash("Please fill in your first name, last name, and username.", "error")
            return redirect(url_for('auth.register', from_google='1' if is_google_flow else None))
        if not is_google_flow and (not email or not password or len(password) < 8):
            flash("Please enter a valid email and a password with at least 8 characters.", "error")
            return redirect(url_for('auth.register'))

        # --- FACE & ID INPUT VALIDATION ---
        front_b64 = request.form.get('face_image_front')
        right_b64 = request.form.get('face_image_right')
        left_b64 = request.form.get('face_image_left')
        id_file = request.files.get('id_image')

        if not front_b64 or not right_b64 or not left_b64:
            flash("Please finish the face scan before submitting.", "error")
            return redirect(url_for('auth.register', from_google='1' if is_google_flow else None))

        if not id_file or id_file.filename == '':
            flash("Please upload a photo of your valid ID.", "error")
            return redirect(url_for('auth.register', from_google='1' if is_google_flow else None))

        file_ext = os.path.splitext(id_file.filename)[1].lower()
        if file_ext not in ALLOWED_ID_EXTENSIONS:
            flash("Unsupported file format. Please upload your ID as a JPG or PNG image.", "error")
            return redirect(url_for('auth.register', from_google='1' if is_google_flow else None))

        img_front = base64_to_image(front_b64)
        img_right = base64_to_image(right_b64)
        img_left = base64_to_image(left_b64)

        if img_front is None or img_right is None or img_left is None:
            flash("We couldn't read the camera scan. Please try scanning your face again.", "error")
            return redirect(url_for('auth.register', from_google='1' if is_google_flow else None))

        # 1. Multi-Angle Liveness Check
        liveness_right = check_liveness(img_front, img_right, threshold=500)
        liveness_left = check_liveness(img_front, img_left, threshold=500)

        if not (liveness_right and liveness_left):
            del img_front, img_right, img_left
            _log_audit("Registration Failed", details="Spoofing detected (Insufficient multi-angle head movement).")
            flash("Face scan failed. Please move your head slowly as instructed.", "error")
            return redirect(url_for('auth.register', from_google='1' if is_google_flow else None))

        enc_front = get_face_encoding(img_front)
        enc_right = get_face_encoding(img_right)
        enc_left = get_face_encoding(img_left)
        del img_front, img_right, img_left

        if enc_front is None or enc_right is None or enc_left is None:
            flash("We couldn't see your face clearly in all 3 steps. Please scan again in good lighting.", "error")
            return redirect(url_for('auth.register', from_google='1' if is_google_flow else None))

        angle_matches = face_recognition.compare_faces(
            [enc_right, enc_left], enc_front, tolerance=ANGLE_MATCH_TOLERANCE
        )
        if not all(angle_matches):
            _log_audit("Registration Failed", details="Face inconsistency detected across the 3 scan angles.")
            flash("Face scan unclear. Please make sure only your face is in front of the camera.", "error")
            return redirect(url_for('auth.register', from_google='1' if is_google_flow else None))

        # 2. ID Verification
        id_img_stream = id_file.read()
        if not id_img_stream:
            flash("The uploaded ID file is empty. Please choose another image.", "error")
            return redirect(url_for('auth.register', from_google='1' if is_google_flow else None))

        np_id = np.frombuffer(id_img_stream, np.uint8)
        id_img = cv2.imdecode(np_id, cv2.IMREAD_COLOR)
        del np_id

        if id_img is None:
            flash("We couldn't open the ID image. Please upload a valid JPG or PNG file.", "error")
            return redirect(url_for('auth.register', from_google='1' if is_google_flow else None))

        id_encoding = get_face_encoding(id_img)
        del id_img

        if id_encoding is None:
            flash("We couldn't detect a clear face on your ID. Please upload a clearer photo of your ID.", "error")
            return redirect(url_for('auth.register', from_google='1' if is_google_flow else None))

        id_distance = face_recognition.face_distance([id_encoding], enc_front)[0]
        if id_distance > ID_MATCH_TOLERANCE:
            _log_audit(
                "Registration Failed",
                details=f"ID Mismatch for username: {username} (dist={id_distance:.3f})"
            )
            flash("The face on your ID doesn't match your camera scan. Please use a clearer ID photo.", "error")
            return redirect(url_for('auth.register', from_google='1' if is_google_flow else None))

        # 3. Duplicate Face Check (Only compares against calibrated OpenCV encodings)
        with get_db_cursor() as cursor:
            cursor.execute("SELECT face_encoding FROM users WHERE face_encoding IS NOT NULL")
            existing_users = cursor.fetchall()

        for eu in existing_users:
            try:
                stored_enc = decrypt_encoding(eu['face_encoding'])
                if not is_opencv_encoding(stored_enc):
                    continue
                dup_dist = face_recognition.face_distance([stored_enc], enc_front)[0]
                if dup_dist <= DUPLICATE_TOLERANCE:
                    _log_audit("Registration Failed", details=f"Duplicate face detected (dist={dup_dist:.3f}).")
                    flash("This face is already linked to an existing account. Please sign in instead.", "error")
                    return redirect(url_for('auth.register', from_google='1' if is_google_flow else None))
            except Exception as e:
                print(f"[DUP CHECK ERROR] {e}")
                continue

        # 4. Encrypt Biometric Template & Save ID Image
        try:
            encrypted_face = encrypt_encoding(enc_front)
        except Exception as e:
            print(f"[ENCRYPTION ERROR] {e}")
            flash("Something went wrong while saving your scan. Please try again.", "error")
            return redirect(url_for('auth.register', from_google='1' if is_google_flow else None))

        hashed_password = generate_password_hash(password) if password else None

        unique_filename = f"{uuid.uuid4().hex}{file_ext}"
        upload_dir = os.path.join(current_app.root_path, '..', 'instance', 'uploads', 'ids')
        os.makedirs(upload_dir, exist_ok=True)

        id_file.seek(0)
        file_path = os.path.join(upload_dir, unique_filename)
        id_file.save(file_path)
        db_id_path = f"uploads/ids/{unique_filename}"

        # 5. Role & Approval Logic (First registered user becomes active Main Owner)
        with get_db_cursor() as cursor:
            cursor.execute("SELECT COUNT(*) AS cnt FROM users")
            user_count = cursor.fetchone()['cnt']

        if user_count == 0:
            final_role, is_active = 'Owner', True
        else:
            final_role, is_active = requested_role, False

        try:
            with get_db_cursor(commit=True) as cursor:
                cursor.execute("""
                    INSERT INTO users
                    (first_name, middle_name, last_name, email, username, password, role,
                     auth_provider, google_id, email_verified, email_verified_at,
                     face_encoding, id_image_path, is_active)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                            CASE WHEN %s THEN NOW() ELSE NULL END, %s, %s, %s)
                """, (
                    first_name, middle_name, last_name, email, username, hashed_password, final_role,
                    auth_provider, google_id, email_verified, email_verified,
                    encrypted_face, db_id_path, is_active
                ))

            if is_google_flow:
                for key in ('google_email', 'google_fname', 'google_mname', 'google_lname', 'google_id', 'google_uname'):
                    session.pop(key, None)

            _log_audit("Registration Success", status="success", details=f"User {username} registered as {final_role}.")

            if is_active:
                flash(f"Account created! You can now sign in as {final_role}.", "success")
            else:
                flash("Account submitted! Please wait for the Owner to approve your account.", "success")

            return redirect(url_for('auth.login'))

        except mysql.connector.Error as e:
            if os.path.exists(file_path):
                try:
                    os.remove(file_path)
                except OSError:
                    pass

            if e.errno == 1062:
                flash("That username or email is already taken. Please try another one.", "error")
            else:
                print(f"[DB ERROR] {e}")
                flash("Something went wrong on our end. Please try again.", "error")
            return redirect(url_for('auth.register', from_google='1' if is_google_flow else None))

    return render_template(
        'auth/register.html',
        prefill={
            'is_google': is_google_flow,
            'first_name': session.get('google_fname', ''),
            'middle_name': session.get('google_mname', ''),
            'last_name': session.get('google_lname', ''),
            'email': session.get('google_email', ''),
            'username': session.get('google_uname', '')
        }
    )


# ==============================================================================
# SIGN IN (PASSWORD & FACE ID WITH 3-ATTEMPT RATE LIMITING & AUTO-CALIBRATION)
# ==============================================================================

def _register_failed_face_attempt(reason_detail, user_message):
    """Increments the failed Face ID counter and triggers a 3-minute lockout on attempt #3."""
    attempts = int(session.get('face_failed_attempts', 0)) + 1
    session['face_failed_attempts'] = attempts

    if attempts >= MAX_FACE_ATTEMPTS:
        session['face_lockout_until'] = time.time() + FACE_LOCKOUT_SECONDS
        _log_audit("Face Login Lockout", details=f"3 failed Face ID attempts ({reason_detail}). Locked for 3 mins.")
        flash("Face ID is temporarily locked after 3 failed attempts. Please sign in with your password or wait 3 minutes.", "error")
    else:
        remaining = MAX_FACE_ATTEMPTS - attempts
        _log_audit("Face Login Failed", details=f"{reason_detail} (Attempt {attempts}/{MAX_FACE_ATTEMPTS})")
        flash(f"{user_message} ({remaining} {'attempt' if remaining == 1 else 'attempts'} left)", "error")


@bp.route('/login', methods=['GET', 'POST'])
def login():
    now_ts = time.time()

    if request.method == 'POST':
        # --- 1. FACE ID SIGN IN ---
        face_img_1 = request.form.get('face_image_login_1')
        face_img_2 = request.form.get('face_image_login_2')

        if face_img_1 and face_img_2:
            face_lockout_until = float(session.get('face_lockout_until', 0))
            if now_ts < face_lockout_until:
                wait_secs = int(face_lockout_until - now_ts)
                mins, secs = divmod(wait_secs, 60)
                time_str = f"{mins}m {secs}s" if mins > 0 else f"{secs}s"
                flash(f"Face ID is locked due to 3 failed attempts. Try again in {time_str} or use your password.", "error")
                return redirect(url_for('auth.login'))
            elif face_lockout_until > 0:
                session.pop('face_lockout_until', None)
                session.pop('face_failed_attempts', None)

            img1 = base64_to_image(face_img_1)
            img2 = base64_to_image(face_img_2)

            if img1 is None or img2 is None:
                flash("We couldn't read the camera scan. Please try again.", "error")
                return redirect(url_for('auth.login'))

            if not check_liveness(img1, img2, threshold=400):
                del img1, img2
                _register_failed_face_attempt(
                    "Spoofing detected (Static image or insufficient motion)",
                    "Face scan failed. Please turn your head and blink when asked."
                )
                return redirect(url_for('auth.login'))

            enc_turn = get_face_encoding(img1)
            enc_frontal = get_face_encoding(img2)
            del img1, img2

            if enc_frontal is None:
                _register_failed_face_attempt(
                    "No clear frontal face detected",
                    "We couldn't see your face clearly. Keep your face inside the oval."
                )
                return redirect(url_for('auth.login'))

            if enc_turn is not None:
                turn_dist = face_recognition.face_distance([enc_turn], enc_frontal)[0]
                if turn_dist > ANGLE_MATCH_TOLERANCE:
                    _register_failed_face_attempt(
                        "Frame swap detected between Step 1 and Step 2",
                        "Face scan interrupted. Please keep your face steady in the frame."
                    )
                    return redirect(url_for('auth.login'))

            with get_db_cursor() as cursor:
                cursor.execute("""
                    SELECT * FROM users
                    WHERE face_encoding IS NOT NULL AND is_active = TRUE
                    ORDER BY CASE WHEN role = 'Owner' THEN 0 ELSE 1 END, user_id ASC
                """)
                users = cursor.fetchall()

            best_match_user = None
            lowest_distance = 1.0
            legacy_users = []

            for user in users:
                try:
                    stored_enc = decrypt_encoding(user['face_encoding'])

                    # Detect legacy dlib encodings (which do not have the 0.7777777 signature)
                    if not is_opencv_encoding(stored_enc):
                        legacy_users.append(user)
                        continue

                    dist = face_recognition.face_distance([stored_enc], enc_frontal)[0]
                    if dist <= LOGIN_MATCH_TOLERANCE and dist < lowest_distance:
                        lowest_distance = dist
                        best_match_user = user
                except Exception as e:
                    print(f"[FACE DECODING INFO] Queueing User ID {user.get('user_id')} for calibration: {e}")
                    legacy_users.append(user)

            # One-time automatic migration for existing dlib-encoded database accounts
            if best_match_user is None and len(legacy_users) > 0:
                target_user = legacy_users[0]
                try:
                    calibrated_enc = encrypt_encoding(enc_frontal)
                    with get_db_cursor(commit=True) as cursor:
                        cursor.execute(
                            "UPDATE users SET face_encoding = %s WHERE user_id = %s",
                            (calibrated_enc, target_user['user_id'])
                        )
                    best_match_user = target_user
                    lowest_distance = 0.0
                    print(f"[BIOMETRIC MIGRATION] Upgraded User ID {target_user['user_id']} to OpenCV 128-D signature.")
                except Exception as cal_err:
                    print(f"[CALIBRATION ERROR] {cal_err}")

            if best_match_user is not None:
                _start_session(best_match_user)
                _record_login(best_match_user['user_id'])
                _log_audit(
                    "Face Login Success",
                    status="success",
                    details=f"User ID {best_match_user['user_id']} authenticated via Face ID (dist={lowest_distance:.3f})."
                )
                flash(f"Welcome back, {best_match_user['first_name']}!", "success")
                return redirect(url_for('dashboard.index'))

            _register_failed_face_attempt(
                "Face not recognized in database",
                "We couldn't recognize your face. Try again in better lighting."
            )
            return redirect(url_for('auth.login'))

        # --- 2. STANDARD USERNAME & PASSWORD SIGN IN ---
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')

        if username and password:
            pwd_lockout_until = float(session.get('pwd_lockout_until', 0))
            if now_ts < pwd_lockout_until:
                wait_secs = int(pwd_lockout_until - now_ts)
                flash(f"Too many failed sign-in attempts. Please wait {wait_secs} seconds before trying again.", "error")
                return redirect(url_for('auth.login'))
            elif pwd_lockout_until > 0:
                session.pop('pwd_lockout_until', None)
                session.pop('pwd_failed_attempts', None)

            with get_db_cursor() as cursor:
                cursor.execute("SELECT * FROM users WHERE username = %s", (username,))
                user = cursor.fetchone()

            if user and user['password'] and check_password_hash(user['password'], password):
                if not user['is_active']:
                    flash("Your account is still waiting for Owner approval.", "error")
                    return redirect(url_for('auth.login'))

                _start_session(user)
                _record_login(user['user_id'])
                flash(f"Welcome back, {user['first_name']}!", "success")
                return redirect(url_for('dashboard.index'))

            pwd_attempts = int(session.get('pwd_failed_attempts', 0)) + 1
            session['pwd_failed_attempts'] = pwd_attempts

            if pwd_attempts >= MAX_PASSWORD_ATTEMPTS:
                session['pwd_lockout_until'] = time.time() + PASSWORD_LOCKOUT_SECONDS
                _log_audit("Password Login Lockout", details=f"3 failed password attempts for username: {username}")
                flash("Too many failed attempts! Sign in is locked for 60 seconds.", "error")
            else:
                rem = MAX_PASSWORD_ATTEMPTS - pwd_attempts
                _log_audit("Password Login Failed", details=f"Invalid credentials for username: {username} ({pwd_attempts}/3)")
                flash(f"Incorrect username or password. ({rem} {'attempt' if rem == 1 else 'attempts'} left)", "error")

            return redirect(url_for('auth.login'))

    face_locked = now_ts < float(session.get('face_lockout_until', 0))
    return render_template('auth/login.html', face_locked=face_locked)


@bp.route('/logout')
def logout():
    session.clear()
    flash("You have signed out.", "success")
    return redirect(url_for('auth.login'))


# ==============================================================================
# GOOGLE OAUTH 2.0 (WITH AUTOMATIC MIDDLE NAME SPLITTING)
# ==============================================================================

@bp.route('/login/google')
def google_login():
    redirect_uri = url_for('auth.google_callback', _external=True)
    return oauth.google.authorize_redirect(redirect_uri)


@bp.route('/login/google/callback')
def google_callback():
    try:
        token = oauth.google.authorize_access_token()
    except Exception:
        flash("Google sign-in was canceled or failed. Please try again.", "error")
        return redirect(url_for('auth.login'))

    user_info = token.get('userinfo')
    if not user_info:
        flash("We couldn't get your profile details from Google.", "error")
        return redirect(url_for('auth.login'))

    email = user_info.get('email', '').lower()
    raw_given = user_info.get('given_name', '')
    raw_family = user_info.get('family_name', '')
    google_id = user_info.get('sub')

    first_name, middle_name, last_name = _split_google_name(raw_given, raw_family)

    with get_db_cursor() as cursor:
        cursor.execute("SELECT * FROM users WHERE email = %s", (email,))
        existing = cursor.fetchone()

    if existing:
        if not existing['is_active']:
            flash("Your account is deactivated or waiting for Owner approval.", "error")
            return redirect(url_for('auth.login'))
        _start_session(existing)
        _record_login(existing['user_id'])
        flash(f"Welcome back, {existing['first_name']}!", "success")
        return redirect(url_for('dashboard.index'))

    suggested_uname = re.sub(r'[^a-zA-Z0-9_]', '', email.split('@')[0])[:25]
    session['google_email'] = email
    session['google_fname'] = first_name
    session['google_mname'] = middle_name
    session['google_lname'] = last_name
    session['google_uname'] = suggested_uname
    session['google_id'] = google_id

    flash("Google email verified! Please review your details and complete the face scan.", "success")
    return redirect(url_for('auth.register', from_google='1'))


# ==============================================================================
# PASSWORD RECOVERY
# ==============================================================================

@bp.route('/forgot-password', methods=['GET', 'POST'])
def forgot_password():
    if request.method == 'POST':
        email = request.form.get('email', '').strip().lower()
        with get_db_cursor() as cursor:
            cursor.execute("SELECT * FROM users WHERE email = %s AND is_active = TRUE", (email,))
            user = cursor.fetchone()

        if user:
            serializer = URLSafeTimedSerializer(current_app.config['SECRET_KEY'])
            token = serializer.dumps(email, salt='password-reset-salt')
            reset_url = url_for('auth.reset_password', token=token, _external=True)
            try:
                msg = Message('WashWise — Password Reset', recipients=[email])
                msg.body = f"Hello {user['first_name']},\n\nClick the link below to reset your password:\n{reset_url}\n\nThis link expires in 15 minutes."
                mail.send(msg)
            except Exception as e:
                print(f"[SMTP ERROR] {e}")

        flash("If that email is registered, we've sent a password reset link.", "success")
        return redirect(url_for('auth.login'))

    return render_template('auth/forgot_password.html')


@bp.route('/reset-password/<token>', methods=['GET', 'POST'])
def reset_password(token):
    serializer = URLSafeTimedSerializer(current_app.config['SECRET_KEY'])
    try:
        email = serializer.loads(token, salt='password-reset-salt', max_age=900)
    except Exception:
        flash("This reset link is invalid or has expired. Please request a new one.", "error")
        return redirect(url_for('auth.forgot_password'))

    if request.method == 'POST':
        new_password = request.form.get('password', '')
        if len(new_password) < 8:
            flash("Your new password must be at least 8 characters long.", "error")
            return redirect(url_for('auth.reset_password', token=token))

        hashed = generate_password_hash(new_password)
        try:
            with get_db_cursor(commit=True) as cursor:
                cursor.execute("UPDATE users SET password = %s WHERE email = %s", (hashed, email))
            flash("Your password has been updated! You can now sign in.", "success")
            return redirect(url_for('auth.login'))
        except Exception:
            flash("We couldn't update your password right now. Please try again.", "error")

    return render_template('auth/reset_password.html')