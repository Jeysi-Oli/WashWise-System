"""
MODULE: app/services/ml_forecast.py
DESCRIPTION: Modular pure-NumPy ML forecasting engine for WashWise (Daily Revenue
             & Orders) with dynamic shop-location weather integration.
"""

from __future__ import annotations

import json
import logging
import os
import time
import urllib.request
import warnings
from datetime import datetime, timedelta, timezone
from typing import List, Optional

import joblib
import numpy as np
from pydantic import BaseModel, Field, field_validator

from app.db import get_db_cursor

logger = logging.getLogger(__name__)

# Philippine Standard Time (UTC+8)
PHT = timezone(timedelta(hours=8))

# Expected feature ordering matching the v2.0.0 Colab training pipeline
_EXPECTED_REV_FEATURES = (
    "day_of_week",
    "month",
    "is_weekend",
    "is_payday",
    "rain_prob",
    "is_rainy_day",
    "day_index",
    "lag_1_revenue",
    "lag_7_revenue",
    "rolling_7d_revenue",
)
_EXPECTED_ORD_FEATURES = (
    "day_of_week",
    "month",
    "is_weekend",
    "is_payday",
    "rain_prob",
    "is_rainy_day",
    "day_index",
    "lag_1_orders",
    "lag_7_orders",
    "rolling_7d_orders",
)

# Dynamic shop location & Open-Meteo forecast settings (defaults to San Jose, Batangas)
SHOP_LOCATION_SETTING_KEY = "shop_location"
DEFAULT_SHOP_LOCATION = {
    "name": "San Jose, Batangas",
    "latitude": 13.8778,
    "longitude": 121.1047,
}
WEATHER_CACHE_KEY = "cached_weather_batangas"
WEATHER_CACHE_TTL_SECONDS = 900  # 15 minutes

# Module-level caches so the .pkl bundle and weather load fast in production
_BUNDLE_CACHE: Optional[dict] = None
_WEATHER_CACHE: dict = {
    "fetched_at": 0.0,
    "location_key": "",
    "data": None,
    "source": None,
}


class ForecastRequestSchema(BaseModel):
    """Validated request contract for /api/analytics/forecast (GET or POST)."""

    horizon_days: int = Field(default=7, ge=1, le=14)
    rain_probs: Optional[List[float]] = Field(
        default=None,
        description="Optional override list of daily rain probabilities (0-100%).",
    )

    @field_validator("rain_probs")
    @classmethod
    def validate_rain_probs(
        cls, values: Optional[List[float]]
    ) -> Optional[List[float]]:
        if values is None:
            return None
        cleaned = []
        for prob in values:
            val = float(prob)
            if not (0.0 <= val <= 100.0):
                raise ValueError("Each rain_prob must be between 0 and 100.")
            cleaned.append(val)
        return cleaned


def _get_configured_shop_location() -> dict:
    """
    Reads the Owner-configured shop location (name, latitude, longitude) directly
    from system_settings to avoid circular imports with route blueprints.
    """
    try:
        with get_db_cursor() as cursor:
            cursor.execute(
                "SELECT setting_value FROM system_settings WHERE setting_key = %s LIMIT 1",
                (SHOP_LOCATION_SETTING_KEY,),
            )
            row = cursor.fetchone()
            if row and row.get("setting_value"):
                parsed = json.loads(row["setting_value"])
                name = str(parsed.get("name") or "").strip()
                lat = float(parsed["latitude"])
                lon = float(parsed["longitude"])
                if name and -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0:
                    return {
                        "name": name[:120],
                        "latitude": round(lat, 4),
                        "longitude": round(lon, 4),
                    }
    except Exception as exc:
        logger.debug("[ML FORECAST] Falling back to default shop location: %s", exc)

    return dict(DEFAULT_SHOP_LOCATION)


