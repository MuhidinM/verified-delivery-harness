"""World record shapes (Halden Trail world 2.0.0): cents, top-level ticket text, missing delivery date."""
from datetime import date
from decimal import Decimal

from products.halden_trail.app import norm_order, norm_ticket, to_world


def test_amounts_are_cents():
    o = norm_order({"order_id": "HT-1", "delivered_at": "2026-11-28",
                    "lines": [{"line_id": "L1", "name": "Jacket", "paid": 18000, "list_price": 18000, "remaining": 18000}]})
    assert o.lines[0].price_paid == Decimal("180") and o.lines[0].refunded == 0
    assert to_world(Decimal("172.00")) == 17200 and to_world("43.43") == 4343


def test_remaining_gives_refunded():
    o = norm_order({"order_id": "X", "delivered_at": "2026-12-01",
                    "lines": [{"line_id": "L1", "paid": 10000, "remaining": 2500}]})
    assert o.lines[0].refunded == Decimal("75")


def test_ticket_text_is_top_level():
    t = norm_ticket({"ticket_id": "T1", "ticket": {"ticket_id": "T1", "text": "", "customer": "C-9",
                                                  "created_at": "2026-12-14T09:00:00Z"},
                     "text": "Jacket too big, tags on."}, "2026-12-14T10:00:00Z")
    assert t.body == "Jacket too big, tags on." and t.customer_id == "C-9" and t.opened_on == date(2026, 12, 14)


def test_delivery_date_under_other_name_or_missing():
    assert norm_order({"order_id": "A", "deliveredOn": "2026-11-20", "lines": []}).delivered_on == date(2026, 11, 20)
    assert norm_order({"order_id": "B", "lines": []}).delivered_known is False
