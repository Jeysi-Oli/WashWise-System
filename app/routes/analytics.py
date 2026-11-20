"""
==============================================================================
MODULE: app/routes/analytics.py
DESCRIPTION: Owner-restricted Business Intelligence and Analytics API endpoints
             powering the WashWise dashboard charts (sales revenue trends,
             service revenue breakdown, payment method distribution, and top
             customers by lifetime spending).
==============================================================================
"""

import logging
from datetime import date, timedelta

from flask import Blueprint, jsonify, redirect, request, url_for

from app.db import get_db_cursor
from app.utils import login_required, role_required

logger = logging.getLogger(__name__)

bp = Blueprint("analytics", __name__)


def _parse_int_arg(param_name: str, default: int, min_val: int, max_val: int) -> int:
    """Safely parses and clamps an integer query string parameter."""
    raw_value = request.args.get(param_name, "")
    try:
        parsed = int(raw_value)
    except (TypeError, ValueError):
        return default
    return max(min_val, min(parsed, max_val))


@bp.route("/analytics")
@login_required
@role_required("Owner")
def index():
    """Redirects direct /analytics visits to the merged analytics section on the Owner Dashboard."""
    return redirect(url_for("dashboard.index", _anchor="analyticsSection"))


@bp.route("/api/analytics/summary")
@login_required
@role_required("Owner")
def summary():
    """Returns real-time KPI summary metrics for the Owner view."""
    try:
        with get_db_cursor() as cursor:
            cursor.execute(
                """
                SELECT COALESCE(SUM(amount), 0) AS total
                FROM payments
                WHERE DATE(paid_at) = CURDATE() AND payment_status = 'paid'
                """
            )
            today_sales = float(cursor.fetchone()["total"])

            cursor.execute(
                "SELECT COUNT(*) AS cnt FROM orders WHERE DATE(created_at) = CURDATE()"
            )
            orders_today = int(cursor.fetchone()["cnt"])

            cursor.execute(
                """
                SELECT COUNT(*) AS cnt FROM orders
                WHERE status IN ('pending', 'in process', 'ready')
                """
            )
            pending_orders = int(cursor.fetchone()["cnt"])

            cursor.execute(
                "SELECT COUNT(*) AS cnt FROM customers WHERE is_active = TRUE"
            )
            total_customers = int(cursor.fetchone()["cnt"])

        return jsonify(
            {
                "today_sales": today_sales,
                "orders_today": orders_today,
                "pending_orders": pending_orders,
                "total_customers": total_customers,
            }
        )
    except Exception as exc:
        logger.error("[ANALYTICS] Failed to compute KPI summary: %s", exc)
        return jsonify({"error": "Unable to load summary metrics."}), 500


@bp.route("/api/analytics/sales-trend")
@login_required
@role_required("Owner")
def sales_trend():
    """
    Returns continuous daily paid revenue over the requested trailing window
    (default 30 days), zero-filling days with no recorded sales so chart axes
    remain chronologically accurate.
    """
    days = _parse_int_arg("days", default=30, min_val=1, max_val=365)
    end_date = date.today()
    start_date = end_date - timedelta(days=days - 1)
    next_day = end_date + timedelta(days=1)

    try:
        with get_db_cursor() as cursor:
            cursor.execute(
                """
                SELECT DATE(paid_at) AS sale_date, COALESCE(SUM(amount), 0) AS revenue
                FROM payments
                WHERE paid_at >= %s
                  AND paid_at < %s
                  AND payment_status = 'paid'
                GROUP BY DATE(paid_at)
                ORDER BY sale_date ASC
                """,
                (start_date.isoformat(), next_day.isoformat()),
            )
            rows = cursor.fetchall()

        revenue_by_day = {
            r["sale_date"].isoformat(): float(r["revenue"])
            for r in rows
            if r.get("sale_date") is not None
        }

        labels = []
        values = []
        has_sales = False

        for offset in range(days):
            day_str = (start_date + timedelta(days=offset)).isoformat()
            day_rev = revenue_by_day.get(day_str, 0.0)
            if day_rev > 0:
                has_sales = True
            labels.append(day_str)
            values.append(day_rev)

        return jsonify(
            {
                "days": days,
                "has_data": has_sales,
                "labels": labels,
                "values": values,
            }
        )
    except Exception as exc:
        logger.error("[ANALYTICS] Failed to load sales trend: %s", exc)
        return jsonify({"error": "Unable to load sales trend."}), 500