def _build_forecast_weather_url(latitude: float, longitude: float) -> str:
    """Constructs the Open-Meteo 14-day rain probability URL for the active shop."""
    return (
        "https://api.open-meteo.com/v1/forecast"
        f"?latitude={latitude:.4f}&longitude={longitude:.4f}"
        "&daily=precipitation_probability_max"
        "&timezone=Asia%2FManila&forecast_days=14"
    )


def invalidate_forecast_weather_cache() -> None:
    """Clears the cached 14-day rain outlook whenever the Owner updates shop location."""
    _WEATHER_CACHE["fetched_at"] = 0.0
    _WEATHER_CACHE["location_key"] = ""
    _WEATHER_CACHE["data"] = None
    _WEATHER_CACHE["source"] = None


def _verify_estimator_features(
    estimator, expected_features: tuple[str, ...], target_label: str
) -> None:
    """Log a warning if a retrained estimator's feature order drifts from inference."""
    trained_names = getattr(estimator, "feature_names_in_", None)
    if trained_names is None:
        return

    actual_tuple = tuple(str(name) for name in trained_names)
    if actual_tuple != expected_features:
        logger.warning(
            "[ML FORECAST] Feature order mismatch for %s model. Expected %s, got %s.",
            target_label,
            expected_features,
            actual_tuple,
        )


def _predict_single(estimator, feature_row: np.ndarray) -> float:
    """
    Run pure-NumPy inference (zero pandas overhead) while suppressing sklearn's
    benign feature-name warning for DataFrame-fitted tree estimators.
    """
    with warnings.catch_warnings():
        warnings.filterwarnings(
            "ignore",
            message="X does not have valid feature names",
            category=UserWarning,
        )
        return max(0.0, float(estimator.predict(feature_row)[0]))


def load_forecast_bundle(root_path: str) -> dict:
    """Load and cache the v2.0.0 Dual-Model Random Forest bundle from app/models/."""
    global _BUNDLE_CACHE
    if _BUNDLE_CACHE is not None:
        return _BUNDLE_CACHE

    model_path = os.path.join(root_path, "models", "washwise_sales_model.pkl")
    if not os.path.exists(model_path):
        raise FileNotFoundError(
            f"Forecasting model bundle not found at: {model_path}"
        )

    loaded = joblib.load(model_path)

    # Guardrail: catch forgotten legacy single-model .pkl file immediately
    if not isinstance(loaded, dict) or "models" not in loaded:
        raise ValueError(
            "Legacy single-estimator .pkl detected. Please replace "
            "app/models/washwise_sales_model.pkl with the v2.0.0 bundle from Google Colab."
        )

    # Verify trained feature order matches our 10-feature NumPy inference arrays
    _verify_estimator_features(
        loaded["models"]["revenue"]["estimator"], _EXPECTED_REV_FEATURES, "revenue"
    )
    _verify_estimator_features(
        loaded["models"]["orders"]["estimator"], _EXPECTED_ORD_FEATURES, "orders"
    )

    _BUNDLE_CACHE = loaded
    logger.info(
        "[ML FORECAST] Loaded WashWise bundle v%s (sklearn=%s).",
        loaded.get("bundle_version", "unknown"),
        loaded.get("library_versions", {}).get("scikit-learn", "unknown"),
    )
    return _BUNDLE_CACHE


def _get_cached_db_rain_prob(
    expected_location: str = "", default_prob: float = 45.0
) -> float:
    """
    Read last persisted shop rain probability from system_settings, using it
    only when it matches the currently configured shop location.
    """
    try:
        with get_db_cursor() as cursor:
            cursor.execute(
                "SELECT setting_value FROM system_settings WHERE setting_key = %s LIMIT 1",
                (WEATHER_CACHE_KEY,),
            )
            row = cursor.fetchone()
            if row and row.get("setting_value"):
                payload = json.loads(row["setting_value"])
                cached_loc = str(payload.get("location") or "").strip().lower()
                if expected_location and cached_loc and cached_loc != expected_location.lower():
                    return default_prob
                if payload.get("rain_prob") is not None:
                    return float(payload["rain_prob"])
    except Exception as exc:
        logger.debug("[ML FORECAST] Unable to read DB weather cache: %s", exc)
    return default_prob


