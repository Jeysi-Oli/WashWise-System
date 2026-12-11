"""
MODULE: app/routes/analytics.py
DESCRIPTION: Provide owner analytics, KPIs, custom date filtering, storytelling
             business intelligence endpoints, and AI sales forecasting.
"""

import logging
from datetime import date, datetime, timedelta, timezone

from flask import Blueprint, current_app, jsonify, render_template, request
from pydantic import ValidationError

from app.db import get_db_cursor
from app.services.ml_forecast import (
    ForecastRequestSchema,
    generate_washwise_forecast,
)
from app.utils import login_required, role_required

logger = logging.getLogger(__name__)

bp = Blueprint("analytics", __name__)

# Philippine Standard Time (UTC+8) to stay aligned with ml_forecast.py and shop operations
PHT = timezone(timedelta(hours=8))

_WEEKDAY_SHORT = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
_WEEKDAY_FULL = (
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
)


# --- Query Parameter & Timezone Helpers ---


def _get_pht_today() -> date:
    """Returns the current calendar date in Philippine Standard Time (UTC+8)."""
    return datetime.now(PHT).date()


def _pht_midnight_to_utc_str(target_date: date) -> str:
    """
    Converts a PHT calendar midnight boundary to a naive UTC SQL timestamp string
    so datetime range predicates keep database indexes active.
    """
    utc_dt = (
        datetime(target_date.year, target_date.month, target_date.day, tzinfo=PHT)
        .astimezone(timezone.utc)
        .replace(tzinfo=None)
    )
    return utc_dt.strftime("%Y-%m-%d %H:%M:%S")


def _format_hour_label(hour_24: int) -> str:
    """Formats a 24-hour integer (0-23) into a compact 12-hour label (e.g., '9 AM')."""
    suffix = "AM" if hour_24 < 12 else "PM"
    hour_12 = hour_24 % 12 or 12
    return f"{hour_12} {suffix}"


def _parse_int_arg(param_name: str, default: int, min_val: int, max_val: int) -> int:
    """Safely parses and clamps an integer query string parameter."""
    raw_value = request.args.get(param_name, "")
    try:
        parsed = int(raw_value)
    except (TypeError, ValueError):
        return default
    return max(min_val, min(parsed, max_val))


def _parse_date_window(default_days: int = 30) -> dict:
    """
    Parses either custom `?start=YYYY-MM-DD&end=YYYY-MM-DD` bounds or the preset
    `?days=` filter (7, 30, 90, all) into PHT dates and UTC SQL boundary strings.

    Raises:
        ValueError: When custom start/end parameters are malformed or logically inverted.
    """
    raw_start = (request.args.get("start") or "").strip()
    raw_end = (request.args.get("end") or "").strip()

    # Custom date range takes priority when either start or end is supplied
    if raw_start or raw_end:
        if not (raw_start and raw_end):
            raise ValueError("Both start and end dates are required for a custom range.")
        try:
            start_dt = datetime.strptime(raw_start, "%Y-%m-%d").date()
            end_dt = datetime.strptime(raw_end, "%Y-%m-%d").date()
        except ValueError as exc:
            raise ValueError("Invalid date format. Expected YYYY-MM-DD.") from exc

        if start_dt > end_dt:
            raise ValueError("Start date cannot be later than end date.")

        span_days = (end_dt - start_dt).days + 1
        if span_days > 1096:
            raise ValueError("Custom date range cannot exceed 3 years.")

        return {
            "mode": "custom",
            "period": "custom",
            "days": span_days,
            "start_date": start_dt,
            "end_date": end_dt,
            "start_utc": _pht_midnight_to_utc_str(start_dt),
            "end_utc": _pht_midnight_to_utc_str(end_dt + timedelta(days=1)),
        }

    # Standard preset ?days= window
    raw_days = (request.args.get("days") or str(default_days)).strip().lower()
    if raw_days == "all":
        return {
            "mode": "all",
            "period": "all",
            "days": None,
            "start_date": None,
            "end_date": None,
            "start_utc": None,
            "end_utc": None,
        }

    try:
        parsed = int(raw_days)
    except (TypeError, ValueError):
        parsed = default_days

    clamped = max(1, min(parsed, 365))
    end_dt = _get_pht_today()
    start_dt = end_dt - timedelta(days=clamped - 1)

    return {
        "mode": "preset",
        "period": str(clamped),
        "days": clamped,
        "start_date": start_dt,
        "end_date": end_dt,
        "start_utc": _pht_midnight_to_utc_str(start_dt),
        "end_utc": _pht_midnight_to_utc_str(end_dt + timedelta(days=1)),
    }


