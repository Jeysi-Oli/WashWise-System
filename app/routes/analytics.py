"""
==============================================================================
MODULE: app/routes/analytics.py
DESCRIPTION: Owner-restricted Business Intelligence page and Analytics API
             endpoints powering WashWise charts and KPI summaries. Supports
             a unified global date-range filter (7, 30, 90 days, or all-time)
             across all analytical views, including AI Sales Forecasting.
==============================================================================
"""

import logging
import json
import joblib
import urllib.request
import os
from datetime import date, datetime, timedelta

from flask import Blueprint, jsonify, render_template, request, current_app

from app.db import get_db_cursor
from app.utils import login_required, role_required

logger = logging.getLogger(__name__)

bp = Blueprint("analytics", __name__)

# Global variable to cache the ML model in memory
_FORECAST_MODEL = None


def _load_forecast_model():
    """Loads the trained .pkl model from the app/models folder."""
    global _FORECAST_MODEL
    if _FORECAST_MODEL is None:
        model_path = os.path.join(current_app.root_path, 'models', 'washwise_sales_model.pkl')
        try:
            _FORECAST_MODEL = joblib.load(model_path)
            logger.info("[ANALYTICS] Sales forecasting model loaded successfully.")
        except Exception as exc:
            logger.error("[ANALYTICS] Failed to load forecasting model: %s", exc)
            return None
    return _FORECAST_MODEL


def _get_7day_weather_forecast():
    """Fetches next 7 days weather (rain probability) for Batangas using Open-Meteo."""
    url = (
        "https://api.open-meteo.com/v1/forecast"
        "?latitude=13.8778&longitude=121.1047"
        "&daily=precipitation_probability_max"
        "&timezone=Asia%2FManila&forecast_days=7"
    )
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "WashWise-POS/1.0"})
        with urllib.request.urlopen(req, timeout=3.0) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        
        dates = payload.get("daily", {}).get("time", [])
        rain_probs = payload.get("daily", {}).get("precipitation_probability_max", [])
        
        forecast_data = []
        for i in range(min(len(dates), 7)):
            is_rainy = 1 if (rain_probs[i] or 0) >= 50 else 0
            forecast_data.append({
                "date": dates[i],
                "rain_prob": rain_probs[i],
                "weather_code": is_rainy
            })
        return forecast_data
    except Exception as exc:
        logger.warning("[WEATHER] 7-day forecast unavailable, falling back to sunny: %s", exc)
        fallback = []
        for i in range(1, 8):
            fallback.append({
                "date": (date.today() + timedelta(days=i)).isoformat(),
                "rain_prob": 0,
                "weather_code": 0
            })
        return fallback


def _parse_int_arg(param_name: str, default: int, min_val: int, max_val: int) -> int:
    """Safely parses and clamps an integer query string parameter."""
    raw_value = request.args.get(param_name, "")
    try:
        parsed = int(raw_value)
    except (TypeError, ValueError):
        return default
    return max(min_val, min(parsed, max_val))


def _parse_period_arg(default_days: int = 30) -> tuple[int | None, str]:
    """
    Parses the global `?days=` filter parameter.

    Returns:
        tuple[int | None, str]: (day_count_or_none_for_all, normalized_label)
    """
    raw = (request.args.get("days") or str(default_days)).strip().lower()
    if raw == "all":
        return None, "all"

    try:
        parsed = int(raw)
    except (TypeError, ValueError):
        return default_days, str(default_days)

    clamped = max(1, min(parsed, 365))
    return clamped, str(clamped)


def _get_date_bounds(period_days: int | None) -> tuple[date | None, date | None]:
    """
    Computes inclusive start date and exclusive next-day upper bound for SQL
    range predicates so datetime indexes remain usable.
    """
    if period_days is None:
        return None, None

    end_date = date.today()
    start_date = end_date - timedelta(days=period_days - 1)
    next_day = end_date + timedelta(days=1)
    return start_date, next_day


@bp.route("/analytics")
@login_required
@role_required("Owner")
def index():
    """Renders the dedicated Owner-only Business Intelligence & Analytics page."""
    return render_template("dashboard/analytics.html")


