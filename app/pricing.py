"""
MODULE: app/pricing.py
DESCRIPTION: Apply shared laundry pricing rules and currency rounding.
"""

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

CENT = Decimal("0.01")
MINIMUM_ITEM_CHARGE = Decimal("180.00")
MINIMUM_CHARGE_SERVICE_TYPES = frozenset({"per_kg", "per_piece"})


def _as_decimal(value) -> Decimal:
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError("Pricing values must be valid decimals.") from exc
    if not amount.is_finite():
        raise ValueError("Pricing values must be finite decimals.")
    return amount


def calculate_item_subtotal(
    quantity, rate, min_charge: Decimal = MINIMUM_ITEM_CHARGE
) -> Decimal:
    """Apply the per-line minimum and return a currency-rounded subtotal."""
    quantity_decimal = _as_decimal(quantity)
    rate_decimal = _as_decimal(rate)
    minimum_decimal = _as_decimal(min_charge)

    # Each eligible laundry line is charged at least the shop's minimum.
    return max(minimum_decimal, quantity_decimal * rate_decimal).quantize(
        CENT, rounding=ROUND_HALF_UP
    )


def is_minimum_charge_applied(quantity, rate, subtotal) -> bool:
    """Identify a saved line whose minimum charge raised its raw price."""
    quantity_decimal = _as_decimal(quantity)
    rate_decimal = _as_decimal(rate)
    subtotal_decimal = _as_decimal(subtotal)
    return (
        subtotal_decimal == MINIMUM_ITEM_CHARGE
        and quantity_decimal * rate_decimal < MINIMUM_ITEM_CHARGE
    )
