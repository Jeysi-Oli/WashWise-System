# ==============================================================================
# MODULE: routes.py (Application Routing & Business Logic)
# DESCRIPTION: Defines all endpoint behaviors, request handling, database 
# transactions, and integrations (OAuth 2.0, Mail, AI Biometrics) for WashWise.
# ==============================================================================

from flask import render_template, request, redirect, url_for, session, flash
from app import app, get_db_connection, oauth, mail
from werkzeug.security import generate_password_hash, check_password_hash
from functools import wraps
from flask_mail import Message
from itsdangerous import URLSafeTimedSerializer
import base64
import numpy as np
import cv2
import face_recognition
import json
import mysql.connector

# ==========================================
# SYSTEM CONFIGURATION & MIDDLEWARE
# ==========================================

# Cryptographic Token Generator for Secure Links (e.g., Password Recovery)
serializer = URLSafeTimedSerializer(app.secret_key)

def login_required(f):
    """
    Security Middleware (Decorator): Intercepts unauthorized route access.
    Redirects unauthenticated traffic back to the login gateway.
    """
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            flash("Unauthorized access. Please log in first.", "error")
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return decorated_function


# ==========================================
# CORE APPLICATION ROUTES (DASHBOARD & DATA)
# ==========================================

@app.route('/')
@login_required
def index():
    """Renders the main system dashboard for authenticated users."""
    return render_template('index.html')


@app.route('/customer', methods=['GET', 'POST'])
@login_required
def customer():
    """
    Handles Customer Management.
    GET: Retrieves and displays all registered customers.
    POST: Processes new customer registration.
    """
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    if request.method == 'POST':
        first_name = request.form['first_name']
        middle_name = request.form['middle_name']
        last_name = request.form['last_name']
        contact_number = request.form['contact_number']
        address = request.form['address']

        sql = """INSERT INTO Customers (first_name, last_name, middle_name, contact_number, address) 
                 VALUES (%s, %s, %s, %s, %s)"""
        val = (first_name, last_name, middle_name, contact_number, address)
        cursor.execute(sql, val)
        conn.commit()
        
        return redirect(url_for('customer'))

    # Fetch existing customers
    cursor.execute("SELECT * FROM Customers ORDER BY created_at DESC")
    all_customers = cursor.fetchall()
    
    cursor.close()
    conn.close()

    return render_template('customer.html', customers=all_customers)


@app.route('/orders', methods=['GET', 'POST'])
@login_required
def orders():
    """
    Handles Order Management.
    GET: Populates dropdowns (Customers, Services) and lists active orders.
    POST: Creates a new transaction order bound to a customer and service.
    """
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    if request.method == 'POST':
        customer_id = request.form['customer_id']
        service_id = request.form['service_id']
        weight_kg = request.form['weight_kg']
        total_amount = request.form['total_amount']
        
        sql = """INSERT INTO Orders (customer_id, user_id, service_id, weight_kg, total_amount, status) 
                 VALUES (%s, %s, %s, %s, %s, 'pending')"""
        # Note: user_id is temporarily hardcoded to 1 for transaction initialization
        val = (customer_id, 1, service_id, weight_kg, total_amount)
        
        cursor.execute(sql, val)
        conn.commit()
        return redirect(url_for('orders'))

    # Fetch lookup tables and order history
    cursor.execute("SELECT * FROM Customers ORDER BY last_name ASC")
    customers_list = cursor.fetchall()

    cursor.execute("SELECT * FROM Services WHERE is_active = TRUE")
    services_list = cursor.fetchall()

    order_query = """
        SELECT o.order_id, c.first_name, c.last_name, s.service_name, o.weight_kg, o.total_amount, o.status 
        FROM Orders o
        JOIN Customers c ON o.customer_id = c.customer_id
        JOIN Services s ON o.service_id = s.service_id
        ORDER BY o.created_at DESC
    """
    cursor.execute(order_query)
    orders_list = cursor.fetchall()

    cursor.close()
    conn.close()

    return render_template('orders.html', customers=customers_list, services=services_list, orders=orders_list)


