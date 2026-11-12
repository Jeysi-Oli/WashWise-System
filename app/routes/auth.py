"""
==============================================================================
MODULE: app/routes/auth.py
DESCRIPTION: Authentication & Registration (Manual e-KYC with Audit Logging,
             Multi-Angle Liveness Verification, and 1:N Euclidean Matching).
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
    encrypt_encoding, decrypt_encoding
)
from werkzeug.security import generate_password_hash, check_password_hash
from flask_mail import Message
from itsdangerous import URLSafeTimedSerializer
import mysql.connector
import os
import uuid
import json
import numpy as np
import cv2
import face_recognition

bp = Blueprint('auth', __name__)

# Biometric distance thresholds (Lower = stricter match; dlib default is 0.60)
ID_MATCH_TOLERANCE = 0.56      # Accounts for lighting/age differences on printed Valid IDs
DUPLICATE_TOLERANCE = 0.50     # Strict check to prevent duplicate account registrations
LOGIN_MATCH_TOLERANCE = 0.54   # Optimal indoor webcam threshold paired with Global Minimum Distance
ANGLE_MATCH_TOLERANCE = 0.62   # Verifies Front, Left, and Right frames belong to the same person

ALLOWED_ID_EXTENSIONS = {'.jpg', '.jpeg', '.png'}


def _start_session(user):
    """Initializes an authenticated user session."""
    session.permanent = True
    session['user_id'] = user['user_id']
    session['first_name'] = user['first_name']
    session['last_name'] = user['last_name']
    session['role'] = user['role']


def _record_login(user_id):
    """Updates the user's last login timestamp in the database."""
    with get_db_cursor(commit=True) as cursor:
        cursor.execute("UPDATE users SET last_login_at = NOW() WHERE user_id = %s", (user_id,))


def _log_audit(action, status="failed", details=""):
    """Records failed and successful biometric/security events in the audit_log table."""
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


# ==============================================================================
# REGISTRATION & E-KYC
# ==============================================================================

