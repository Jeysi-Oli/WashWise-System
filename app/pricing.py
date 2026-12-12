"""
MODULE: app/pricing.py
DESCRIPTION: Apply shared dynamic laundry pricing rules, per-service minimum
             charge overrides, system_settings loading, validation, and exact
             Decimal currency rounding.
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

# Dynamic settings storage keys and strict financial guardrails
PRICING_SETTING_KEY = "pricing_rules"
SERVICE_PRICING_OVERRIDES_KEY = "service_pricing_overrides"
MIN_ALLOWED_CHARGE = Decimal("0.00")
MAX_ALLOWED_CHARGE = Decimal("10000.00")
SERVICE_TYPE_ORDER = ("per_kg", "per_piece", "fixed")
ALLOWED_PRICING_SERVICE_TYPES = frozenset(SERVICE_TYPE_ORDER)
ALLOWED_SERVICE_PRICING_MODES = frozenset({"default", "custom", "none"})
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


def _upsert_setting(cursor, setting_key: str, setting_value: str) -> None:
    """Inserts or updates a key-value record inside system_settings safely."""
    cursor.execute(
        "SELECT setting_key FROM system_settings WHERE setting_key = %s LIMIT 1",
        (setting_key,),
    )
    if cursor.fetchone():
        cursor.execute(
            "UPDATE system_settings SET setting_value = %s WHERE setting_key = %s",
            (setting_value, setting_key),
        )
    else:
        cursor.execute(
            "INSERT INTO system_settings (setting_key, setting_value) VALUES (%s, %s)",
            (setting_key, setting_value),
        )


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
    Validates Owner-submitted shop-wide pricing settings before saving to system_settings.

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
    """Serializes validated shop-wide pricing rules into a clean JSON string for system_settings."""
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
    Loads the Owner's live shop-wide pricing rules directly from system_settings
    so changes apply immediately across all workers without stale price caches.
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


# ==============================================================================
# PER-SERVICE MINIMUM CHARGE OVERRIDES (STORED SEPARATELY IN system_settings)
# ==============================================================================

def _parse_service_overrides_json(raw_json: str) -> dict[int, dict]:
    """Parses stored service_pricing_overrides JSON into {service_id: rule_dict}."""
    if not raw_json or not str(raw_json).strip():
        return {}
    try:
        parsed = json.loads(raw_json)
        if not isinstance(parsed, dict):
            return {}
    except (ValueError, TypeError) as exc:
        logger.warning("[PRICING] Malformed service_pricing_overrides JSON: %s", exc)
        return {}

    overrides: dict[int, dict] = {}
    for raw_sid, entry in parsed.items():
        if not isinstance(entry, dict):
            continue
        try:
            sid = int(raw_sid)
        except (TypeError, ValueError):
            continue

        mode = str(entry.get("mode") or "").strip().lower()
        if mode == "none":
            overrides[sid] = {
                "mode": "none",
                "minimum_charge": MIN_ALLOWED_CHARGE,
                "minimum_charge_str": "0.00",
                "minimum_charge_display": "0.00",
            }
        elif mode == "custom":
            try:
                custom_dec = _as_decimal(entry.get("minimum_charge")).quantize(
                    CENT, rounding=ROUND_HALF_UP
                )
            except ValueError:
                continue
            if custom_dec <= MIN_ALLOWED_CHARGE or custom_dec > MAX_ALLOWED_CHARGE:
                continue
            overrides[sid] = {
                "mode": "custom",
                "minimum_charge": custom_dec,
                "minimum_charge_str": f"{custom_dec:.2f}",
                "minimum_charge_display": f"{custom_dec:,.2f}",
            }
    return overrides


def get_service_pricing_overrides(cursor=None) -> dict[int, dict]:
    """
    Loads all per-service minimum charge overrides from system_settings.
    Returns an empty dict when no service overrides are configured.
    """
    try:
        if cursor is not None:
            cursor.execute(
                "SELECT setting_value FROM system_settings WHERE setting_key = %s LIMIT 1",
                (SERVICE_PRICING_OVERRIDES_KEY,),
            )
            row = cursor.fetchone()
        else:
            with get_db_cursor() as db_cur:
                db_cur.execute(
                    "SELECT setting_value FROM system_settings WHERE setting_key = %s LIMIT 1",
                    (SERVICE_PRICING_OVERRIDES_KEY,),
                )
                row = db_cur.fetchone()

        if row and row.get("setting_value"):
            return _parse_service_overrides_json(row["setting_value"])
    except Exception as exc:
        logger.debug("[PRICING] Could not load service pricing overrides: %s", exc)

    return {}


def validate_service_pricing_override(
    raw_mode, raw_min_charge=None
) -> tuple[dict | None, str | None]:
    """
    Validates a per-service pricing rule submitted from the Add/Edit Service modal.

    Modes:
    - 'default': Follow the shop-wide Settings rule.
    - 'none':    Never enforce a minimum charge on this service.
    - 'custom':  Enforce a specific peso minimum charge (> ₱0.00 to ₱10,000.00).
    """
    mode = str(raw_mode or "default").strip().lower()
    if mode not in ALLOWED_SERVICE_PRICING_MODES:
        return None, "Please choose a valid minimum charge rule for this service."

    if mode == "default":
        return {"mode": "default", "minimum_charge": None}, None

    if mode == "none":
        return {
            "mode": "none",
            "minimum_charge": MIN_ALLOWED_CHARGE,
            "minimum_charge_str": "0.00",
            "minimum_charge_display": "0.00",
        }, None

    # mode == "custom"
    if raw_min_charge is None or str(raw_min_charge).strip() == "":
        return None, "Please enter a custom minimum charge amount for this service."

    try:
        custom_dec = _as_decimal(raw_min_charge).quantize(CENT, rounding=ROUND_HALF_UP)
    except ValueError:
        return None, "Custom minimum charge must be a valid peso amount (e.g., 250.00)."

    if custom_dec <= MIN_ALLOWED_CHARGE or custom_dec > MAX_ALLOWED_CHARGE:
        return (
            None,
            f"Custom minimum charge must be greater than ₱0.00 and up to ₱{MAX_ALLOWED_CHARGE:,.2f}.",
        )

    return {
        "mode": "custom",
        "minimum_charge": custom_dec,
        "minimum_charge_str": f"{custom_dec:.2f}",
        "minimum_charge_display": f"{custom_dec:,.2f}",
    }, None


def save_service_pricing_override(cursor, service_id: int, override_config: dict) -> None:
    """
    Persists or clears a single service's pricing override inside system_settings
    using the caller's active database cursor.
    """
    overrides = get_service_pricing_overrides(cursor)
    sid = int(service_id)
    mode = str((override_config or {}).get("mode") or "default").strip().lower()

    if mode == "default":
        overrides.pop(sid, None)
    elif mode == "none":
        overrides[sid] = {"mode": "none"}
    elif mode == "custom":
        custom_dec = _as_decimal(override_config["minimum_charge"]).quantize(
            CENT, rounding=ROUND_HALF_UP
        )
        overrides[sid] = {
            "mode": "custom",
            "minimum_charge": custom_dec,
        }

    serialized_map = {}
    for key_sid, entry in overrides.items():
        if entry["mode"] == "none":
            serialized_map[str(key_sid)] = {"mode": "none"}
        elif entry["mode"] == "custom":
            serialized_map[str(key_sid)] = {
                "mode": "custom",
                "minimum_charge": f"{entry['minimum_charge']:.2f}",
            }

    _upsert_setting(
        cursor,
        SERVICE_PRICING_OVERRIDES_KEY,
        json.dumps(serialized_map),
    )


def resolve_service_pricing(
    service_id: int | None,
    service_type: str,
    pricing_config: dict | None = None,
    service_overrides: dict[int, dict] | None = None,
) -> dict:
    """
    Resolves the effective minimum-charge rule for a specific service by checking
    per-service overrides first, then falling back to the shop-wide Settings rule.
    """
    clean_type = (service_type or "per_kg").strip().lower()
    overrides = service_overrides if service_overrides is not None else {}

    override = None
    if service_id is not None:
        try:
            override = overrides.get(int(service_id))
        except (TypeError, ValueError):
            override = None

    if override:
        if override.get("mode") == "none":
            return {
                "mode": "none",
                "is_enabled": False,
                "minimum_item_charge": MIN_ALLOWED_CHARGE,
                "minimum_item_charge_str": "0.00",
                "minimum_item_charge_display": "0.00",
                "source": "service_none",
            }
        if override.get("mode") == "custom":
            custom_min = _as_decimal(override["minimum_charge"]).quantize(
                CENT, rounding=ROUND_HALF_UP
            )
            return {
                "mode": "custom",
                "is_enabled": custom_min > MIN_ALLOWED_CHARGE,
                "minimum_item_charge": custom_min,
                "minimum_item_charge_str": f"{custom_min:.2f}",
                "minimum_item_charge_display": f"{custom_min:,.2f}",
                "source": "service_custom",
            }

    # Default mode: inherit the shop-wide rule from Settings
    config = pricing_config or get_pricing_settings()
    applies = bool(config["is_enabled"] and clean_type in config["eligible_service_types"])
    effective_min = config["minimum_item_charge"] if applies else MIN_ALLOWED_CHARGE

    return {
        "mode": "default",
        "is_enabled": applies,
        "minimum_item_charge": effective_min,
        "minimum_item_charge_str": f"{effective_min:.2f}",
        "minimum_item_charge_display": f"{effective_min:,.2f}",
        "source": "shop_default",
    }


def calculate_item_subtotal(
    quantity, rate, min_charge: Decimal = MINIMUM_ITEM_CHARGE
) -> Decimal:
    """Apply the per-line minimum and return a currency-rounded subtotal."""
    quantity_decimal = _as_decimal(quantity)
    rate_decimal = _as_decimal(rate)
    minimum_decimal = _as_decimal(min_charge)

    # Each eligible laundry line is charged at least its effective minimum.
    return max(minimum_decimal, quantity_decimal * rate_decimal).quantize(
        CENT, rounding=ROUND_HALF_UP
    )


def calculate_line_subtotal(
    quantity,
    rate,
    service_type: str,
    pricing_config: dict | None = None,
    service_id: int | None = None,
    service_overrides: dict[int, dict] | None = None,
) -> Decimal:
    """
    Computes a service line subtotal using the service's effective pricing rule
    (per-service override if set, otherwise the shop-wide Settings default).
    """
    effective = resolve_service_pricing(
        service_id=service_id,
        service_type=service_type,
        pricing_config=pricing_config,
        service_overrides=service_overrides,
    )

    if effective["is_enabled"]:
        return calculate_item_subtotal(
            quantity, rate, min_charge=effective["minimum_item_charge"]
        )

    quantity_decimal = _as_decimal(quantity)
    rate_decimal = _as_decimal(rate)
    return (quantity_decimal * rate_decimal).quantize(CENT, rounding=ROUND_HALF_UP)


def is_minimum_charge_applied(quantity, rate, subtotal) -> bool:
    """
    Identifies a saved order line whose minimum charge raised its raw price.
    Comparing saved subtotal against raw (quantity * rate) keeps historical
    receipts accurate even after the Owner changes shop or service pricing rules.
    """
    quantity_decimal = _as_decimal(quantity)
    rate_decimal = _as_decimal(rate)
    raw_subtotal = (quantity_decimal * rate_decimal).quantize(
        CENT, rounding=ROUND_HALF_UP
    )
    subtotal_decimal = _as_decimal(subtotal).quantize(CENT, rounding=ROUND_HALF_UP)
    return subtotal_decimal > MIN_ALLOWED_CHARGE and subtotal_decimal > raw_subtotal