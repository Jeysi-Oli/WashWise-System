"""
MODULE: app/pricing.py
DESCRIPTION: Apply shared dynamic laundry pricing rules, system_settings loading,
             validation, and exact Decimal currency rounding.
"""

import json
import logging
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from app.db import get_db_cursor

logger = logging.getLogger(__name__)

CENT = Decimal("0.01")

# Default fallback rules used when system_settings has no custom pricing_rules entry
DEFAULT_MINIMUM_ITEM_CHARGE = Decimal("180.00")
DEFAULT_MINIMUM_CHARGE_SERVICE_TYPES = frozenset({"per_kg", "per_piece"})

# Backward-compatible aliases for existing imports
MINIMUM_ITEM_CHARGE = DEFAULT_MINIMUM_ITEM_CHARGE
MINIMUM_CHARGE_SERVICE_TYPES = DEFAULT_MINIMUM_CHARGE_SERVICE_TYPES

# Dynamic settings storage key and strict financial guardrails
PRICING_SETTING_KEY = "pricing_rules"
MIN_ALLOWED_CHARGE = Decimal("0.00")
MAX_ALLOWED_CHARGE = Decimal("10000.00")
SERVICE_TYPE_ORDER = ("per_kg", "per_piece", "fixed")
ALLOWED_PRICING_SERVICE_TYPES = frozenset(SERVICE_TYPE_ORDER)
SERVICE_TYPE_LABELS = {
    "per_kg": "Per Kilogram (per_kg)",
    "per_piece": "Per Piece (per_piece)",
    "fixed": "Fixed Rate (fixed)",
}


def _as_decimal(value) -> Decimal:
    """Safely converts numeric input into a finite Decimal."""
    try:
        amount = Decimal(str(value).strip())
    except (InvalidOperation, TypeError, ValueError, AttributeError) as exc:
        raise ValueError("Pricing values must be valid decimals.") from exc
    if not amount.is_finite():
        raise ValueError("Pricing values must be finite decimals.")
    return amount


def _normalize_service_types(raw_types) -> list[str]:
    """Filters and orders eligible service types strictly against the allowed whitelist."""
    if not raw_types or isinstance(raw_types, (str, bytes)):
        return []
    cleaned = {
        str(item).strip().lower()
        for item in raw_types
        if str(item).strip().lower() in ALLOWED_PRICING_SERVICE_TYPES
    }
    return [svc_type for svc_type in SERVICE_TYPE_ORDER if svc_type in cleaned]


def _build_pricing_dict(min_charge: Decimal, eligible_types: list[str]) -> dict:
    """Packages validated pricing rules into a consistent structure for Python, Jinja, and JS."""
    quantized_min = min_charge.quantize(CENT, rounding=ROUND_HALF_UP)
    eligible_set = frozenset(eligible_types)
    is_enabled = quantized_min > MIN_ALLOWED_CHARGE and len(eligible_set) > 0
    is_default = (
        quantized_min == DEFAULT_MINIMUM_ITEM_CHARGE
        and eligible_set == DEFAULT_MINIMUM_CHARGE_SERVICE_TYPES
    )
    return {
        "minimum_item_charge": quantized_min,
        "minimum_item_charge_float": float(quantized_min),
        "minimum_item_charge_str": f"{quantized_min:.2f}",
        "minimum_item_charge_display": f"{quantized_min:,.2f}",
        "eligible_service_types": eligible_set,
        "eligible_service_types_list": eligible_types,
        "is_enabled": is_enabled,
        "is_default": is_default,
    }


def get_default_pricing_settings() -> dict:
    """Returns the standard default WashWise pricing rules (₱180.00 for per_kg & per_piece)."""
    return _build_pricing_dict(
        DEFAULT_MINIMUM_ITEM_CHARGE,
        _normalize_service_types(DEFAULT_MINIMUM_CHARGE_SERVICE_TYPES),
    )


def validate_pricing_rules(raw_min_charge, raw_service_types) -> tuple[dict | None, str | None]:
    """
    Validates Owner-submitted pricing settings before saving to system_settings.

    Returns:
        tuple[dict | None, str | None]: (normalized_pricing_dict, error_message)
    """
    if raw_min_charge is None or str(raw_min_charge).strip() == "":
        return None, "Please enter a valid minimum charge amount (use 0.00 to disable)."

    try:
        min_dec = _as_decimal(raw_min_charge).quantize(CENT, rounding=ROUND_HALF_UP)
    except ValueError:
        return None, "Minimum charge must be a valid peso amount (e.g., 180.00)."

    if min_dec < MIN_ALLOWED_CHARGE or min_dec > MAX_ALLOWED_CHARGE:
        return (
            None,
            f"Minimum charge must be between ₱{MIN_ALLOWED_CHARGE:,.2f} and ₱{MAX_ALLOWED_CHARGE:,.2f}.",
        )

    eligible_list = _normalize_service_types(raw_service_types)
    if min_dec > MIN_ALLOWED_CHARGE and not eligible_list:
        return (
            None,
            "Select at least one eligible service type, or set the minimum charge to ₱0.00 to disable it.",
        )

    return _build_pricing_dict(min_dec, eligible_list), None