@bp.route("/api/analytics/service-breakdown")
@login_required
@role_required("Owner")
def service_breakdown():
    """Returns non-cancelled order revenue and distinct order counts grouped by service."""
    try:
        with get_db_cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    s.service_id,
                    s.service_name,
                    COALESCE(SUM(oi.subtotal), 0) AS revenue,
                    COUNT(DISTINCT oi.order_id) AS order_count
                FROM order_items oi
                JOIN services s ON oi.service_id = s.service_id
                JOIN orders o   ON oi.order_id    = o.order_id
                WHERE o.status != 'cancelled'
                GROUP BY s.service_id, s.service_name
                ORDER BY revenue DESC, s.service_name ASC
                """
            )
            rows = cursor.fetchall()

        return jsonify(
            {
                "has_data": len(rows) > 0,
                "labels": [r["service_name"] for r in rows],
                "values": [float(r["revenue"]) for r in rows],
                "counts": [int(r["order_count"]) for r in rows],
            }
        )
    except Exception as exc:
        logger.error("[ANALYTICS] Failed to load service breakdown: %s", exc)
        return jsonify({"error": "Unable to load service breakdown."}), 500


@bp.route("/api/analytics/payment-methods")
@login_required
@role_required("Owner")
def payment_methods():
    """Returns paid revenue and transaction counts grouped by payment method."""
    try:
        with get_db_cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    payment_method,
                    COALESCE(SUM(amount), 0) AS revenue,
                    COUNT(*) AS txn_count
                FROM payments
                WHERE payment_status = 'paid'
                GROUP BY payment_method
                ORDER BY revenue DESC, payment_method ASC
                """
            )
            rows = cursor.fetchall()

        return jsonify(
            {
                "has_data": len(rows) > 0,
                "labels": [r["payment_method"] for r in rows],
                "values": [float(r["revenue"]) for r in rows],
                "counts": [int(r["txn_count"]) for r in rows],
            }
        )
    except Exception as exc:
        logger.error("[ANALYTICS] Failed to load payment method distribution: %s", exc)
        return jsonify({"error": "Unable to load payment methods."}), 500


@bp.route("/api/analytics/top-customers")
@login_required
@role_required("Owner")
def top_customers():
    """Returns the top customers ranked by lifetime paid spending (default top 5)."""
    limit = _parse_int_arg("limit", default=5, min_val=1, max_val=20)

    try:
        with get_db_cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    c.customer_id,
                    c.first_name,
                    c.last_name,
                    COALESCE(SUM(p.amount), 0) AS total_spent,
                    COUNT(DISTINCT o.order_id) AS order_count
                FROM payments p
                JOIN orders o    ON p.order_id    = o.order_id
                JOIN customers c ON o.customer_id = c.customer_id
                WHERE p.payment_status = 'paid'
                GROUP BY c.customer_id, c.first_name, c.last_name
                ORDER BY total_spent DESC, order_count DESC
                LIMIT %s
                """,
                (limit,),
            )
            rows = cursor.fetchall()

        return jsonify(
            {
                "has_data": len(rows) > 0,
                "labels": [f"{r['first_name']} {r['last_name']}".strip() for r in rows],
                "values": [float(r["total_spent"]) for r in rows],
                "counts": [int(r["order_count"]) for r in rows],
            }
        )
    except Exception as exc:
        logger.error("[ANALYTICS] Failed to load top customers: %s", exc)
        return jsonify({"error": "Unable to load top customers."}), 500