@app.route('/payments', methods=['GET', 'POST'])
@login_required
def payments():
    """
    Handles Payment Processing.
    GET: Retrieves pending orders for payment assignment and payment history.
    POST: Processes payment execution and updates the associated order status.
    """
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    if request.method == 'POST':
        order_id = request.form['order_id']
        payment_method = request.form['payment_method']
        
        sql_payment = """INSERT INTO Payments (order_id, payment_method, payment_status, paid_at) 
                         VALUES (%s, %s, 'paid', NOW())"""
        cursor.execute(sql_payment, (order_id, payment_method))
        
        sql_order = "UPDATE Orders SET status = 'completed' WHERE order_id = %s"
        cursor.execute(sql_order, (order_id,))
        
        conn.commit()
        return redirect(url_for('payments'))

    # Fetch transactional data arrays
    cursor.execute("""
        SELECT o.order_id, c.first_name, c.last_name, o.total_amount 
        FROM Orders o
        JOIN Customers c ON o.customer_id = c.customer_id
        WHERE o.status != 'completed'
    """)
    pending_orders = cursor.fetchall()

    cursor.execute("""
        SELECT p.payment_id, o.order_id, c.first_name, c.last_name, o.total_amount, p.payment_method, p.paid_at
        FROM Payments p
        JOIN Orders o ON p.order_id = o.order_id
        JOIN Customers c ON o.customer_id = c.customer_id
        ORDER BY p.paid_at DESC
    """)
    payments_list = cursor.fetchall()

    cursor.close()
    conn.close()

    return render_template('payments.html', pending_orders=pending_orders, payments=payments_list)


@app.route('/services')
@login_required
def services():
    """Displays all active laundry services available in the system."""
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT * FROM Services WHERE is_active = TRUE")
    laundry_services = cursor.fetchall()
    cursor.close()
    conn.close()
    return render_template('services.html', services_data=laundry_services)


# ==========================================
# IDENTITY, AUTHENTICATION, & E-KYC ROUTING
# ==========================================

@app.route('/register', methods=['GET', 'POST'])
def register():
    """
    Handles user provisioning and mandatory biometric (e-KYC) acquisition.
    Requires successful facial detection before database insertion.
    """
    if request.method == 'POST':
        first_name = request.form['first_name']
        middle_name = request.form.get('middle_name', '')
        last_name = request.form['last_name']
        email = request.form['email']
        username = request.form['username']
        password = request.form['password']
        role = request.form['role']
        
        # Extract the Base64 image payload from the hidden input field
        face_image_data = request.form.get('face_image_data')
        face_encoding_str = None 

        # --- BIOMETRIC VALIDATION LAYER ---
        if face_image_data:
            try:
                # Strip metadata header and decode the payload
                encoded_data = face_image_data.split(',')[1]
                decoded_data = base64.b64decode(encoded_data)
                
                # Transform to OpenCV compatibility matrices
                np_arr = np.frombuffer(decoded_data, np.uint8)
                img = cv2.imdecode(np_arr, cv2.IMREAD_COLOR)
                rgb_img = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
                
                # Execute facial detection and encoding generation
                encodings = face_recognition.face_encodings(rgb_img)
                
                if len(encodings) > 0:
                    # Serialize the primary encoding to JSON for persistent storage
                    face_encoding_str = json.dumps(encodings[0].tolist())
                else:
                    flash("Registration failed: No face detected. Please ensure clear visibility.", "error")
                    return redirect(url_for('register'))
                    
            except Exception as e:
                print(f"Facial Processing Error: {e}")
                flash("An unexpected error occurred during biometric analysis. Please try again.", "error")
                return redirect(url_for('register'))
        else:
            flash("Registration failed: Biometric Face Scan is mandatory for e-KYC compliance.", "error")
            return redirect(url_for('register'))

        # Secure password hashing via SHA-256
        hashed_password = generate_password_hash(password)

        conn = get_db_connection()
        cursor = conn.cursor()
        
        try:
            # Execute database insertion
            sql = """INSERT INTO Users 
                     (first_name, middle_name, last_name, email, username, password, role, face_encoding) 
                     VALUES (%s, %s, %s, %s, %s, %s, %s, %s)"""
            cursor.execute(sql, (first_name, middle_name, last_name, email, username, hashed_password, role, face_encoding_str))
            conn.commit()
            
            # Flush temporary Google OAuth attributes post-registration
            session.pop('google_email', None)
            session.pop('google_fname', None)
            session.pop('google_lname', None)
            
            flash("Registration and e-KYC verification successful! You may now log in.", "success")
            return redirect(url_for('login'))
            
        except mysql.connector.errors.IntegrityError as e:
            print(f"Database Integrity Violation: {e}")
            flash("Registration failed: The requested username or email is already registered.", "error")
            return redirect(url_for('register'))
            
        except Exception as e:
            print(f"Critical System Error: {e}")
            flash("An internal server error occurred. Please contact the administrator.", "error")
            return redirect(url_for('register'))
            
        finally:
            cursor.close()
            conn.close()

    return render_template('register.html')


