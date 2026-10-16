from flask import Flask
import mysql.connector

app = Flask(__name__)

app.secret_key = 'washwise_super_secret_key_2026'

app.config['DB_HOST'] = 'localhost'
app.config['DB_USER'] = 'root'
app.config['DB_PASSWORD'] = 'Admin@Database' 
app.config['DB_NAME'] = 'washwise_db'

def get_db_connection():
    return mysql.connector.connect(
        host=app.config['DB_HOST'],
        user=app.config['DB_USER'],
        password=app.config['DB_PASSWORD'],
        database=app.config['DB_NAME']
    )

from app import routes