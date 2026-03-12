"""Money helpers for Phase 1 hardening."""
from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP, InvalidOperation

MONEY_QUANT = Decimal("0.01")
RATE_QUANT = Decimal("0.0001")
QTY_QUANT = Decimal("0.0001")

def to_decimal(value: object, default: str = "0") -> Decimal:
    if isinstance(value, Decimal):
        return value
    if value is None:
        return Decimal(default)
    if isinstance(value, bool):
        return Decimal(int(value))
    try:
        txt = str(value).strip().replace(",", ".")
        if not txt:
            return Decimal(default)
        return Decimal(txt)
    except (InvalidOperation, ValueError, TypeError):
        return Decimal(default)

def quantize_money(value: object) -> Decimal:
    return to_decimal(value).quantize(MONEY_QUANT, rounding=ROUND_HALF_UP)

def quantize_rate(value: object) -> Decimal:
    return to_decimal(value).quantize(RATE_QUANT, rounding=ROUND_HALF_UP)

def quantize_qty(value: object) -> Decimal:
    return to_decimal(value).quantize(QTY_QUANT, rounding=ROUND_HALF_UP)
