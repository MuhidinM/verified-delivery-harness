"""Halden Trail returns policy as data. v1 = policy R1-R12; v2 = v1 + change order CO-1.

Amounts are Decimal dollars. Nothing here reads customer text.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal


@dataclass(frozen=True)
class Policy:
    version: str
    refund_window_days: int = 30          # R1
    late_window_days: int = 60            # R2
    defect_cover_days: int = 365          # R3
    label_fee: Decimal = Decimal("8.00")  # R5
    missing_parts_pct: Decimal = Decimal("0.15")  # R7
    approval_limit: Decimal = Decimal("250.00")   # R10 (strictly greater waits)
    max_returns_90d: int = 3              # R11 (> 3 hands off)
    # CO-1 (change order) fields; None in v1
    holiday_from: tuple[int, int] | None = None   # (month, day) inclusive
    holiday_to: tuple[int, int] | None = None
    holiday_window_days: int | None = None
    late_credit_bonus_pct: Decimal = Decimal("0")

    def refund_window(self, delivered_on: date) -> int:
        """R1 window for an order, with the CO-1 holiday extension when active."""
        if self.holiday_window_days and self.holiday_from and self.holiday_to:
            md = (delivered_on.month, delivered_on.day)
            if self.holiday_from <= md <= self.holiday_to:
                return self.holiday_window_days
        return self.refund_window_days

    @property
    def change_active(self) -> bool:
        return self.holiday_window_days is not None


POLICY_V1 = Policy(version="1.0.0")

POLICY_V2 = Policy(
    version="1.1.0",
    approval_limit=Decimal("150.00"),
    holiday_from=(11, 15),
    holiday_to=(12, 31),
    holiday_window_days=45,
    late_credit_bonus_pct=Decimal("0.10"),
)

POLICIES = {p.version: p for p in (POLICY_V1, POLICY_V2)}