@app.route('/login', methods=['GET', 'POST'])
def login():
    """
    Multi-modal Authentication Gateway.
    Supports Standard Credentials (Username/Password) and Biometric (Face ID) authentication.
    """
    if request.method == 'POST':
        face_image_login = request.form.get('face_image_login')
        username = request.form.get('username')
        password = request.form.get('password')

        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)

        # --- MODALITY 1: BIOMETRIC AUTHENTICATION ---
        if face_image_login:
            try:
                # Decode live webcam transmission
                encoded_data = face_image_login.split(',')[1]
                decoded_data = base64.b64decode(encoded_data)
                np_arr = np.frombuffer(decoded_data, np.uint8)
                img = cv2.imdecode(np_arr, cv2.IMREAD_COLOR)
                rgb_img = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)

                # Acquire encoding of the live subject
                unknown_encodings = face_recognition.face_encodings(rgb_img)

                if len(unknown_encodings) > 0:
                    unknown_encoding = unknown_encodings[0]

                    # Retrieve all registered biometric templates
                    cursor.execute("SELECT * FROM Users WHERE face_encoding IS NOT NULL")
                    users = cursor.fetchall()

                    match_found = False
                    for user in users:
                        known_encoding = np.array(json.loads(user['face_encoding']))
                        
                        # Strict validation parameter (tolerance=0.5) against False Acceptance
                        results = face_recognition.compare_faces([known_encoding], unknown_encoding, tolerance=0.5)
                        
                        if results[0]:
                            session['user_id'] = user['user_id']
                            session['first_name'] = user['first_name']
                            session['last_name'] = user['last_name']
                            session['role'] = user['role']
                            match_found = True
                            
                            flash(f"Welcome back, {user['first_name']}! Biometric login successful.", "success")
                            return redirect(url_for('index'))

                    if not match_found:
                        flash("Biometric match failed. Please adjust your lighting or use standard credentials.", "error")
                        return redirect(url_for('login'))
                else:
                    flash("No face detected in the frame. Please align with the camera.", "error")
                    return redirect(url_for('login'))

            except Exception as e:
                print(f"Biometric Validation Error: {e}")
                flash("An error occurred during facial processing.", "error")
                return redirect(url_for('login'))
            finally:
                cursor.close()
                conn.close()

        # --- MODALITY 2: STANDARD CREDENTIALS ---
        elif username and password:
            cursor.execute("SELECT * FROM Users WHERE username = %s", (username,))
            user = cursor.fetchone()
            cursor.close()
            conn.close()

            if user and check_password_hash(user['password'], password):
                session['user_id'] = user['user_id']
                session['first_name'] = user['first_name']
                session['last_name'] = user['last_name']
                session['role'] = user['role']
                flash("Login successful!", "success")
                return redirect(url_for('index'))
            else:
                flash("Invalid credentials provided. Please try again.", "error")
                return redirect(url_for('login'))

    return render_template('login.html')


@app.route('/logout')
def logout():
    """Destroys current session attributes and securely logs the user out."""
    session.clear()
    flash("You have been securely logged out.", "success")
    return redirect(url_for('login'))


# ==========================================
# THIRD-PARTY OAUTH INTEGRATION (GOOGLE)
# ==========================================

