"""
==============================================================================
MODULE: db.py (Database Connection Pooling & Context Manager)
DESCRIPTION: Manages a thread-safe connection pool using mysql-connector-python.
Guarantees automatic commit on success, rollback on exception, and connection
recycling back to the pool to prevent MySQL connection starvation.
==============================================================================
"""

import os
from contextlib import contextmanager
from dotenv import load_dotenv
import mysql.connector
from mysql.connector import pooling

# Explicitly load environment variables from the root .env file
load_dotenv()

# Instantiate a thread-safe MySQL connection pool
try:
    db_pool = pooling.MySQLConnectionPool(
        pool_name="washwise_pool",
        pool_size=10,
        pool_reset_session=True,
        host=os.getenv('DB_HOST', 'localhost'),
        user=os.getenv('DB_USER', 'root'),
        password=os.getenv('DB_PASSWORD', 'Admin@Database'),
        database=os.getenv('DB_NAME', 'washwise_db')
    )
    print("[SYSTEM] Database Connection Pool initialized successfully.")
except Exception as e:
    print(f"[CRITICAL ERROR] Failed to initialize Database Pool: {e}")
    raise

@contextmanager
def get_db_cursor(commit=False):
    """
    Context manager for safe, pooled database operations.
    
    Args:
        commit (bool): If True, commits the transaction upon successful execution.
        
    Yields:
        cursor: A MySQL dictionary cursor for intuitive row access.
        
    Usage Example:
        with get_db_cursor(commit=True) as cursor:
            cursor.execute("INSERT INTO Customers ...")
    """
    # Request a connection from the pool
    conn = db_pool.get_connection()
    cursor = conn.cursor(dictionary=True)
    
    try:
        # Yield cursor to the executing block in routes.py
        yield cursor
        
        # Auto-commit if the transaction was successful and commit=True
        if commit:
            conn.commit()
            
    except Exception as err:
        # Auto-rollback on any error to prevent data corruption
        conn.rollback()
        print(f"[DATABASE ERROR] Transaction rolled back: {err}")
        raise err
        
    finally:
        # Always execute cleanup: Safely return the connection to the pool
        cursor.close()
        conn.close()