@bp.route("/api/analytics/forecast")
@login_required
@role_required("Owner")
def sales_forecast():
    """Returns 7-day sales prediction based on Weather and the trained ML model."""
    model = _load_forecast_model()
    if not model:
        return jsonify({"error": "Forecasting model not found or failed to load."}), 500

    try:
        weather_data = _get_7day_weather_forecast()
        
        # Base date used during the Colab training (2025-01-01)
        base_date = datetime.strptime("2025-01-01", "%Y-%m-%d").date()
        
        predictions = []
        labels = []

        for item in weather_data:
            target_date = datetime.strptime(item["date"], "%Y-%m-%d").date()
            
            # Calculate Day_Number (Days since base date)
            day_number = (target_date - base_date).days
            
            # Prepare features: [[Day_Number, Weather_Code]]
            features = [[day_number, item["weather_code"]]]
            
            # Predict
            pred_sales = model.predict(features)[0]
            
            # Prevent negative sales
            pred_sales = max(0, pred_sales)
            
            labels.append(item["date"])
            predictions.append(round(pred_sales, 2))

        return jsonify({
            "has_data": True,
            "labels": labels,
            "values": predictions,
            "weather_context": [w["weather_code"] for w in weather_data] # 1=Rain, 0=Sunny
        })

    except Exception as exc:
        logger.error("[ANALYTICS] Forecasting failed: %s", exc)
        return jsonify({"error": "Unable to generate sales forecast."}), 500


