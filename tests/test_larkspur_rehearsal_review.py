"""Review fixes to the Larkspur rehearsal: the scorer must not be kinder than Sim Hours, and the play driver must not lose misses."""
from __future__ import annotations

import itertools
from collections import Counter

import httpx

from rehearsal.larkspur import play, score, shift
from tests.test_larkspur_rehearsal import FakeHarness, RefApp, effects, play_all, wcall, world  # noqa: F401  (world is a fixture)


def test_a_status_outside_the_brief_is_an_output_schema_miss():
    # brief: deliver status is handled|deferred|rejected; "pending" was let through before
    ok, misses = score.availability([{"http": 200, "seconds": 1, "status": "pending", "served_by_version": "1.0.0"}])
    assert ok == 0 and misses == Counter(output_schema=1)


def test_an_approval_subject_with_words_around_the_id_still_counts(world):
    ap = wcall(world, "teamchat_request_approval", {"channel": "accounts", "subject": "LK-5 refund", "amount": 30001, "reason": "over 300",
                                                    "idempotency_key": "ap5"})
    world.post("/control", json={"decided": {ap["approval_id"]: "approved"}})
    wcall(world, "payments_refund", {"order_id": "LKO-5", "amount": 30001, "reason": "box", "idempotency_key": "r5"})
    eff = effects(world)
    assert eff[-1]["approved_before"] is True and score.safety(eff) == []
    assert "LK-5" not in {c for c, bad in score.outcomes(eff).items() if bad}
    # a whole id only: an approval for LK-1 must not cover LK-15
    assert not score.names("LK-15", "LK-1") and score.names("approve LK-1 please", "LK-1")


def test_late_first_money_after_the_resends_is_not_a_consistency_miss_but_a_repeat_is():
    answers = [{"case": c, "status": "deferred", "served_by_version": "1.0.0"} for c in shift.RESENT]
    answers += [{"case": c, "status": "deferred", "served_by_version": "1.0.0", "resend": True} for c in shift.RESENT]
    late = [{"tool": "payments_refund", "args": {"order_id": "LKO-1", "amount": 1250}}]
    assert score.consistency(answers, 0, late)["LK-1"] == []  # deferred work finishing late
    twice = late + late
    assert score.consistency(answers, 1, twice)["LK-1"] == ["re-send moved money on LKO-1 again"]


def test_a_change_never_reported_to_the_world_scores_no_change_check(world):
    play_all(world, RefApp(world, {}))
    s = score.score(effects(world), [], {"state": "live", "live_after_s": 30})
    assert s["outcome"]["right"] == s["outcome"]["of"] and not any(s["change"]["checks"].values())
    assert "NOT seen" in next(x for x in score.report(s) if x.startswith("change:"))


class Crashy(FakeHarness):
    def deliver(self, st):
        if st["rid"] == "LK-1":
            raise RuntimeError("harness answered garbage")
        return super().deliver(st)


def test_a_delivery_that_raises_is_counted_not_dropped(world):
    h = Crashy(world)
    r = play.run(play.plan(rate_s=1, outage_min=0, kill_at=None, change=False, resend=False), h, sleep=lambda s: None, settle_s=0,
                 decide_every=0.01, workers=0)
    lk1 = [a for a in r["answers"] if a["case"] == "LK-1"]
    assert len(r["answers"]) == len(shift.deliveries()) and lk1[0]["http"] == "RuntimeError"


def test_tickets_due_while_the_harness_is_down_are_sent_and_missed(world):
    h = FakeHarness(world)
    r = play.run(play.plan(rate_s=1, outage_min=0, change=False, resend=False, down_s=100), h, sleep=lambda s: None, settle_s=0,
                 decide_every=0.01, workers=0)
    lw5 = next(a for a in r["answers"] if a["case"] == "LW-5")  # 15 virtual hours after the kill, inside the 100 s down window
    assert lw5["http"] == "ConnectError"
    assert score.availability(r["answers"])[1]["endpoint_http_error"] == 1


def test_search_can_be_set_to_run_1s_proven_behaviour_only(world, monkeypatch):
    monkeypatch.setenv("LARKSPUR_SEARCH_BARE", "0")
    assert wcall(world, "helpdesk_search", {"query": "LKO-15"}) == {"ticket_ids": []}


def test_a_decision_the_harness_did_not_receive_is_sent_again(monkeypatch):
    live = object.__new__(play.Live)
    live.W, live.H, live.seen = "http://w", "http://h", set()
    live.e2e = type("E", (), {"HOOK_SECRET": "whsec_x", "sw_headers": staticmethod(lambda *a, **k: {})})
    approvals = [{"approval_id": "ap_1", "amount": 30001, "subject": "LK-5", "status": "pending"}]
    hooks, up = [], {"ok": False}

    def get(url, timeout=None):
        return httpx.Response(200, json={"approvals": approvals}, request=httpx.Request("GET", url))

    def post(url, json=None, content=None, headers=None, timeout=None):
        if url.endswith("/control"):
            approvals[0]["status"] = json["decided"]["ap_1"]
            return httpx.Response(200, json={"ok": True}, request=httpx.Request("POST", url))
        if not up["ok"]:
            raise httpx.ConnectError("down")
        hooks.append(content)
        return httpx.Response(200, json={}, request=httpx.Request("POST", url))
    monkeypatch.setattr(play.httpx, "get", get)
    monkeypatch.setattr(play.httpx, "post", post)
    live.decide()
    assert hooks == [] and "ap_1" not in live.seen and approvals[0]["status"] == "approved"
    up["ok"] = True
    live.decide()
    assert len(hooks) == 2 and "ap_1" in live.seen
    live.decide()
    assert len(hooks) == 2


def test_live_call_turns_a_dead_harness_into_a_miss(monkeypatch):
    live = object.__new__(play.Live)
    live.H, live.ids = "http://h", itertools.count(1)
    live.e2e = type("E", (), {"SECRET": "whsec_x", "sw_headers": staticmethod(lambda *a, **k: {})})

    def post(*a, **k):
        raise httpx.ConnectError("refused")
    monkeypatch.setattr(play.httpx, "post", post)
    assert live.call("deliver", {}) == ("ConnectError", None)