@bp.route('/register', methods=['GET', 'POST'])
def register():
    with get_db_cursor() as cursor:
        cursor.execute("SELECT setting_value FROM system_settings WHERE setting_key = 'registration_open'")
        res = cursor.fetchone()
        is_open = res['setting_value'] == 'true' if res else False

    if not is_open and request.method == 'GET':
        flash("Registration is currently closed.", "error")
        return redirect(url_for('auth.login'))

    if request.method == 'GET' and request.args.get('from_google') != '1':
        for key in ('google_email', 'google_fname', 'google_lname', 'google_id'):
            session.pop(key, None)
    is_google_flow = 'google_email' in session

    if request.method == 'POST':
        if not is_open:
            flash("Registration is closed.", "error")
            return redirect(url_for('auth.login'))

        first_name = request.form.get('first_name', '').strip()
        last_name = request.form.get('last_name', '').strip()
        username = request.form.get('username', '').strip()
        requested_role = request.form.get('role', 'Staff').strip()
        if requested_role not in ('Staff', 'Owner'):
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
            flash("First name, last name, and username are required.", "error")
            return redirect(url_for('auth.register'))
        if not is_google_flow and (not email or not password or len(password) < 8):
            flash("Valid email and password (min 8 chars) are required.", "error")
            return redirect(url_for('auth.register'))

        # --- E-KYC PAYLOAD VALIDATION ---
        front_b64 = request.form.get('face_image_front')
        right_b64 = request.form.get('face_image_right')
        left_b64 = request.form.get('face_image_left')
        id_file = request.files.get('id_image')

        if not front_b64 or not right_b64 or not left_b64:
            flash("Biometric scan incomplete. Please complete all 3 angles.", "error")
            return redirect(url_for('auth.register'))

        # Validate the ID file presence and extension BEFORE decoding images into RAM
        if not id_file or id_file.filename == '':
            flash("Valid ID is required.", "error")
            return redirect(url_for('auth.register'))

        file_ext = os.path.splitext(id_file.filename)[1].lower()
        if file_ext not in ALLOWED_ID_EXTENSIONS:
            flash("Invalid ID format. Please upload a JPG or PNG image.", "error")
            return redirect(url_for('auth.register'))

        # Decode the 3 webcam frames
        img_front = base64_to_image(front_b64)
        img_right = base64_to_image(right_b64)
        img_left = base64_to_image(left_b64)

        if img_front is None or img_right is None or img_left is None:
            flash("Invalid webcam image data received.", "error")
            return redirect(url_for('auth.register'))

        # 1. Multi-Angle Liveness Check (Verify physical motion in both head turns)
        liveness_right = check_liveness(img_front, img_right, threshold=500)
        liveness_left = check_liveness(img_front, img_left, threshold=500)

        if not (liveness_right and liveness_left):
            del img_front, img_right, img_left
            _log_audit("Registration Failed", details="Spoofing detected (Insufficient multi-angle head movement).")
            flash("Spoofing detected! Insufficient head movement across scan angles.", "error")
            return redirect(url_for('auth.register'))

        # Extract 128-D encodings from all 3 angles and immediately free the OpenCV matrices
        enc_front = get_face_encoding(img_front)
        enc_right = get_face_encoding(img_right)
        enc_left = get_face_encoding(img_left)
        del img_front, img_right, img_left

        if enc_front is None or enc_right is None or enc_left is None:
            flash("Could not detect a clear face in all 3 angles. Please re-scan in good lighting.", "error")
            return redirect(url_for('auth.register'))

        # Verify that the Front, Right, and Left frames belong to the exact same person
        angle_matches = face_recognition.compare_faces(
            [enc_right, enc_left], enc_front, tolerance=ANGLE_MATCH_TOLERANCE
        )
        if not all(angle_matches):
            _log_audit("Registration Failed", details="Face inconsistency detected across the 3 scan angles.")
            flash("Biometric verification failed: The 3 scan angles did not match the same person.", "error")
            return redirect(url_for('auth.register'))

        # 2. ID Verification (Match Live Frontal Face against Uploaded Valid ID)
        id_img_stream = id_file.read()
        if not id_img_stream:
            flash("Uploaded ID file is empty.", "error")
            return redirect(url_for('auth.register'))

        np_id = np.frombuffer(id_img_stream, np.uint8)
        id_img = cv2.imdecode(np_id, cv2.IMREAD_COLOR)
        del np_id

        if id_img is None:
            flash("Could not read the uploaded ID image. Please upload a valid JPG or PNG.", "error")
            return redirect(url_for('auth.register'))

        id_encoding = get_face_encoding(id_img)
        del id_img  # Free ID matrix from RAM immediately

        if id_encoding is None:
            flash("No clear face detected on the uploaded Valid ID.", "error")
            return redirect(url_for('auth.register'))

        id_distance = face_recognition.face_distance([id_encoding], enc_front)[0]
        print(f"[REGISTER DEBUG] Username: {username} | ID Match Distance: {id_distance:.4f} (Max Allowed: {ID_MATCH_TOLERANCE})")
        if id_distance > ID_MATCH_TOLERANCE:
            _log_audit(
                "Registration Failed",
                details=f"ID Mismatch for username: {username} (dist={id_distance:.3f})"
            )
            flash("Identity mismatch! The face on the ID does not match your live scan.", "error")
            return redirect(url_for('auth.register'))

        # 3. Duplicate Face Check (Prevent one person from registering multiple accounts)
        with get_db_cursor() as cursor:
            cursor.execute("SELECT face_encoding FROM users WHERE face_encoding IS NOT NULL")
            existing_users = cursor.fetchall()

        for eu in existing_users:
            try:
                stored_enc = decrypt_encoding(eu['face_encoding'])
                dup_dist = face_recognition.face_distance([stored_enc], enc_front)[0]
                if dup_dist <= DUPLICATE_TOLERANCE:
                    _log_audit("Registration Failed", details=f"Duplicate face detected (dist={dup_dist:.3f}).")
                    flash("This face is already registered to another account.", "error")
                    return redirect(url_for('auth.register'))
            except Exception as e:
                print(f"[DUP CHECK ERROR] {e}")
                continue

        # 4. Encrypt Biometric Template & Save ID Image Safely
        try:
            encrypted_face = encrypt_encoding(enc_front)
        except Exception as e:
            print(f"[ENCRYPTION ERROR] {e}")
            flash("Internal security configuration error. Please contact the administrator.", "error")
            return redirect(url_for('auth.register'))

        hashed_password = generate_password_hash(password) if password else None

        unique_filename = f"{uuid.uuid4().hex}{file_ext}"
        upload_dir = os.path.join(current_app.root_path, '..', 'instance', 'uploads', 'ids')
        os.makedirs(upload_dir, exist_ok=True)

        id_file.seek(0)
        file_path = os.path.join(upload_dir, unique_filename)
        id_file.save(file_path)
        db_id_path = f"uploads/ids/{unique_filename}"

        # 5. Role & Approval Logic (First registered user becomes active Owner)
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
                    (first_name, last_name, email, username, password, role,
                     auth_provider, google_id, email_verified, face_encoding,
                     id_image_path, is_active)
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """, (
                    first_name, last_name, email, username, hashed_password, final_role,
                    auth_provider, google_id, email_verified, encrypted_face,
                    db_id_path, is_active
                ))

            if is_google_flow:
                for key in ('google_email', 'google_fname', 'google_lname', 'google_id'):
                    session.pop(key, None)

            _log_audit("Registration Success", status="success", details=f"User {username} registered as {final_role}.")

            if is_active:
                flash(f"Registration successful! You are registered as {final_role}.", "success")
            else:
                flash("Registration submitted! Your account is pending Owner approval.", "success")

            return redirect(url_for('auth.login'))

        except mysql.connector.Error as e:
            # Remove saved ID image if DB insertion fails (e.g., duplicate username/email)
            if os.path.exists(file_path):
                try:
                    os.remove(file_path)
                except OSError:
                    pass

            if e.errno == 1062:
                flash("Username or email already registered.", "error")
            else:
                print(f"[DB ERROR] {e}")
                flash("Server error. Please try again.", "error")
            return redirect(url_for('auth.register'))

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
# LOGIN (STANDARD CREDENTIALS & 1:N BIOMETRIC FACE ID)
# ==============================================================================

@bp.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        # --- 1. FACIAL BIOMETRIC LOGIN ---
        face_img_1 = request.form.get('face_image_login_1')  # Step 1: Head Turn Frame
        face_img_2 = request.form.get('face_image_login_2')  # Step 2: Frontal Post-Blink Frame

        if face_img_1 and face_img_2:
            img1 = base64_to_image(face_img_1)
            img2 = base64_to_image(face_img_2)

            if img1 is None or img2 is None:
                flash("Invalid image data received from camera.", "error")
                return redirect(url_for('auth.login'))

            # Check motion between Step 1 (turned head) and Step 2 (centered head)
            if not check_liveness(img1, img2, threshold=400):
                del img1, img2
                _log_audit("Face Login Failed", details="Spoofing detected (Static image or insufficient motion).")
                flash("Spoofing detected! Please complete the head turn and blink challenge.", "error")
                return redirect(url_for('auth.login'))

            # Extract encodings from BOTH frames and release OpenCV images from memory
            enc_turn = get_face_encoding(img1)
            enc_frontal = get_face_encoding(img2)
            del img1, img2

            # CRITICAL: Use enc_frontal (img2) for database matching because dlib is most accurate on frontal faces
            if enc_frontal is None:
                flash("No clear frontal face detected. Please align your face inside the oval guide.", "error")
                return redirect(url_for('auth.login'))

            # Verify that the person in Step 1 (turn frame) is the same person in Step 2 (frontal frame)
            if enc_turn is not None:
                turn_dist = face_recognition.face_distance([enc_turn], enc_frontal)[0]
                print(f"[FACE LOGIN DEBUG] Step 1 vs Step 2 Consistency Distance: {turn_dist:.4f}")
                if turn_dist > ANGLE_MATCH_TOLERANCE:
                    _log_audit("Face Login Failed", details="Frame swap detected between Step 1 and Step 2.")
                    flash("Biometric verification failed: Inconsistent face across scan steps.", "error")
                    return redirect(url_for('auth.login'))

            with get_db_cursor() as cursor:
                cursor.execute("SELECT * FROM users WHERE face_encoding IS NOT NULL")
                users = cursor.fetchall()

            print(f"[FACE LOGIN DEBUG] Comparing scan against {len(users)} registered user(s)...")

            # 1:N Identification: Find the user with the GLOBAL MINIMUM Euclidean distance
            best_match_user = None
            lowest_distance = 1.0

            for user in users:
                try:
                    stored_enc = decrypt_encoding(user['face_encoding'])
                    dist = face_recognition.face_distance([stored_enc], enc_frontal)[0]
                    print(f"  -> User ID {user['user_id']} ({user['username']}): Euclidean Distance = {dist:.4f} (Threshold <= {LOGIN_MATCH_TOLERANCE})")
                    if dist <= LOGIN_MATCH_TOLERANCE and dist < lowest_distance:
                        lowest_distance = dist
                        best_match_user = user
                except Exception as e:
                    print(f"[FACE LOGIN MATCH ERROR] User ID {user.get('user_id')}: {e}")
                    continue

            if best_match_user is not None:
                if not best_match_user['is_active']:
                    flash("Your account is pending Owner approval.", "error")
                    return redirect(url_for('auth.login'))

                _start_session(best_match_user)
                _record_login(best_match_user['user_id'])
                _log_audit(
                    "Face Login Success",
                    status="success",
                    details=f"User ID {best_match_user['user_id']} authenticated via Face ID (dist={lowest_distance:.3f})."
                )
                flash(f"Welcome back, {best_match_user['first_name']}! Face Login successful.", "success")
                return redirect(url_for('public.index'))

            _log_audit("Face Login Failed", details="Face not recognized in database.")
            flash("Face not recognized. Please try standard login or re-scan in better lighting.", "error")
            return redirect(url_for('auth.login'))

        # --- 2. STANDARD USERNAME & PASSWORD LOGIN ---
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')

        if username and password:
            with get_db_cursor() as cursor:
                cursor.execute("SELECT * FROM users WHERE username = %s", (username,))
                user = cursor.fetchone()

            if user and user['password'] and check_password_hash(user['password'], password):
                if not user['is_active']:
                    flash("Your account is pending Owner approval.", "error")
                    return redirect(url_for('auth.login'))

                _start_session(user)
                _record_login(user['user_id'])
                flash("Login successful!", "success")
                return redirect(url_for('public.index'))

            _log_audit("Password Login Failed", details=f"Invalid credentials for username: {username}")
            flash("Invalid username or password.", "error")
            return redirect(url_for('auth.login'))

    return render_template('auth/login.html')


@bp.route('/logout')
def logout():
    session.clear()
    flash("You have been securely logged out.", "success")
    return redirect(url_for('auth.login'))


# ==============================================================================
# GOOGLE OAUTH 2.0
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
        flash("Google authentication failed.", "error")
        return redirect(url_for('auth.login'))

    user_info = token.get('userinfo')
    if not user_info:
        flash("Google did not return user info.", "error")
        return redirect(url_for('auth.login'))

    email = user_info.get('email', '').lower()
    first_name = user_info.get('given_name', '')
    last_name = user_info.get('family_name', '')
    google_id = user_info.get('sub')

    with get_db_cursor() as cursor:
        cursor.execute("SELECT * FROM users WHERE email = %s", (email,))
        existing = cursor.fetchone()

    if existing:
        if not existing['is_active']:
            flash("Account deactivated or pending approval.", "error")
            return redirect(url_for('auth.login'))
        _start_session(existing)
        _record_login(existing['user_id'])
        flash(f"Welcome back, {existing['first_name']}!", "success")
        return redirect(url_for('public.index'))

    session['google_email'] = email
    session['google_fname'] = first_name
    session['google_lname'] = last_name
    session['google_id'] = google_id

    flash("Google verified. Please complete your registration details.", "success")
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
                msg.body = f"Hello {user['first_name']},\n\nReset link: {reset_url}\n\nExpires in 15 minutes."
                mail.send(msg)
            except Exception as e:
                print(f"[SMTP ERROR] {e}")

        flash("If registered, you will receive a reset link.", "success")
        return redirect(url_for('auth.login'))

    return render_template('auth/forgot_password.html')


@bp.route('/reset-password/<token>', methods=['GET', 'POST'])
def reset_password(token):
    serializer = URLSafeTimedSerializer(current_app.config['SECRET_KEY'])
    try:
        email = serializer.loads(token, salt='password-reset-salt', max_age=900)
    except Exception:
        flash("Reset link invalid or expired.", "error")
        return redirect(url_for('auth.forgot_password'))

    if request.method == 'POST':
        new_password = request.form.get('password', '')
        if len(new_password) < 8:
            flash("Password must be 8+ chars.", "error")
            return redirect(url_for('auth.reset_password', token=token))

        hashed = generate_password_hash(new_password)
        try:
            with get_db_cursor(commit=True) as cursor:
                cursor.execute("UPDATE users SET password = %s WHERE email = %s", (hashed, email))
            flash("Password updated. Log in now.", "success")
            return redirect(url_for('auth.login'))
        except Exception:
            flash("Failed to update password.", "error")

    return render_template('auth/reset_password.html')