@app.route('/login/google')
def google_login():
    """Redirects the client to the official Google OAuth 2.0 authorization endpoint."""
    redirect_uri = url_for('google_callback', _external=True)
    return oauth.google.authorize_redirect(redirect_uri)


@app.route('/login/google/callback')
def google_callback():
    """
    Intercepts and processes the OAuth authorization token from Google.
    Routes existing users to the dashboard and new users to e-KYC onboarding.
    """
    token = oauth.google.authorize_access_token()
    user_info = token.get('userinfo')
    
    if not user_info:
        flash("System failed to negotiate identity with Google.", "error")
        return redirect(url_for('login'))

    email = user_info.get('email')
    first_name = user_info.get('given_name')
    last_name = user_info.get('family_name')

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT * FROM Users WHERE email = %s", (email,))
    user = cursor.fetchone()
    cursor.close()
    conn.close()

    if user:
        # SCENARIO A: Authenticate existing user with a registered biometric profile.
        session['user_id'] = user['user_id']
        session['first_name'] = user['first_name']
        session['last_name'] = user['last_name']
        session['role'] = user['role']
        flash(f"OAuth validation successful. Welcome back, {first_name}!", "success")
        return redirect(url_for('index'))
    else:
        # SCENARIO B: Provision temporary session data for new user e-KYC onboarding.
        session['google_email'] = email
        session['google_fname'] = first_name
        session['google_lname'] = last_name
        
        flash("Google Identity verified! Please finalize your account via mandatory Face Scan.", "success")
        return redirect(url_for('register'))


# ==========================================
# PASSWORD RECOVERY MODULE
# ==========================================

@app.route('/forgot-password', methods=['GET', 'POST'])
def forgot_password():
    """
    Initiates the secure password recovery flow. 
    Generates a time-sensitive token and dispatches an email via SMTP.
    """
    if request.method == 'POST':
        email = request.form.get('email')
        
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)
        cursor.execute("SELECT * FROM Users WHERE email = %s", (email,))
        user = cursor.fetchone()
        cursor.close()
        conn.close()

        # SECURITY HEURISTIC: Emit a uniform response regardless of account existence 
        # to prevent malicious account enumeration attacks.
        if user:
            # Generate cryptographic token bound to the specific user's email
            token = serializer.dumps(email, salt='password-reset-salt')
            
            # Construct the absolute URL endpoint for recovery
            reset_url = url_for('reset_password', token=token, _external=True)
            
            # Formulate and dispatch the SMTP payload
            msg = Message('WashWise Security: Password Reset Request', recipients=[email])
            msg.body = f"Hello {user['first_name']},\n\nClick the secure link below to reset your password. This link will strictly expire in 15 minutes.\n\n{reset_url}\n\nIf you did not request this action, you may safely ignore this email."
            
            try:
                mail.send(msg)
            except Exception as e:
                print(f"SMTP Dispatch Error: {e}")
                
        flash("If your email is registered, you will receive a secure reset link shortly.", "success")
        return redirect(url_for('login'))
        
    return render_template('forgot_password.html')


@app.route('/reset-password/<token>', methods=['GET', 'POST'])
def reset_password(token):
    """
    Validates the cryptographic recovery token and executes the password reset logic.
    Enforces a strict 15-minute (900 seconds) temporal window.
    """
    try:
        # Verify token integrity and age limitations
        email = serializer.loads(token, salt='password-reset-salt', max_age=900)
    except:
        flash("The reset token is either invalid, tampered with, or has expired. Request a new link.", "error")
        return redirect(url_for('forgot_password'))

    if request.method == 'POST':
        new_password = request.form.get('password')
        hashed_password = generate_password_hash(new_password)

        conn = get_db_connection()
        cursor = conn.cursor()
        
        try:
            # Commit the newly hashed credentials to the database
            cursor.execute("UPDATE Users SET password = %s WHERE email = %s", (hashed_password, email))
            conn.commit()
            flash("Your credentials have been securely updated! You may now authenticate.", "success")
            return redirect(url_for('login'))
        except Exception as e:
            print(f"Credential Update Error: {e}")
            flash("System failed to register new credentials. Please try again.", "error")
        finally:
            cursor.close()
            conn.close()

    return render_template('reset_password.html')