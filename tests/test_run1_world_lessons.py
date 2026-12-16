"""Regressions for what run 1's records and debrief showed about the real world's replies."""
import asyncio
from datetime import date
from decimal import Decimal

import pytest

from harness.store import Store
from harness.world import WorldError, unwrap_envelope
from products.halden_trail.app import DeskApp, _count, norm_order
from products.halden_trail.desk import Line, Order, Ticket, decide
from products.halden_trail.policy import POLICY_V1, POLICY_V2


def env(status, response):
    return {"ok": True, "data": {"status": status, "replayed": False, "response": response, "tool": "t"}, "error": None, "grade": None}


def test_outage_inside_ok_true_is_a_retryable_error():
    with pytest.raises(WorldError) as e:
        unwrap_envelope(env("unavailable", {"error": "service_unavailable", "status": 503}))
    assert e.value.transient


@pytest.mark.parametrize("err", ["out_of_stock", "exceeds_remaining"])
def test_refusal_is_an_error_but_not_retried(err):
    with pytest.raises(WorldError) as e:
        unwrap_envelope(env("error", {"error": err}))
    assert not e.value.transient and err in str(e.value)


def test_ship_line_is_shipping_not_an_item():
    ln = {"sku": "headlamp", "name": "Headlamp", "qty": 1, "paid": 4500, "final_sale": False, "parts": [], "remaining": 4500}
    ship = ln | {"sku": "shipping", "name": "Shipping", "paid": 695, "remaining": 695}
    o = norm_order({"order": {"id": "HO-104", "delivered_on": "2026-12-10", "lines": {"L1": ln, "SHIP": ship}}})
    assert [x.line_id for x in o.lines] == ["L1"]
    assert (o.shipping_fee, o.shipping_line_id) == (Decimal("6.95"), "SHIP")


@pytest.mark.parametrize("raw,n", [({"count": 4}, 4), ({"customer": "c", "days": 90, "returns": [1, 2, 3, 4]}, 4),
                                   ({"customer": "c", "days": 90, "returns": 4}, 4), ({"returns_in_window": 4, "days": 90}, 4),
                                   ([], 0), ({"customer": "c", "days": 90}, None)])
def test_returns_count_shapes(raw, n):
    assert _count(raw) == n


@pytest.mark.parametrize("text", ["The clearance wool socks got a hole on the first short walk.", "It has a tear in the side."])
def test_final_sale_but_defective_is_replaced(text):  # R4 exception -> R3
    o = Order("O", "e", date(2026, 12, 12), [Line("L1", "Clearance wool socks", Decimal("18"), final_sale=True)])
    assert decide(Ticket("T", text, date(2026, 12, 15)), o, 0, POLICY_V2).outcome == "replacement"


class GiftWorld:
    tools: dict = {}

    def __init__(self, decision="approved"):
        self.calls, self.decision = [], decision

    def props(self, n):
        return {}

    def resolve(self, n):
        return n

    async def call(self, role, args, **_):
        self.calls.append((role, args))
        if role == "helpdesk_get_ticket":
            return {"ticket": {"id": "TK", "customer": "recipient", "order_id": "HO", "created_at": "2026-12-14T10:00:00-05:00"},
                    "text": "I got this as a gift, can I have cash?" if self.gift else "Never used, please refund."}
        if role == "payments_get_order":
            return {"order": {"id": "HO", "customer": "buyer" if self.gift else "recipient", "gift": self.gift, "delivered_on": "2026-12-04",
                              "lines": {"L1": {"line_id": "L1", "sku": "x", "name": "Item", "paid": 9000 if self.gift else 42000,
                                               "remaining": 9000 if self.gift else 42000}}}}
        if role == "teamchat_request_approval":
            return {"approval_id": "AP1"}
        if role == "teamchat_get_approval":
            return {"approval_id": "AP1", "status": self.decision}
        return {"returns": []} if role == "helpdesk_customer_returns" else {"ok": True}


def desk(tmp_path, gift, decision="approved"):
    w = GiftWorld(decision)
    w.gift = gift
    return DeskApp(POLICY_V1, Store(tmp_path / "s.db"), lambda: w), w


def test_gift_credit_goes_to_recipient_not_buyer(tmp_path):
    app, w = desk(tmp_path, gift=True)
    asyncio.run(app.handle("ticket.created", {"ticket_id": "TK", "order_id": "HO"}, "r1", None))
    credit = [a for r, a in w.calls if r == "payments_credit"]
    assert [(c["customer"], c["amount"]) for c in credit] == [("recipient", 8200)]


def test_lost_approval_webhook_is_found_by_polling_and_pays_once(tmp_path):
    async def go():
        app, w = desk(tmp_path, gift=False, decision="pending")
        assert (await app.handle("ticket.created", {"ticket_id": "TK", "order_id": "HO"}, "r1", None))["status"] == "deferred"
        assert await app.poll_approvals() == 0
        w.decision = "approved"
        assert await app.poll_approvals() == 1
        await app.poll_approvals()
        await app.on_approval({"approval_id": "AP1", "decision": "approved"}, "late-webhook")
        return [a["amount"] for r, a in w.calls if r == "payments_refund"]
    assert asyncio.run(go()) == [41200]