def serialize_pricing_rules(pricing_config: dict) -> str:
    """Serializes validated pricing rules into a clean JSON string for system_settings."""
    min_dec = _as_decimal(pricing_config["minimum_item_charge"]).quantize(
        CENT, rounding=ROUND_HALF_UP
    )
    eligible_list = _normalize_service_types(
        pricing_config.get("eligible_service_types_list")
        or pricing_config.get("eligible_service_types")
    )
    return json.dumps(
        {
            "minimum_item_charge": f"{min_dec:.2f}",
            "eligible_service_types": eligible_list,
        }
    )


def _parse_stored_pricing_json(raw_json: str) -> dict | None:
    """Parses stored pricing_rules JSON safely; returns None if empty or malformed."""
    if not raw_json or not str(raw_json).strip():
        return None
    try:
        parsed = json.loads(raw_json)
        if not isinstance(parsed, dict):
            return None
        min_dec = _as_decimal(parsed.get("minimum_item_charge")).quantize(
            CENT, rounding=ROUND_HALF_UP
        )
        if min_dec < MIN_ALLOWED_CHARGE or min_dec > MAX_ALLOWED_CHARGE:
            return None
        eligible_list = _normalize_service_types(parsed.get("eligible_service_types"))
        return _build_pricing_dict(min_dec, eligible_list)
    except (ValueError, TypeError, KeyError) as exc:
        logger.warning("[PRICING] Malformed pricing_rules in system_settings: %s", exc)
        return None


def get_pricing_settings(cursor=None) -> dict:
    """
    Loads the Owner's live pricing rules directly from system_settings so
    changes apply immediately across all workers without stale price caches.
    Reuses an existing DB cursor when provided, falling back safely to defaults.
    """
    try:
        if cursor is not None:
            cursor.execute(
                "SELECT setting_value FROM system_settings WHERE setting_key = %s LIMIT 1",
                (PRICING_SETTING_KEY,),
            )
            row = cursor.fetchone()
        else:
            with get_db_cursor() as db_cur:
                db_cur.execute(
                    "SELECT setting_value FROM system_settings WHERE setting_key = %s LIMIT 1",
                    (PRICING_SETTING_KEY,),
                )
                row = db_cur.fetchone()

        if row and row.get("setting_value"):
            parsed = _parse_stored_pricing_json(row["setting_value"])
            if parsed is not None:
                return parsed
    except Exception as exc:
        logger.debug("[PRICING] Falling back to default pricing rules: %s", exc)

    return get_default_pricing_settings()


def calculate_item_subtotal(
    quantity, rate, min_charge: Decimal = MINIMUM_ITEM_CHARGE
) -> Decimal:
    """Apply the per-line minimum and return a currency-rounded subtotal."""
    quantity_decimal = _as_decimal(quantity)
    rate_decimal = _as_decimal(rate)
    minimum_decimal = _as_decimal(min_charge)

    # Each eligible laundry line is charged at least the shop's active minimum.
    return max(minimum_decimal, quantity_decimal * rate_decimal).quantize(
        CENT, rounding=ROUND_HALF_UP
    )


def calculate_line_subtotal(
    quantity, rate, service_type: str, pricing_config: dict | None = None
) -> Decimal:
    """
    Computes a service line subtotal using the shop's active dynamic pricing rules.
    Applies the configured minimum charge only when enabled and the service type is eligible.
    """
    config = pricing_config or get_pricing_settings()
    clean_type = (service_type or "per_kg").strip().lower()

    if config["is_enabled"] and clean_type in config["eligible_service_types"]:
        return calculate_item_subtotal(
            quantity, rate, min_charge=config["minimum_item_charge"]
        )

    quantity_decimal = _as_decimal(quantity)
    rate_decimal = _as_decimal(rate)
    return (quantity_decimal * rate_decimal).quantize(CENT, rounding=ROUND_HALF_UP)


def is_minimum_charge_applied(quantity, rate, subtotal) -> bool:
    """
    Identifies a saved order line whose minimum charge raised its raw price.
    Comparing saved subtotal against raw (quantity * rate) keeps historical
    receipts accurate even after the Owner changes the shop's minimum charge.
    """
    quantity_decimal = _as_decimal(quantity)
    rate_decimal = _as_decimal(rate)
    raw_subtotal = (quantity_decimal * rate_decimal).quantize(
        CENT, rounding=ROUND_HALF_UP
    )
    subtotal_decimal = _as_decimal(subtotal).quantize(CENT, rounding=ROUND_HALF_UP)
    return subtotal_decimal > MIN_ALLOWED_CHARGE and subtotal_decimal > raw_subtotal