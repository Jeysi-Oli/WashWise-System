from flask import render_template, request, redirect, url_for, session, flash
from app import app
from app import get_db_connection
from werkzeug.security import generate_password_hash, check_password_hash
import base64
import numpy as np
import cv2
import face_recognition
import json
import mysql.connector
from app import oauth
from functools import wraps
from flask_mail import Message
from itsdangerous import URLSafeTimedSerializer
from app import mail

# Token Generator
serializer = URLSafeTimedSerializer(app.secret_key)

def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            flash("Unauthorized access. Please login first.", "error")
            return redirect(url_for('login'))
        return f(*args, **kwargs)
    return decorated_function

@app.route('/')
@login_required
def index():
    return render_template('index.html')

@app.route('/customer', methods=['GET', 'POST'])
@login_required
def customer():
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

    cursor.execute("SELECT * FROM Customers ORDER BY created_at DESC")
    all_customers = cursor.fetchall()
    
    cursor.close()
    conn.close()

    return render_template('customer.html', customers=all_customers)

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        first_name = request.form['first_name']
        middle_name = request.form.get('middle_name', '')
        last_name = request.form['last_name']
        email = request.form['email']  # <-- Bagong field para sa email
        username = request.form['username']
        password = request.form['password']
        role = request.form['role']
        
        # 1. Kunin ang Base64 image na galing sa webcam
        face_image_data = request.form.get('face_image_data')
        face_encoding_str = None # Default na walang mukha

        # 2. AI Processing: Kung may ipinasang picture ang user
        if face_image_data:
            try:
                # Tanggalin ang header ng Base64 ("data:image/jpeg;base64,")
                encoded_data = face_image_data.split(',')[1]
                decoded_data = base64.b64decode(encoded_data)
                
                # I-convert ang data papunta sa format na nababasa ng OpenCV
                np_arr = np.frombuffer(decoded_data, np.uint8)
                img = cv2.imdecode(np_arr, cv2.IMREAD_COLOR)
                
                # Kailangan ng face_recognition ang RGB format (Ang OpenCV ay BGR)
                rgb_img = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
                
                # Hanapin ang mukha at kunin ang encodings
                encodings = face_recognition.face_encodings(rgb_img)
                
                if len(encodings) > 0:
                    # Kung may nakitang mukha, i-convert ang array sa JSON string para ma-save sa MySQL
                    face_encoding_str = json.dumps(encodings[0].tolist())
                else:
                    flash("Registration failed: Walang nakitang mukha sa picture. Please try again.", "error")
                    return redirect(url_for('register'))
                    
            except Exception as e:
                print(f"Error processing face: {e}")
                flash("Error processing facial data. Please try again.", "error")
                return redirect(url_for('register'))
        else:
            flash("Registration failed: Face scan is required for e-KYC.", "error")
            return redirect(url_for('register'))

        # Secure Password Hashing
        hashed_password = generate_password_hash(password)

        conn = get_db_connection()
        cursor = conn.cursor()
        
        try:
            sql = """INSERT INTO Users 
                     (first_name, middle_name, last_name, email, username, password, role, face_encoding) 
                     VALUES (%s, %s, %s, %s, %s, %s, %s, %s)"""
            cursor.execute(sql, (first_name, middle_name, last_name, email, username, hashed_password, role, face_encoding_str))
            conn.commit()
            
            # --- BAGONG CODE: Linisin ang temporary Google data ---
            session.pop('google_email', None)
            session.pop('google_fname', None)
            session.pop('google_lname', None)
            # ------------------------------------------------------
            
            flash("Registration and Face Scan successful! You can now log in.", "success")
            return redirect(url_for('login'))
            
        except mysql.connector.errors.IntegrityError as e:
            # Sasaluhin nito kung may kapareho nang Username o Email sa Database
            print(f"Integrity Error: {e}")
            flash("Registration failed. Username or Email already exists.", "error")
            return redirect(url_for('register'))
            
        except Exception as e:
            # Sasaluhin nito ang iba pang unexpected system/database errors
            print(f"Error during database insertion: {e}")
            flash("An unexpected error occurred. Please try again.", "error")
            return redirect(url_for('register'))
            
        finally:
            cursor.close()
            conn.close()

    return render_template('register.html')

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        # Titingnan natin kung saan nanggaling ang request (Face ID ba o Username/Password)
        face_image_login = request.form.get('face_image_login')
        username = request.form.get('username')
        password = request.form.get('password')

        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)

        # =============== AI FACIAL RECOGNITION LOGIN ===============
        if face_image_login:
            try:
                # 1. Decode ang selfie mula sa webcam
                encoded_data = face_image_login.split(',')[1]
                decoded_data = base64.b64decode(encoded_data)
                np_arr = np.frombuffer(decoded_data, np.uint8)
                img = cv2.imdecode(np_arr, cv2.IMREAD_COLOR)
                rgb_img = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)

                # 2. Hanapin ang mukha sa picture
                unknown_encodings = face_recognition.face_encodings(rgb_img)

                if len(unknown_encodings) > 0:
                    unknown_encoding = unknown_encodings[0]

                    # 3. Kunin ang lahat ng users sa database na may naka-save na mukha
                    cursor.execute("SELECT * FROM Users WHERE face_encoding IS NOT NULL")
                    users = cursor.fetchall()

                    match_found = False
                    for user in users:
                        # I-convert ang JSON string mula sa database pabalik sa AI array
                        known_encoding = np.array(json.loads(user['face_encoding']))
                        
                        # I-compare ang dalawang mukha (tolerance=0.5 para strict at secure)
                        results = face_recognition.compare_faces([known_encoding], unknown_encoding, tolerance=0.5)
                        
                        if results[0]: # Kapag nag-match!
                            session['user_id'] = user['user_id']
                            session['first_name'] = user['first_name']
                            session['last_name'] = user['last_name']
                            session['role'] = user['role']
                            match_found = True
                            
                            flash(f"Welcome back, {user['first_name']}! Logged in via Face ID.", "success")
                            return redirect(url_for('index'))

                    if not match_found:
                        flash("Face not recognized. Please try again or use your password.", "error")
                        return redirect(url_for('login'))
                else:
                    flash("No face detected in the frame. Please align your face clearly.", "error")
                    return redirect(url_for('login'))

            except Exception as e:
                print(f"Face login error: {e}")
                flash("Error processing facial recognition. Please try again.", "error")
                return redirect(url_for('login'))
            finally:
                cursor.close()
                conn.close()

        # =============== STANDARD USERNAME & PASSWORD LOGIN ===============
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
                flash("Invalid username or password. Please try again.", "error")
                return redirect(url_for('login'))

    return render_template('login.html')

    return render_template('login.html')

