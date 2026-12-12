"""
MODULE: app/db.py
DESCRIPTION: Manage MySQL/TiDB connection pooling, unified PHT (+08:00) session
             timezone locking, and safe cursor and transaction lifecycles.
"""

import logging
from contextlib import contextmanager

from mysql.connector import Error as MySQLError
from mysql.connector import pooling

from config import Config

logger = logging.getLogger(__name__)

# Unified Philippine Standard Time offset supported natively by both
# Local MySQL 8.0 (Windows 11) and TiDB Cloud without requiring tz tables.
DB_SESSION_TIMEZONE = "+08:00"

# Clamp pool size to MySQL Connector's valid range (1..32) to prevent startup crash
_SAFE_POOL_SIZE = min(max(Config.DB_POOL_SIZE, 1), 32)

# Initialize the connection pool once at module import.
# Failure here is fatal — WashWise cannot operate without MySQL/TiDB.
try:
    db_pool = pooling.MySQLConnectionPool(
        pool_name="washwise_pool",
        pool_size=_SAFE_POOL_SIZE,
        pool_reset_session=True,
        host=Config.DB_HOST,
        port=Config.DB_PORT,
        user=Config.DB_USER,
        password=Config.DB_PASSWORD,
        database=Config.DB_NAME,
        charset="utf8mb4",
        collation="utf8mb4_unicode_ci",
        connection_timeout=10,  # Allow extra margin (10s) for remote Cloud DB latency
    )
    logger.info(
        "[SYSTEM] MySQL connection pool '%s' initialized (size=%d, db=%s, tz=%s).",
        "washwise_pool",
        _SAFE_POOL_SIZE,
        Config.DB_NAME,
        DB_SESSION_TIMEZONE,
    )
except MySQLError as exc:
    logger.critical("[CRITICAL] Database pool initialization failed: %s", exc)
    raise


@contextmanager
def get_db_cursor(commit: bool = False):
    """
    Context manager for safe, pooled MySQL/TiDB operations.

    Features:
    - Auto-pings and reconnects stale/idle pooled connections.
    - Locks every session to Philippine Standard Time (+08:00) so Local MySQL
      and TiDB Cloud produce identical NOW(), TIMESTAMP, and date-range results.
    - Uses buffered dictionary cursors to prevent 'Unread result found' errors.
    - Automatically rolls back on exceptions and returns connections to the pool.

    Args:
        commit (bool): If True, commits the transaction upon normal exit.

    Yields:
        MySQLCursorDict: A buffered dictionary cursor (rows returned as dicts).
    """
    conn = None
    cursor = None

    try:
        conn = db_pool.get_connection()

        # Guard against idle timeout ("MySQL server has gone away") during long demos
        conn.ping(reconnect=True, attempts=2, delay=1)

        # buffered=True prevents InternalError when fetchone() leaves unread rows
        cursor = conn.cursor(dictionary=True, buffered=True)

        # Re-apply PHT offset per checkout because pool_reset_session=True clears session vars
        cursor.execute(f"SET time_zone = '{DB_SESSION_TIMEZONE}'")

        yield cursor

        if commit:
            conn.commit()

    except Exception as err:
        # Safely attempt rollback without masking the original exception
        if conn is not None:
            try:
                if conn.is_connected():
                    conn.rollback()
            except MySQLError as rb_err:
                logger.warning("[DATABASE] Rollback skipped/failed: %s", rb_err)

        logger.error("[DATABASE ERROR] Transaction rolled back: %s", err)
        raise

    finally:
        # Always close cursor first, then return connection back to the pool
        if cursor is not None:
            try:
                cursor.close()
            except MySQLError as cur_err:
                logger.warning("[DATABASE] Failed to close cursor cleanly: %s", cur_err)

        if conn is not None:
            try:
                conn.close()
            except MySQLError as conn_err:
                logger.warning("[DATABASE] Failed to return connection to pool: %s", conn_err)