@bp.route("/api/analytics/summary")
@login_required
@role_required("Owner")
def summary():
    """Returns period-scoped executive KPIs alongside live shop-wide totals."""
    period_days, period_label = _parse_period_arg(default_days=30)
    start_date, next_day = _get_date_bounds(period_days)

    try:
        with get_db_cursor() as cursor:
            # 1. Period paid revenue and transaction volume
            if start_date and next_day:
                cursor.execute(
                    """
                    SELECT
                        COALESCE(SUM(amount), 0) AS total_revenue,
                        COUNT(*) AS paid_count
                    FROM payments
                    WHERE paid_at >= %s
                      AND paid_at < %s
                      AND payment_status = 'paid'
                    """,
                    (start_date.isoformat(), next_day.isoformat()),
                )
            else:
                cursor.execute(
                    """
                    SELECT
                        COALESCE(SUM(amount), 0) AS total_revenue,
                        COUNT(*) AS paid_count
                    FROM payments
                    WHERE payment_status = 'paid'
                    """
                )
            pay_row = cursor.fetchone()
            period_revenue = float(pay_row["total_revenue"])
            paid_transactions = int(pay_row["paid_count"])
            avg_order_value = (
                round(period_revenue / paid_transactions, 2)
                if paid_transactions > 0
                else 0.0
            )

            # 2. Non-cancelled order volume within the selected period
            if start_date and next_day:
                cursor.execute(
                    """
                    SELECT COUNT(*) AS cnt
                    FROM orders
                    WHERE created_at >= %s
                      AND created_at < %s
                      AND status != 'cancelled'
                    """,
                    (start_date.isoformat(), next_day.isoformat()),
                )
            else:
                cursor.execute(
                    "SELECT COUNT(*) AS cnt FROM orders WHERE status != 'cancelled'"
                )
            period_orders = int(cursor.fetchone()["cnt"])

            # 3. Top revenue-generating service within the selected period
            if start_date and next_day:
                cursor.execute(
                    """
                    SELECT s.service_name, COALESCE(SUM(oi.subtotal), 0) AS revenue
                    FROM order_items oi
                    JOIN services s ON oi.service_id = s.service_id
                    JOIN orders o   ON oi.order_id    = o.order_id
                    WHERE o.status != 'cancelled'
                      AND o.created_at >= %s
                      AND o.created_at < %s
                    GROUP BY s.service_id, s.service_name
                    ORDER BY revenue DESC, s.service_name ASC
                    LIMIT 1
                    """,
                    (start_date.isoformat(), next_day.isoformat()),
                )
            else:
                cursor.execute(
                    """
                    SELECT s.service_name, COALESCE(SUM(oi.subtotal), 0) AS revenue
                    FROM order_items oi
                    JOIN services s ON oi.service_id = s.service_id
                    JOIN orders o   ON oi.order_id    = o.order_id
                    WHERE o.status != 'cancelled'
                    GROUP BY s.service_id, s.service_name
                    ORDER BY revenue DESC, s.service_name ASC
                    LIMIT 1
                    """
                )
            top_svc_row = cursor.fetchone()
            top_service = top_svc_row["service_name"] if top_svc_row else "No data yet"

            # 4. Live snapshot metrics preserved for backward compatibility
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
                "period": period_label,
                "period_revenue": period_revenue,
                "paid_transactions": paid_transactions,
                "period_orders": period_orders,
                "avg_order_value": avg_order_value,
                "top_service": top_service,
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
    Returns daily paid revenue for the selected global window (7, 30, 90 days,
    or all-time), zero-filling missing days when the span is bounded so trend
    curves remain chronologically accurate.
    """
    period_days, period_label = _parse_period_arg(default_days=30)
    start_date, next_day = _get_date_bounds(period_days)

    try:
        with get_db_cursor() as cursor:
            if start_date and next_day:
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
            else:
                cursor.execute(
                    """
                    SELECT DATE(paid_at) AS sale_date, COALESCE(SUM(amount), 0) AS revenue
                    FROM payments
                    WHERE payment_status = 'paid'
                    GROUP BY DATE(paid_at)
                    ORDER BY sale_date ASC
                    """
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

        if period_days is not None and start_date is not None:
            for offset in range(period_days):
                day_str = (start_date + timedelta(days=offset)).isoformat()
                day_rev = revenue_by_day.get(day_str, 0.0)
                if day_rev > 0:
                    has_sales = True
                labels.append(day_str)
                values.append(day_rev)
        elif rows:
            first_date = rows[0]["sale_date"]
            last_date = max(rows[-1]["sale_date"], date.today())
            span_days = (last_date - first_date).days + 1

            # Zero-fill all-time daily series when the span is compact; otherwise plot recorded dates
            if span_days <= 120:
                for offset in range(span_days):
                    day_str = (first_date + timedelta(days=offset)).isoformat()
                    day_rev = revenue_by_day.get(day_str, 0.0)
                    if day_rev > 0:
                        has_sales = True
                    labels.append(day_str)
                    values.append(day_rev)
            else:
                for row in rows:
                    if row.get("sale_date") is None:
                        continue
                    day_rev = float(row["revenue"])
                    if day_rev > 0:
                        has_sales = True
                    labels.append(row["sale_date"].isoformat())
                    values.append(day_rev)

        return jsonify(
            {
                "period": period_label,
                "days": period_days,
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
    """Returns non-cancelled order revenue and order counts grouped by service for the active period."""
    period_days, period_label = _parse_period_arg(default_days=30)
    start_date, next_day = _get_date_bounds(period_days)

    try:
        with get_db_cursor() as cursor:
            if start_date and next_day:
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
                      AND o.created_at >= %s
                      AND o.created_at < %s
                    GROUP BY s.service_id, s.service_name
                    ORDER BY revenue DESC, s.service_name ASC
                    """,
                    (start_date.isoformat(), next_day.isoformat()),
                )
            else:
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
                "period": period_label,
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
    """Returns paid revenue and transaction counts grouped by payment method for the active period."""
    period_days, period_label = _parse_period_arg(default_days=30)
    start_date, next_day = _get_date_bounds(period_days)

    try:
        with get_db_cursor() as cursor:
            if start_date and next_day:
                cursor.execute(
                    """
                    SELECT
                        payment_method,
                        COALESCE(SUM(amount), 0) AS revenue,
                        COUNT(*) AS txn_count
                    FROM payments
                    WHERE payment_status = 'paid'
                      AND paid_at >= %s
                      AND paid_at < %s
                    GROUP BY payment_method
                    ORDER BY revenue DESC, payment_method ASC
                    """,
                    (start_date.isoformat(), next_day.isoformat()),
                )
            else:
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
                "period": period_label,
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
    """Returns the top customers ranked by paid spending within the active period (default top 5)."""
    period_days, period_label = _parse_period_arg(default_days=30)
    start_date, next_day = _get_date_bounds(period_days)
    limit = _parse_int_arg("limit", default=5, min_val=1, max_val=20)

    try:
        with get_db_cursor() as cursor:
            if start_date and next_day:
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
                      AND p.paid_at >= %s
                      AND p.paid_at < %s
                    GROUP BY c.customer_id, c.first_name, c.last_name
                    ORDER BY total_spent DESC, order_count DESC
                    LIMIT %s
                    """,
                    (start_date.isoformat(), next_day.isoformat(), limit),
                )
            else:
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
                "period": period_label,
                "has_data": len(rows) > 0,
                "labels": [f"{r['first_name']} {r['last_name']}".strip() for r in rows],
                "values": [float(r["total_spent"]) for r in rows],
                "counts": [int(r["order_count"]) for r in rows],
            }
        )
    except Exception as exc:
        logger.error("[ANALYTICS] Failed to load top customers: %s", exc)
        return jsonify({"error": "Unable to load top customers."}), 500