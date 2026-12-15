"""Regression: real Halden Trail tickets and orders recorded in run 1 (2026-12-15, fictional data).

Run 1 answered every ticket with R9 'send your order number' because world replies are wrapped
({"ok", "data": {"response": ...}}) and order lines are a dict. These cases pin the decisions the
desk must make on the real shapes, including the wording misses found by replaying run 1
('wrong size' is not Halden's error, 'lost the rain cover' is R7, 'keeping the pot' is R12,
'sole split after normal hiking' is a defect under R3).
"""
import json
from pathlib import Path

import pytest

from harness.world import unwrap_envelope
from products.halden_trail.app import norm_order, norm_ticket
from products.halden_trail.desk import decide
from products.halden_trail.policy import POLICY_V1

CASES = json.loads((Path(__file__).parent / "data" / "run1_cases.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("case", CASES, ids=[c["ticket"]["ticket_id"] for c in CASES])
def test_run1_case(case):
    t = norm_ticket(case["ticket"], "2026-12-14T12:00:00Z")
    o = norm_order(case["order"])
    d = decide(t, o, 0, POLICY_V1)
    assert d.outcome == case["outcome"], (d.outcome, d.rules, d.internal_note)
    if case["amount"]:
        assert d.money_total == case["amount"], (d.money_total, d.trace)


def test_envelope_unwrap():
    body = {"ok": True, "data": {"status": "ok", "replayed": False, "response": {"order": {"id": "HO-1"}}, "tool": "x"},
            "error": None, "grade": None}
    assert unwrap_envelope(body) == {"order": {"id": "HO-1"}}