def _window_meta(window: dict) -> dict:
    """Builds consistent date-window metadata fields for API JSON responses."""
    return {
        "period": window["period"],
        "mode": window["mode"],
        "days": window["days"],
        "start_date": window["start_date"].isoformat() if window["start_date"] else None,
        "end_date": window["end_date"].isoformat() if window["end_date"] else None,
    }


# --- Page View & AI Sales Forecast ---


@bp.route("/analytics")
@login_required
@role_required("Owner")
def index():
    """Renders the dedicated Owner-only Business Intelligence & Analytics page."""
    return render_template("dashboard/analytics.html")


@bp.route("/api/analytics/forecast", methods=["GET", "POST"])
@login_required
@role_required("Owner")
def sales_forecast():
    """
    Returns validated multi-day sales & order volume forecasts with +-MAE
    confidence bands and prescriptive operational advisories.
    """
    try:
        raw_payload = request.get_json(silent=True)
        if raw_payload is None:
            raw_payload = {}
        elif not isinstance(raw_payload, dict):
            return (
                jsonify(
                    {
                        "has_data": False,
                        "error": "Request body must be a valid JSON object.",
                    }
                ),
                400,
            )

        # Allow GET ?days=7 override while keeping POST JSON payload support
        if request.method == "GET" and request.args.get("days"):
            raw_payload["horizon_days"] = request.args.get("days")

        req_data = ForecastRequestSchema(**raw_payload)
        result = generate_washwise_forecast(current_app.root_path, req_data)
        return jsonify(result), 200

    except ValidationError as exc:
        logger.warning("[ANALYTICS] Forecast payload validation failed: %s", exc)
        return (
            jsonify(
                {
                    "has_data": False,
                    "error": "Invalid forecast parameters.",
                    "details": exc.errors(),
                }
            ),
            400,
        )
    except Exception as exc:
        logger.error("[ANALYTICS] Forecasting failed: %s", exc)
        return (
            jsonify(
                {
                    "has_data": False,
                    "error": "Unable to generate sales forecast.",
                }
            ),
            500,
        )


# --- Executive KPI Summary ---


