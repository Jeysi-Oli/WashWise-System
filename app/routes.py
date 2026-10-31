<<<<<<< HEAD
<<<<<<< HEAD
from flask import render_template
from app import app
=======
from flask import render_template, request, redirect, url_for
from app import app
from app import get_db_connection 
>>>>>>> origin/backend
=======
from flask import render_template, request, redirect, url_for
from app import app
from app import get_db_connection 
>>>>>>> 1d8361e4edbb5e96634fc02cd21a3b49b929b961

@app.route('/')
def index():
    return render_template('index.html')

<<<<<<< HEAD
<<<<<<< HEAD
@app.route('/customer')
def customer():
    return render_template('customer.html')
=======
=======
>>>>>>> 1d8361e4edbb5e96634fc02cd21a3b49b929b961
@app.route('/customer', methods=['GET', 'POST'])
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
<<<<<<< HEAD
>>>>>>> origin/backend
=======
>>>>>>> 1d8361e4edbb5e96634fc02cd21a3b49b929b961

@app.route('/login')
def login():
    return render_template('login.html')

<<<<<<< HEAD
<<<<<<< HEAD
@app.route('/orders')
def orders():
    return render_template('orders.html')

@app.route('/payments')
def payments():
    return render_template('payments.html')

@app.route('/services')
def services():
    return render_template('services.html')
=======
=======
>>>>>>> 1d8361e4edbb5e96634fc02cd21a3b49b929b961
@app.route('/orders', methods=['GET', 'POST'])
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
def services():
    conn = get_db_connection()
    
    cursor = conn.cursor(dictionary=True)
    
    cursor.execute("SELECT * FROM Services WHERE is_active = TRUE")
    
    laundry_services = cursor.fetchall()
    
    cursor.close()
    conn.close()
    
    return render_template('services.html', services_data=laundry_services)
<<<<<<< HEAD
>>>>>>> origin/backend
=======
>>>>>>> 1d8361e4edbb5e96634fc02cd21a3b49b929b961
