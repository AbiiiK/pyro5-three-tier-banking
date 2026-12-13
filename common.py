"""
Three-tier Banking Transfer System — Shared Utilities

Shared helpers used across the system, including Decimal money rounding (2 d.p.) and the transfer fee
calculation based on a tiered rate table with per-transfer caps.

Author: Abinayan Krishnamoorthy
"""

from decimal import Decimal, ROUND_HALF_UP

TWOPLACES = Decimal("0.01")


def money(x) -> Decimal:
    # Use Decimal for money and round to 2 dp consistently (avoids float rounding issues)
    return Decimal(str(x)).quantize(TWOPLACES, rounding=ROUND_HALF_UP)


def compute_fee(amount: Decimal) -> Decimal:
    # Fee is per-transfer based on the tier table, then capped and rounded
    amt = money(amount)

    if amt <= Decimal("2000.00"):
        return Decimal("0.00")

    tiers = [
        (Decimal("10000.00"), Decimal("0.0025"), Decimal("20.00")),
        (Decimal("20000.00"), Decimal("0.0020"), Decimal("25.00")),
        (Decimal("50000.00"), Decimal("0.00125"), Decimal("40.00")),
        (Decimal("100000.00"), Decimal("0.0008"), Decimal("50.00")),
        (Decimal("1E999"), Decimal("0.0005"), Decimal("100.00")),
    ]

    for upper, rate, cap in tiers:
        if amt <= upper:
            fee = min(amt * rate, cap)
            return money(fee)

    return Decimal("0.00")
