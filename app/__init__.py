from flask import Flask
<<<<<<< HEAD
<<<<<<< HEAD

app = Flask(_name_)
=======
=======
>>>>>>> 1d8361e4edbb5e96634fc02cd21a3b49b929b961
import mysql.connector

app = Flask(__name__)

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
<<<<<<< HEAD
>>>>>>> origin/backend
=======
>>>>>>> 1d8361e4edbb5e96634fc02cd21a3b49b929b961

from app import routes