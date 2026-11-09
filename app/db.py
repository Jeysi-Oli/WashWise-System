"""
==============================================================================
MODULE: app/db.py
DESCRIPTION: Thread-safe MySQL connection pool with a context manager that
handles commit, rollback, and connection recycling automatically.
==============================================================================
"""

import os
from contextlib import contextmanager
from dotenv import load_dotenv
import mysql.connector
from mysql.connector import pooling

load_dotenv()

# Initialize the connection pool once at import time.
# Failure here is fatal — the app cannot run without a database.
try:
    db_pool = pooling.MySQLConnectionPool(
        pool_name="washwise_pool",
        pool_size=10,
        pool_reset_session=True,
        host=os.getenv('DB_HOST', 'localhost'),
        user=os.getenv('DB_USER', 'root'),
        password=os.getenv('DB_PASSWORD'),  # required — no insecure default
        database=os.getenv('DB_NAME', 'washwise_db')
    )
    print("[SYSTEM] Database connection pool initialized.")
except Exception as e:
    print(f"[CRITICAL] Database pool init failed: {e}")
    raise


@contextmanager
def get_db_cursor(commit=False):
    """
    Context manager for safe, pooled database operations.

    Args:
        commit: If True, commits the transaction on success.
                If an exception occurs, the transaction is always rolled back.

    Yields:
        A MySQL dictionary cursor (rows returned as dicts).
    """
    conn = db_pool.get_connection()
    cursor = conn.cursor(dictionary=True)

    try:
        yield cursor
        if commit:
            conn.commit()
    except Exception as err:
        conn.rollback()
        print(f"[DATABASE ERROR] Transaction rolled back: {err}")
        raise
    finally:
        cursor.close()
        conn.close()