@app.route('/orders', methods=['GET', 'POST'])
@login_required
def orders():
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    if request.method == 'POST':
        customer_id = request.form['customer_id']
        service_id = request.form['service_id']
        weight_kg = request.form['weight_kg']
        total_amount = request.form['total_amount']
        
        sql = """INSERT INTO Orders (customer_id, user_id, service_id, weight_kg, total_amount, status) 
                 VALUES (%s, %s, %s, %s, %s, 'pending')"""
        val = (customer_id, 1, service_id, weight_kg, total_amount)
        
        cursor.execute(sql, val)
        conn.commit()
        return redirect(url_for('orders'))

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
    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)
    cursor.execute("SELECT * FROM Services WHERE is_active = TRUE")
    laundry_services = cursor.fetchall()
    cursor.close()
    conn.close()
    return render_template('services.html', services_data=laundry_services)

@app.route('/login/google')
def google_login():
    # Ipapasa natin ang user sa official Google Login Page
    redirect_uri = url_for('google_callback', _external=True)
    return oauth.google.authorize_redirect(redirect_uri)

@app.route('/login/google/callback')
def google_callback():
    # Sasaluhin natin ang VIP Pass (Token) mula sa Google
    token = oauth.google.authorize_access_token()
    user_info = token.get('userinfo')
    
    if not user_info:
        flash("Failed to fetch user info from Google.", "error")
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
        # SCENARIO A: Ang user ay may existing account na at nakapag-Face Scan na dati
        session['user_id'] = user['user_id']
        session['first_name'] = user['first_name']
        session['last_name'] = user['last_name']
        session['role'] = user['role']
        flash(f"Login successful! Welcome back, {first_name}.", "success")
        return redirect(url_for('index'))
    else:
        # SCENARIO B: Bago ang user (E-KYC Requirement)
        # Ise-save muna natin ang data sa session para hindi na nila i-type ulit sa form
        session['google_email'] = email
        session['google_fname'] = first_name
        session['google_lname'] = last_name
        
        flash("Google Account verified! Please complete your Face Scan to finish creating your account.", "success")
        return redirect(url_for('register'))

@app.route('/forgot-password', methods=['GET', 'POST'])
def forgot_password():
    if request.method == 'POST':
        email = request.form.get('email')
        
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)
        cursor.execute("SELECT * FROM Users WHERE email = %s", (email,))
        user = cursor.fetchone()
        cursor.close()
        conn.close()

        # Security Best Practice: Kahit walang user, same message ang ibabato
        # para maiwasan ang "Account Enumeration" (pag-hula ng hackers sa mga emails)
        if user:
            # 1. Gumawa ng secure token gamit ang email
            token = serializer.dumps(email, salt='password-reset-salt')
            
            # 2. Buuin ang reset link
            reset_url = url_for('reset_password', token=token, _external=True)
            
            # 3. I-setup ang email na ipapadala
            msg = Message('Ma-PaLABA: Password Reset Request',
                          recipients=[email])
            msg.body = f"Hello {user['first_name']},\n\nClick the link below to reset your password. This link is valid for 15 minutes.\n\n{reset_url}\n\nIf you did not make this request, please ignore this email."
            
            # 4. I-send ang email
            try:
                mail.send(msg)
            except Exception as e:
                print(f"Email error: {e}")
                
        flash("If your email is registered, you will receive a password reset link shortly.", "success")
        return redirect(url_for('login'))
        
    return render_template('forgot_password.html')

@app.route('/reset-password/<token>', methods=['GET', 'POST'])
def reset_password(token):
    try:
        # I-verify kung valid pa ang token (max_age=900 seconds = 15 mins)
        email = serializer.loads(token, salt='password-reset-salt', max_age=900)
    except:
        flash("The password reset link is invalid or has expired. Please try again.", "error")
        return redirect(url_for('forgot_password'))

    if request.method == 'POST':
        new_password = request.form.get('password')
        hashed_password = generate_password_hash(new_password)

        conn = get_db_connection()
        cursor = conn.cursor()
        
        try:
            # I-update ang password sa database
            cursor.execute("UPDATE Users SET password = %s WHERE email = %s", (hashed_password, email))
            conn.commit()
            flash("Your password has been securely updated! You can now log in.", "success")
            return redirect(url_for('login'))
        except Exception as e:
            print(f"Error updating password: {e}")
            flash("Failed to update password. Please try again.", "error")
        finally:
            cursor.close()
            conn.close()

    return render_template('reset_password.html')

@app.route('/logout')
def logout():
    session.clear()
    flash("You have been successfully logged out.", "success")
    return redirect(url_for('login'))