@bp.route("/api/analytics/summary")
@login_required
@role_required("Owner")
def summary():
    """Returns period-scoped executive KPIs alongside live PHT shop-wide totals."""
    try:
        window = _parse_date_window(default_days=30)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    start_utc, end_utc = window["start_utc"], window["end_utc"]
    today_pht = _get_pht_today()
    today_start_utc = _pht_midnight_to_utc_str(today_pht)
    tomorrow_start_utc = _pht_midnight_to_utc_str(today_pht + timedelta(days=1))

    try:
        with get_db_cursor() as cursor:
            # 1. Period paid revenue and transaction volume (excluding cancelled/voided orders)
            if start_utc and end_utc:
                cursor.execute(
                    """
                    SELECT
                        COALESCE(SUM(p.amount), 0) AS total_revenue,
                        COUNT(*) AS paid_count
                    FROM payments p
                    JOIN orders o ON p.order_id = o.order_id
                    WHERE p.paid_at >= %s
                      AND p.paid_at < %s
                      AND p.payment_status = 'paid'
                      AND o.status NOT IN ('cancelled', 'voided')
                    """,
                    (start_utc, end_utc),
                )
            else:
                cursor.execute(
                    """
                    SELECT
                        COALESCE(SUM(p.amount), 0) AS total_revenue,
                        COUNT(*) AS paid_count
                    FROM payments p
                    JOIN orders o ON p.order_id = o.order_id
                    WHERE p.payment_status = 'paid'
                      AND o.status NOT IN ('cancelled', 'voided')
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

            # 2. Valid order volume within the selected period
            if start_utc and end_utc:
                cursor.execute(
                    """
                    SELECT COUNT(*) AS cnt
                    FROM orders
                    WHERE created_at >= %s
                      AND created_at < %s
                      AND status NOT IN ('cancelled', 'voided')
                    """,
                    (start_utc, end_utc),
                )
            else:
                cursor.execute(
                    """
                    SELECT COUNT(*) AS cnt
                    FROM orders
                    WHERE status NOT IN ('cancelled', 'voided')
                    """
                )
            period_orders = int(cursor.fetchone()["cnt"])

            # 3. Top revenue-generating service within the selected period
            if start_utc and end_utc:
                cursor.execute(
                    """
                    SELECT s.service_name, COALESCE(SUM(oi.subtotal), 0) AS revenue
                    FROM order_items oi
                    JOIN services s ON oi.service_id = s.service_id
                    JOIN orders o   ON oi.order_id    = o.order_id
                    WHERE o.status NOT IN ('cancelled', 'voided')
                      AND o.created_at >= %s
                      AND o.created_at < %s
                    GROUP BY s.service_id, s.service_name
                    ORDER BY revenue DESC, s.service_name ASC
                    LIMIT 1
                    """,
                    (start_utc, end_utc),
                )
            else:
                cursor.execute(
                    """
                    SELECT s.service_name, COALESCE(SUM(oi.subtotal), 0) AS revenue
                    FROM order_items oi
                    JOIN services s ON oi.service_id = s.service_id
                    JOIN orders o   ON oi.order_id    = o.order_id
                    WHERE o.status NOT IN ('cancelled', 'voided')
                    GROUP BY s.service_id, s.service_name
                    ORDER BY revenue DESC, s.service_name ASC
                    LIMIT 1
                    """
                )
            top_svc_row = cursor.fetchone()
            top_service = top_svc_row["service_name"] if top_svc_row else "No data yet"

            # 4. Live PHT snapshot metrics preserved for backward compatibility
            cursor.execute(
                """
                SELECT COALESCE(SUM(p.amount), 0) AS total
                FROM payments p
                JOIN orders o ON p.order_id = o.order_id
                WHERE p.paid_at >= %s
                  AND p.paid_at < %s
                  AND p.payment_status = 'paid'
                  AND o.status NOT IN ('cancelled', 'voided')
                """,
                (today_start_utc, tomorrow_start_utc),
            )
            today_sales = float(cursor.fetchone()["total"])

            cursor.execute(
                """
                SELECT COUNT(*) AS cnt
                FROM orders
                WHERE created_at >= %s
                  AND created_at < %s
                  AND status NOT IN ('cancelled', 'voided')
                """,
                (today_start_utc, tomorrow_start_utc),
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
                **_window_meta(window),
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


# --- Core Financial & Service Charts ---


@bp.route("/api/analytics/sales-trend")
@login_required
@role_required("Owner")
def sales_trend():
    """
    Returns daily PHT paid revenue for the selected preset or custom window,
    zero-filling missing days when the span is compact (<= 120 days) so trend
    curves remain chronologically accurate.
    """
    try:
        window = _parse_date_window(default_days=30)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    start_utc, end_utc = window["start_utc"], window["end_utc"]
    period_days = window["days"]
    start_date = window["start_date"]

    try:
        with get_db_cursor() as cursor:
            if start_utc and end_utc:
                cursor.execute(
                    """
                    SELECT
                        DATE(DATE_ADD(p.paid_at, INTERVAL 8 HOUR)) AS sale_date,
                        COALESCE(SUM(p.amount), 0) AS revenue
                    FROM payments p
                    JOIN orders o ON p.order_id = o.order_id
                    WHERE p.paid_at >= %s
                      AND p.paid_at < %s
                      AND p.payment_status = 'paid'
                      AND o.status NOT IN ('cancelled', 'voided')
                    GROUP BY sale_date
                    ORDER BY sale_date ASC
                    """,
                    (start_utc, end_utc),
                )
            else:
                cursor.execute(
                    """
                    SELECT
                        DATE(DATE_ADD(p.paid_at, INTERVAL 8 HOUR)) AS sale_date,
                        COALESCE(SUM(p.amount), 0) AS revenue
                    FROM payments p
                    JOIN orders o ON p.order_id = o.order_id
                    WHERE p.payment_status = 'paid'
                      AND o.status NOT IN ('cancelled', 'voided')
                    GROUP BY sale_date
                    ORDER BY sale_date ASC
                    """
                )
            rows = cursor.fetchall()

        revenue_by_day: dict[str, float] = {}
        parsed_dates: list[date] = []
        for row in rows:
            dt_val = row.get("sale_date")
            if dt_val is None:
                continue
            if isinstance(dt_val, str):
                dt_obj = datetime.strptime(dt_val, "%Y-%m-%d").date()
            else:
                dt_obj = dt_val
            parsed_dates.append(dt_obj)
            revenue_by_day[dt_obj.isoformat()] = float(row["revenue"])

        labels: list[str] = []
        values: list[float] = []
        has_sales = False

        if period_days is not None and start_date is not None and period_days <= 120:
            for offset in range(period_days):
                day_str = (start_date + timedelta(days=offset)).isoformat()
                day_rev = revenue_by_day.get(day_str, 0.0)
                if day_rev > 0:
                    has_sales = True
                labels.append(day_str)
                values.append(day_rev)
        elif parsed_dates:
            first_date = parsed_dates[0]
            last_date = max(parsed_dates[-1], _get_pht_today()) if period_days is None else parsed_dates[-1]
            span_days = (last_date - first_date).days + 1

            # Zero-fill compact spans; plot recorded dates for multi-month ranges
            if span_days <= 120:
                for offset in range(span_days):
                    day_str = (first_date + timedelta(days=offset)).isoformat()
                    day_rev = revenue_by_day.get(day_str, 0.0)
                    if day_rev > 0:
                        has_sales = True
                    labels.append(day_str)
                    values.append(day_rev)
            else:
                for dt_obj in parsed_dates:
                    day_str = dt_obj.isoformat()
                    day_rev = revenue_by_day[day_str]
                    if day_rev > 0:
                        has_sales = True
                    labels.append(day_str)
                    values.append(day_rev)

        avg_daily_revenue = round(sum(values) / len(values), 2) if values else 0.0
        peak_day_iso = None
        peak_day_rev = 0.0
        if has_sales:
            peak_idx = max(range(len(values)), key=lambda i: values[i])
            peak_day_iso = labels[peak_idx]
            peak_day_rev = round(values[peak_idx], 2)

        return jsonify(
            {
                **_window_meta(window),
                "has_data": has_sales,
                "labels": labels,
                "values": values,
                "avg_daily_revenue": avg_daily_revenue,
                "peak_day_date": peak_day_iso,
                "peak_day_revenue": peak_day_rev,
            }
        )
    except Exception as exc:
        logger.error("[ANALYTICS] Failed to load sales trend: %s", exc)
        return jsonify({"error": "Unable to load sales trend."}), 500


@bp.route("/api/analytics/service-breakdown")
@login_required
@role_required("Owner")
def service_breakdown():
    """
    Returns valid order revenue, order counts, and storytelling metadata grouped
    by service for the active period ("What is our most availed service?").
    """
    try:
        window = _parse_date_window(default_days=30)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    start_utc, end_utc = window["start_utc"], window["end_utc"]

    try:
        with get_db_cursor() as cursor:
            if start_utc and end_utc:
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
                    WHERE o.status NOT IN ('cancelled', 'voided')
                      AND o.created_at >= %s
                      AND o.created_at < %s
                    GROUP BY s.service_id, s.service_name
                    ORDER BY revenue DESC, s.service_name ASC
                    """,
                    (start_utc, end_utc),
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
                    WHERE o.status NOT IN ('cancelled', 'voided')
                    GROUP BY s.service_id, s.service_name
                    ORDER BY revenue DESC, s.service_name ASC
                    """
                )
            rows = cursor.fetchall()

        labels = [r["service_name"] for r in rows]
        values = [float(r["revenue"]) for r in rows]
        counts = [int(r["order_count"]) for r in rows]
        total_rev = sum(values)

        story = None
        if rows and total_rev > 0:
            top_share = round((values[0] / total_rev) * 100.0, 1)
            most_availed_idx = max(range(len(counts)), key=lambda i: counts[i])
            story = {
                "top_revenue_service": labels[0],
                "top_revenue_share_pct": top_share,
                "most_availed_service": labels[most_availed_idx],
                "most_availed_orders": counts[most_availed_idx],
                "headline": f"{labels[0]} leads with {top_share}% of service revenue",
            }

        return jsonify(
            {
                **_window_meta(window),
                "has_data": len(rows) > 0,
                "labels": labels,
                "values": values,
                "counts": counts,
                "story": story,
            }
        )
    except Exception as exc:
        logger.error("[ANALYTICS] Failed to load service breakdown: %s", exc)
        return jsonify({"error": "Unable to load service breakdown."}), 500


@bp.route("/api/analytics/payment-methods")
@login_required
@role_required("Owner")
def payment_methods():
    """
    Returns paid revenue, transaction counts, and preference headline grouped by
    payment method for the active period.
    """
    try:
        window = _parse_date_window(default_days=30)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    start_utc, end_utc = window["start_utc"], window["end_utc"]

    try:
        with get_db_cursor() as cursor:
            if start_utc and end_utc:
                cursor.execute(
                    """
                    SELECT
                        p.payment_method,
                        COALESCE(SUM(p.amount), 0) AS revenue,
                        COUNT(*) AS txn_count
                    FROM payments p
                    JOIN orders o ON p.order_id = o.order_id
                    WHERE p.payment_status = 'paid'
                      AND o.status NOT IN ('cancelled', 'voided')
                      AND p.paid_at >= %s
                      AND p.paid_at < %s
                    GROUP BY p.payment_method
                    ORDER BY revenue DESC, p.payment_method ASC
                    """,
                    (start_utc, end_utc),
                )
            else:
                cursor.execute(
                    """
                    SELECT
                        p.payment_method,
                        COALESCE(SUM(p.amount), 0) AS revenue,
                        COUNT(*) AS txn_count
                    FROM payments p
                    JOIN orders o ON p.order_id = o.order_id
                    WHERE p.payment_status = 'paid'
                      AND o.status NOT IN ('cancelled', 'voided')
                    GROUP BY p.payment_method
                    ORDER BY revenue DESC, p.payment_method ASC
                    """
                )
            rows = cursor.fetchall()

        labels = [r["payment_method"] for r in rows]
        values = [float(r["revenue"]) for r in rows]
        counts = [int(r["txn_count"]) for r in rows]
        total_rev = sum(values)

        story = None
        if rows and total_rev > 0:
            dom_label = str(labels[0]).replace("_", " ").upper()
            dom_share = round((values[0] / total_rev) * 100.0, 1)
            story = {
                "dominant_method": dom_label,
                "dominant_share_pct": dom_share,
                "headline": f"{dom_label} accounts for {dom_share}% of paid revenue",
            }

        return jsonify(
            {
                **_window_meta(window),
                "has_data": len(rows) > 0,
                "labels": labels,
                "values": values,
                "counts": counts,
                "story": story,
            }
        )
    except Exception as exc:
        logger.error("[ANALYTICS] Failed to load payment method distribution: %s", exc)
        return jsonify({"error": "Unable to load payment methods."}), 500


@bp.route("/api/analytics/top-customers")
@login_required
@role_required("Owner")
def top_customers():
    """Returns the top customers ranked by paid spending within the active period."""
    try:
        window = _parse_date_window(default_days=30)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    start_utc, end_utc = window["start_utc"], window["end_utc"]
    limit = _parse_int_arg("limit", default=5, min_val=1, max_val=20)

    try:
        with get_db_cursor() as cursor:
            if start_utc and end_utc:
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
                      AND o.status NOT IN ('cancelled', 'voided')
                      AND p.paid_at >= %s
                      AND p.paid_at < %s
                    GROUP BY c.customer_id, c.first_name, c.last_name
                    ORDER BY total_spent DESC, order_count DESC
                    LIMIT %s
                    """,
                    (start_utc, end_utc, limit),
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
                      AND o.status NOT IN ('cancelled', 'voided')
                    GROUP BY c.customer_id, c.first_name, c.last_name
                    ORDER BY total_spent DESC, order_count DESC
                    LIMIT %s
                    """,
                    (limit,),
                )
            rows = cursor.fetchall()

        labels = [f"{r['first_name']} {r['last_name']}".strip() for r in rows]
        values = [float(r["total_spent"]) for r in rows]
        counts = [int(r["order_count"]) for r in rows]

        story = None
        if rows:
            story = {
                "top_customer": labels[0],
                "top_spent": round(values[0], 2),
                "top_orders": counts[0],
                "headline": f"{labels[0]} leads with {counts[0]} paid {'order' if counts[0] == 1 else 'orders'}",
            }

        return jsonify(
            {
                **_window_meta(window),
                "has_data": len(rows) > 0,
                "labels": labels,
                "values": values,
                "counts": counts,
                "story": story,
            }
        )
    except Exception as exc:
        logger.error("[ANALYTICS] Failed to load top customers: %s", exc)
        return jsonify({"error": "Unable to load top customers."}), 500


# --- Business Question & Storytelling Charts (Tasks 11 & 12) ---


@bp.route("/api/analytics/peak-days")
@login_required
@role_required("Owner")
def peak_days():
    """
    Answers: "What is our peak day of the week?"
    Groups valid orders and revenue across Monday-Sunday in PHT (UTC+8).
    """
    try:
        window = _parse_date_window(default_days=30)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    start_utc, end_utc = window["start_utc"], window["end_utc"]

    try:
        with get_db_cursor() as cursor:
            if start_utc and end_utc:
                cursor.execute(
                    """
                    SELECT
                        WEEKDAY(DATE_ADD(created_at, INTERVAL 8 HOUR)) AS dow_idx,
                        COUNT(order_id) AS order_count,
                        COALESCE(SUM(total_amount), 0) AS revenue,
                        COUNT(DISTINCT DATE(DATE_ADD(created_at, INTERVAL 8 HOUR))) AS active_days
                    FROM orders
                    WHERE status NOT IN ('cancelled', 'voided')
                      AND created_at >= %s
                      AND created_at < %s
                    GROUP BY dow_idx
                    ORDER BY dow_idx ASC
                    """,
                    (start_utc, end_utc),
                )
            else:
                cursor.execute(
                    """
                    SELECT
                        WEEKDAY(DATE_ADD(created_at, INTERVAL 8 HOUR)) AS dow_idx,
                        COUNT(order_id) AS order_count,
                        COALESCE(SUM(total_amount), 0) AS revenue,
                        COUNT(DISTINCT DATE(DATE_ADD(created_at, INTERVAL 8 HOUR))) AS active_days
                    FROM orders
                    WHERE status NOT IN ('cancelled', 'voided')
                    GROUP BY dow_idx
                    ORDER BY dow_idx ASC
                    """
                )
            rows = cursor.fetchall()

        by_dow = {int(r["dow_idx"]): r for r in rows if r.get("dow_idx") is not None}

        order_counts: list[int] = []
        revenues: list[float] = []
        avg_revenues: list[float] = []

        for idx in range(7):
            row = by_dow.get(idx)
            cnt = int(row["order_count"]) if row else 0
            rev = float(row["revenue"]) if row else 0.0
            active = int(row["active_days"]) if row and row["active_days"] else 0
            order_counts.append(cnt)
            revenues.append(round(rev, 2))
            avg_revenues.append(round(rev / active, 2) if active > 0 else 0.0)

        total_orders = sum(order_counts)
        total_revenue = sum(revenues)
        has_data = total_orders > 0

        story = None
        peak_index = -1
        if has_data:
            # Rank peak day primarily by revenue, breaking ties by order volume
            peak_index = max(range(7), key=lambda i: (revenues[i], order_counts[i]))
            peak_share = round((revenues[peak_index] / total_revenue) * 100.0, 1) if total_revenue > 0 else 0.0
            story = {
                "peak_index": peak_index,
                "peak_day": _WEEKDAY_FULL[peak_index],
                "peak_revenue": revenues[peak_index],
                "peak_orders": order_counts[peak_index],
                "peak_share_pct": peak_share,
                "headline": f"{_WEEKDAY_FULL[peak_index]} is your peak day ({peak_share}% of sales)",
            }

        return jsonify(
            {
                **_window_meta(window),
                "has_data": has_data,
                "labels": list(_WEEKDAY_SHORT),
                "full_labels": list(_WEEKDAY_FULL),
                "values": revenues,
                "counts": order_counts,
                "avg_revenues": avg_revenues,
                "peak_index": peak_index,
                "story": story,
            }
        )
    except Exception as exc:
        logger.error("[ANALYTICS] Failed to load peak days breakdown: %s", exc)
        return jsonify({"error": "Unable to load peak day analysis."}), 500


@bp.route("/api/analytics/peak-hours")
@login_required
@role_required("Owner")
def peak_hours():
    """
    Answers: "What are our busiest counter drop-off hours?"
    Aggregates valid order volume by PHT hour of day to guide shift staffing.
    """
    try:
        window = _parse_date_window(default_days=30)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    start_utc, end_utc = window["start_utc"], window["end_utc"]

    try:
        with get_db_cursor() as cursor:
            if start_utc and end_utc:
                cursor.execute(
                    """
                    SELECT
                        HOUR(DATE_ADD(created_at, INTERVAL 8 HOUR)) AS hour_pht,
                        COUNT(order_id) AS order_count,
                        COALESCE(SUM(total_amount), 0) AS revenue
                    FROM orders
                    WHERE status NOT IN ('cancelled', 'voided')
                      AND created_at >= %s
                      AND created_at < %s
                    GROUP BY hour_pht
                    ORDER BY hour_pht ASC
                    """,
                    (start_utc, end_utc),
                )
            else:
                cursor.execute(
                    """
                    SELECT
                        HOUR(DATE_ADD(created_at, INTERVAL 8 HOUR)) AS hour_pht,
                        COUNT(order_id) AS order_count,
                        COALESCE(SUM(total_amount), 0) AS revenue
                    FROM orders
                    WHERE status NOT IN ('cancelled', 'voided')
                    GROUP BY hour_pht
                    ORDER BY hour_pht ASC
                    """
                )
            rows = cursor.fetchall()

        by_hour = {int(r["hour_pht"]): r for r in rows if r.get("hour_pht") is not None}
        has_data = len(by_hour) > 0

        if not has_data:
            return jsonify(
                {
                    **_window_meta(window),
                    "has_data": False,
                    "labels": [],
                    "hours": [],
                    "counts": [],
                    "values": [],
                    "peak_index": -1,
                    "story": None,
                }
            )

        # Cover standard shop window (7 AM - 8 PM) and auto-expand if orders fall outside it
        min_hr = min(7, min(by_hour.keys()))
        max_hr = max(20, max(by_hour.keys()))

        hours = list(range(min_hr, max_hr + 1))
        labels = [_format_hour_label(hr) for hr in hours]
        counts = [int(by_hour[hr]["order_count"]) if hr in by_hour else 0 for hr in hours]
        revenues = [
            round(float(by_hour[hr]["revenue"]), 2) if hr in by_hour else 0.0
            for hr in hours
        ]

        total_orders = sum(counts)
        peak_index = max(range(len(counts)), key=lambda i: (counts[i], revenues[i]))
        peak_hour = hours[peak_index]
        next_hour_label = _format_hour_label((peak_hour + 1) % 24)
        peak_window = f"{labels[peak_index]} – {next_hour_label}"
        peak_share = round((counts[peak_index] / total_orders) * 100.0, 1) if total_orders > 0 else 0.0

        story = {
            "peak_index": peak_index,
            "peak_window": peak_window,
            "peak_orders": counts[peak_index],
            "peak_share_pct": peak_share,
            "headline": f"Busiest drop-off window: {peak_window} ({peak_share}% of orders)",
        }

        return jsonify(
            {
                **_window_meta(window),
                "has_data": True,
                "labels": labels,
                "hours": hours,
                "counts": counts,
                "values": revenues,
                "peak_index": peak_index,
                "story": story,
            }
        )
    except Exception as exc:
        logger.error("[ANALYTICS] Failed to load peak hours breakdown: %s", exc)
        return jsonify({"error": "Unable to load peak drop-off hours."}), 500


@bp.route("/api/analytics/customer-retention")
@login_required
@role_required("Owner")
def customer_retention():
    """
    Answers: "Are our customers coming back?"
    Classifies valid orders in the active period as New (customer's first-ever
    valid order) vs. Repeat (returning customer orders).
    """
    try:
        window = _parse_date_window(default_days=30)
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    start_utc, end_utc = window["start_utc"], window["end_utc"]

    try:
        with get_db_cursor() as cursor:
            # MIN(order_id) deterministically identifies each customer's first valid order
            if start_utc and end_utc:
                cursor.execute(
                    """
                    SELECT
                        CASE
                            WHEN o.order_id = first_orders.first_order_id THEN 'New'
                            ELSE 'Repeat'
                        END AS segment,
                        COUNT(o.order_id) AS order_count,
                        COUNT(DISTINCT o.customer_id) AS customer_count,
                        COALESCE(SUM(o.total_amount), 0) AS revenue
                    FROM orders o
                    JOIN (
                        SELECT customer_id, MIN(order_id) AS first_order_id
                        FROM orders
                        WHERE status NOT IN ('cancelled', 'voided')
                        GROUP BY customer_id
                    ) first_orders ON o.customer_id = first_orders.customer_id
                    WHERE o.status NOT IN ('cancelled', 'voided')
                      AND o.created_at >= %s
                      AND o.created_at < %s
                    GROUP BY segment
                    """,
                    (start_utc, end_utc),
                )
            else:
                cursor.execute(
                    """
                    SELECT
                        CASE
                            WHEN o.order_id = first_orders.first_order_id THEN 'New'
                            ELSE 'Repeat'
                        END AS segment,
                        COUNT(o.order_id) AS order_count,
                        COUNT(DISTINCT o.customer_id) AS customer_count,
                        COALESCE(SUM(o.total_amount), 0) AS revenue
                    FROM orders o
                    JOIN (
                        SELECT customer_id, MIN(order_id) AS first_order_id
                        FROM orders
                        WHERE status NOT IN ('cancelled', 'voided')
                        GROUP BY customer_id
                    ) first_orders ON o.customer_id = first_orders.customer_id
                    WHERE o.status NOT IN ('cancelled', 'voided')
                    GROUP BY segment
                    """
                )
            rows = cursor.fetchall()

        by_segment = {r["segment"]: r for r in rows}
        repeat_orders = int(by_segment["Repeat"]["order_count"]) if "Repeat" in by_segment else 0
        new_orders = int(by_segment["New"]["order_count"]) if "New" in by_segment else 0
        repeat_rev = round(float(by_segment["Repeat"]["revenue"]), 2) if "Repeat" in by_segment else 0.0
        new_rev = round(float(by_segment["New"]["revenue"]), 2) if "New" in by_segment else 0.0
        repeat_customers = int(by_segment["Repeat"]["customer_count"]) if "Repeat" in by_segment else 0
        new_customers = int(by_segment["New"]["customer_count"]) if "New" in by_segment else 0

        total_orders = repeat_orders + new_orders
        has_data = total_orders > 0

        story = None
        if has_data:
            repeat_share = round((repeat_orders / total_orders) * 100.0, 1)
            story = {
                "repeat_order_share_pct": repeat_share,
                "repeat_orders": repeat_orders,
                "new_orders": new_orders,
                "headline": f"{repeat_share}% of orders come from returning customers",
            }

        return jsonify(
            {
                **_window_meta(window),
                "has_data": has_data,
                "labels": ["Repeat Customers", "New Customers"],
                "counts": [repeat_orders, new_orders],
                "values": [repeat_rev, new_rev],
                "customers": [repeat_customers, new_customers],
                "story": story,
            }
        )
    except Exception as exc:
        logger.error("[ANALYTICS] Failed to load customer retention: %s", exc)
        return jsonify({"error": "Unable to load customer retention."}), 500