def get_shop_rain_outlook(
    horizon_days: int = 7, location: Optional[dict] = None
) -> tuple[list[dict], str]:
    """
    Fetch multi-day rain probability forecast for the configured shop location
    from Open-Meteo with a 15-minute location-aware cache and offline fallback.
    """
    loc = location or _get_configured_shop_location()
    location_name = loc["name"]
    latitude = loc["latitude"]
    longitude = loc["longitude"]
    location_key = f"{location_name}|{latitude:.4f}|{longitude:.4f}"

    now_ts = time.time()
    if (
        _WEATHER_CACHE["data"] is not None
        and _WEATHER_CACHE["location_key"] == location_key
        and (now_ts - _WEATHER_CACHE["fetched_at"]) < WEATHER_CACHE_TTL_SECONDS
        and len(_WEATHER_CACHE["data"]) >= horizon_days
    ):
        return _WEATHER_CACHE["data"][:horizon_days], str(_WEATHER_CACHE["source"])

    today_pht = datetime.now(PHT).date()

    try:
        req = urllib.request.Request(
            _build_forecast_weather_url(latitude, longitude),
            headers={"User-Agent": "WashWise-POS/2.0"},
        )
        with urllib.request.urlopen(req, timeout=3.0) as resp:
            payload = json.loads(resp.read().decode("utf-8"))

        daily = payload.get("daily") or {}
        dates = daily.get("time") or []
        rain_probs = daily.get("precipitation_probability_max") or []

        outlook = []
        for idx in range(min(len(dates), 14)):
            rp = float(rain_probs[idx] if rain_probs[idx] is not None else 45.0)
            outlook.append({"date": dates[idx], "rain_prob": round(rp, 1)})

        if len(outlook) >= horizon_days:
            _WEATHER_CACHE["fetched_at"] = now_ts
            _WEATHER_CACHE["location_key"] = location_key
            _WEATHER_CACHE["data"] = outlook
            _WEATHER_CACHE["source"] = "open-meteo-live"
            return outlook[:horizon_days], "open-meteo-live"

    except Exception as exc:
        logger.warning(
            "[ML FORECAST] Open-Meteo forecast unavailable for '%s', using fallback: %s",
            location_name,
            exc,
        )

    # Offline fallback: use cached shop weather reading from system_settings
    fallback_prob = _get_cached_db_rain_prob(
        expected_location=location_name, default_prob=45.0
    )
    fallback_outlook = [
        {
            "date": (today_pht + timedelta(days=offset)).isoformat(),
            "rain_prob": round(fallback_prob, 1),
        }
        for offset in range(horizon_days)
    ]
    return fallback_outlook, "db-cache-fallback"


# Backward-compatible alias for any callers importing the previous helper name
get_batangas_rain_outlook = get_shop_rain_outlook


