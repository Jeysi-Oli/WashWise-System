from flask import render_template
from app import app

@app.route('/')
def index():
    return render_template('index.html')

@app.route('/customer')
def customer():
    return render_template('customer.html')

@app.route('/login')
def login():
    return render_template('login.html')

@app.route('/orders')
def orders():
    return render_template('orders.html')

@app.route('/payments')
def payments():
    return render_template('payments.html')

@app.route('/services')
def services():
    return render_template('services.html')