def fetch_trailing_7day_history(
    baselines: dict,
) -> tuple[list[float], list[float], str]:
    """
    Fetch the last 7 PHT calendar days of valid revenue & order counts from MySQL/TiDB.
    Converts PHT day boundaries to UTC timestamps so `created_at` indexes remain usable,
    excludes cancelled/voided orders, and falls back to calibrated shop baselines when
    recent live history is sparse (< 3 active days) so forecasts never collapse to zero.
    """
    today_pht = datetime.now(PHT).date()
    start_date = today_pht - timedelta(days=7)

    # Convert PHT midnight bounds to naive UTC timestamps for index-friendly SQL range scan
    start_utc = (
        datetime(start_date.year, start_date.month, start_date.day, tzinfo=PHT)
        .astimezone(timezone.utc)
        .replace(tzinfo=None)
    )
    end_utc = (
        datetime(today_pht.year, today_pht.month, today_pht.day, tzinfo=PHT)
        .astimezone(timezone.utc)
        .replace(tzinfo=None)
    )

    history_map: dict[str, tuple[float, float]] = {}

    try:
        with get_db_cursor() as cursor:
            cursor.execute(
                """
                SELECT
                    DATE(DATE_ADD(created_at, INTERVAL 8 HOUR)) AS pht_date,
                    COALESCE(SUM(total_amount), 0) AS daily_revenue,
                    COUNT(order_id) AS daily_orders
                FROM orders
                WHERE status NOT IN ('cancelled', 'voided')
                  AND created_at >= %s
                  AND created_at < %s
                GROUP BY pht_date
                ORDER BY pht_date ASC
                """,
                (
                    start_utc.strftime("%Y-%m-%d %H:%M:%S"),
                    end_utc.strftime("%Y-%m-%d %H:%M:%S"),
                ),
            )
            rows = cursor.fetchall()

        for row in rows:
            dt_val = row.get("pht_date")
            if dt_val is None:
                continue
            dt_key = dt_val.isoformat() if hasattr(dt_val, "isoformat") else str(dt_val)
            history_map[dt_key] = (
                float(row.get("daily_revenue") or 0.0),
                float(row.get("daily_orders") or 0.0),
            )
    except Exception as exc:
        logger.warning(
            "[ML FORECAST] Failed reading live order history, using baselines: %s",
            exc,
        )

    # Cold-start guardrail for sparse live databases / demos
    use_baseline_fallback = len(history_map) < 3
    rev_history: list[float] = []
    ord_history: list[float] = []

    for offset in range(7, 0, -1):
        day_key = (today_pht - timedelta(days=offset)).isoformat()
        if day_key in history_map:
            rev_val, ord_val = history_map[day_key]
        elif use_baseline_fallback:
            rev_val = float(baselines["avg_daily_revenue_php"])
            ord_val = float(baselines["avg_daily_orders"])
        else:
            rev_val, ord_val = 0.0, 0.0

        rev_history.append(rev_val)
        ord_history.append(ord_val)

    source_label = (
        "calibrated_baseline_fallback" if use_baseline_fallback else "live_db_history"
    )
    return rev_history, ord_history, source_label


def generate_washwise_forecast(
    root_path: str,
    req_data: ForecastRequestSchema,
) -> dict:
    """
    Run pure-NumPy multi-day recursive forecast for Daily Revenue and Order Volume,
    returning structured predictions, +-MAE confidence bands, and prescriptive advisories.
    """
    t_start = time.perf_counter()

    bundle = load_forecast_bundle(root_path)
    shop_loc = _get_configured_shop_location()
    origin_dt = datetime.strptime(bundle["origin_date"], "%Y-%m-%d").date()
    rev_meta = bundle["models"]["revenue"]
    ord_meta = bundle["models"]["orders"]
    baselines = bundle["business_baselines"]

    rev_est = rev_meta["estimator"]
    ord_est = ord_meta["estimator"]
    rev_mae = float(rev_meta["mae"])
    ord_mae = float(ord_meta["mae"])
    rain_threshold = float(baselines.get("rainy_threshold_prob", 55.0))
    payday_days = set(baselines.get("payday_days", [1, 15, 16, 29, 30, 31]))
    high_ord_thresh = float(baselines.get("high_demand_order_threshold", 19.0))
    low_ord_thresh = float(baselines.get("low_demand_order_threshold", 12.0))

    # 1. Resolve trailing 7-day history and weather outlook for the active shop location
    rev_buf, ord_buf, history_source = fetch_trailing_7day_history(baselines)
    horizon = req_data.horizon_days

    if req_data.rain_probs:
        today_pht = datetime.now(PHT).date()
        last_rp = req_data.rain_probs[-1]
        weather_outlook = [
            {
                "date": (today_pht + timedelta(days=i)).isoformat(),
                "rain_prob": round(
                    req_data.rain_probs[i] if i < len(req_data.rain_probs) else last_rp,
                    1,
                ),
            }
            for i in range(horizon)
        ]
        weather_source = "custom-request-payload"
    else:
        weather_outlook, weather_source = get_shop_rain_outlook(
            horizon, location=shop_loc
        )

    # 2. Run pure-NumPy recursive forecast loop (zero pandas dependency)
    forecasts = []
    labels = []
    rev_values = []
    rev_lower_list = []
    rev_upper_list = []
    ord_values = []
    ord_lower_list = []
    ord_upper_list = []
    weather_codes = []
    rain_probs_out = []

    for item in weather_outlook:
        f_date = datetime.strptime(item["date"], "%Y-%m-%d").date()
        rp = float(item["rain_prob"])
        dow = f_date.weekday()
        month = f_date.month
        is_weekend = 1 if dow >= 5 else 0
        is_payday = 1 if f_date.day in payday_days else 0
        is_rainy = 1 if rp >= rain_threshold else 0
        day_idx = max(0, (f_date - origin_dt).days)

        # Build exact 10-feature NumPy arrays matching REV_FEATURES & ORD_FEATURES order
        x_rev = np.array(
            [
                [
                    dow,
                    month,
                    is_weekend,
                    is_payday,
                    rp,
                    is_rainy,
                    day_idx,
                    rev_buf[-1],
                    rev_buf[-7],
                    float(np.mean(rev_buf[-7:])),
                ]
            ],
            dtype=float,
        )
        x_ord = np.array(
            [
                [
                    dow,
                    month,
                    is_weekend,
                    is_payday,
                    rp,
                    is_rainy,
                    day_idx,
                    ord_buf[-1],
                    ord_buf[-7],
                    float(np.mean(ord_buf[-7:])),
                ]
            ],
            dtype=float,
        )

        pred_rev = _predict_single(rev_est, x_rev)
        pred_ord = _predict_single(ord_est, x_ord)

        rev_low = round(max(0.0, pred_rev - rev_mae), 2)
        rev_high = round(pred_rev + rev_mae, 2)
        ord_low = max(0, int(round(pred_ord - ord_mae)))
        ord_high = int(round(pred_ord + ord_mae))

        # Prescriptive business advisory logic
        drivers = []
        if is_weekend:
            drivers.append("Weekend")
        if is_payday:
            drivers.append("Payday")
        if is_rainy:
            drivers.append("Rainy Weather")

        if pred_ord >= high_ord_thresh:
            demand_level = "HIGH"
            reason = " + ".join(drivers) if drivers else "Strong Recent Momentum"
            advisory = (
                f"High demand expected ({reason}) — pre-stock detergent/fabcon "
                "and assign full staff."
            )
        elif pred_ord <= low_ord_thresh:
            demand_level = "LOW"
            advisory = (
                "Lighter load expected — ideal window for machine maintenance "
                "or launching a midweek promo."
            )
        else:
            demand_level = "NORMAL"
            advisory = (
                "Normal demand expected — standard staffing and supplies are sufficient."
            )

        forecasts.append(
            {
                "date": f_date.isoformat(),
                "day_name": f_date.strftime("%a"),
                "rain_prob": round(rp, 1),
                "weather_code": is_rainy,
                "is_weekend": bool(is_weekend),
                "is_payday": bool(is_payday),
                "drivers": drivers,
                "predicted_revenue": round(pred_rev, 2),
                "revenue_lower": rev_low,
                "revenue_upper": rev_high,
                "predicted_orders": round(pred_ord, 1),
                "orders_lower": ord_low,
                "orders_upper": ord_high,
                "demand_level": demand_level,
                "advisory": advisory,
            }
        )

        labels.append(f_date.isoformat())
        rev_values.append(round(pred_rev, 2))
        rev_lower_list.append(rev_low)
        rev_upper_list.append(rev_high)
        ord_values.append(round(pred_ord, 1))
        ord_lower_list.append(ord_low)
        ord_upper_list.append(ord_high)
        weather_codes.append(is_rainy)
        rain_probs_out.append(round(rp, 1))

        # Recursive update so Day t+2 uses Day t+1 as its lag_1
        rev_buf.append(pred_rev)
        ord_buf.append(pred_ord)

    # 3. Executive summary & primary advisory banner for the UI
    peak_entry = max(forecasts, key=lambda x: x["predicted_revenue"])
    high_days = [f for f in forecasts if f["demand_level"] == "HIGH"]
    low_days = [f for f in forecasts if f["demand_level"] == "LOW"]

    if high_days:
        high_labels = ", ".join(
            f"{d['day_name']} ({d['date'][5:]})" for d in high_days[:3]
        )
        primary_advisory = (
            f"Peak demand alert on {high_labels} — pre-stock detergent/fabcon "
            "and schedule full staff for heavier drop-off volume."
        )
        advisory_tone = "high"
    elif low_days:
        low_labels = ", ".join(
            f"{d['day_name']} ({d['date'][5:]})" for d in low_days[:2]
        )
        primary_advisory = (
            f"Lighter workload projected on {low_labels} — good window for "
            "machine maintenance or a midweek laundry promo."
        )
        advisory_tone = "low"
    else:
        primary_advisory = (
            "Steady laundry demand projected across the upcoming week — "
            "standard staffing and inventory levels are sufficient."
        )
        advisory_tone = "normal"

    # Human-readable labels for the top demand drivers shown in the UI
    driver_labels = {
        "is_weekend": "Weekend Rush",
        "day_of_week": "Day of Week",
        "rain_prob": "Rain Probability",
        "is_payday": "Payday Window",
        "is_rainy_day": "Rainy Day Alert",
        "lag_7_revenue": "Last Week Sales",
        "lag_1_revenue": "Yesterday Sales",
        "rolling_7d_revenue": "7-Day Trend",
        "day_index": "Shop Growth",
        "month": "Seasonality",
    }
    raw_imp = rev_meta.get("feature_importance_pct", {})
    top_drivers = [
        {"feature": k, "label": driver_labels.get(k, k), "importance_pct": v}
        for k, v in list(raw_imp.items())[:4]
    ]

    infer_ms = round((time.perf_counter() - t_start) * 1000.0, 1)

    return {
        "has_data": True,
        "location": shop_loc["name"],
        "horizon_days": horizon,
        "labels": labels,
        "values": rev_values,
        "revenue_lower": rev_lower_list,
        "revenue_upper": rev_upper_list,
        "revenue_mae": rev_mae,
        "predicted_orders": ord_values,
        "orders_lower": ord_lower_list,
        "orders_upper": ord_upper_list,
        "orders_mae": ord_mae,
        "weather_context": weather_codes,
        "rain_probs": rain_probs_out,
        "forecasts": forecasts,
        "summary": {
            "total_projected_revenue": round(sum(rev_values), 2),
            "total_projected_orders": int(round(sum(ord_values))),
            "peak_day": peak_entry["date"],
            "peak_day_name": peak_entry["day_name"],
            "peak_revenue": peak_entry["predicted_revenue"],
            "peak_orders": peak_entry["predicted_orders"],
            "high_demand_days": len(high_days),
            "primary_advisory": primary_advisory,
            "advisory_tone": advisory_tone,
        },
        "model_info": {
            "algorithm": "Tuned Random Forest (Dual-Target)",
            "bundle_version": bundle.get("bundle_version", "2.0.0"),
            "revenue_metrics": rev_meta.get("test_metrics", {}),
            "orders_metrics": ord_meta.get("test_metrics", {}),
            "top_drivers": top_drivers,
            "weather_source": weather_source,
            "history_source": history_source,
            "inference_ms": infer_ms,
        },
    }