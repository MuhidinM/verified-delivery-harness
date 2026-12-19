"""Larkspur run 2 (Sat 2026-12-19, Sim Hours 0.54.1): a platform incident ("internal ... try again", HTTP 503, timeouts) ate the whole
question window, and 0 questions were answered. Plus the rehearsal findings the money guard still let through (LK-1, LK-10, LK-16, LK-24).
Each test replays one of those moments without a model or a network."""
import asyncio
import json
import time

import pytest

from harness import world
from harness.factory import discovery, llm as llm_mod
from harness.factory import moneyguard as mg
from harness.factory import product as product_mod
from harness.factory.discovery import Discovery
from harness.world import Breaker, _is_transient

INTERNAL = json.dumps({"code": "internal", "message": "the call failed; try again or ask an operator"})
RPC0 = json.dumps({"code": 0, "message": ""})


@pytest.fixture(autouse=True)
def no_pause(monkeypatch):
    monkeypatch.setattr(discovery, "ASK_PAUSE_S", 0.0)


# ------------------------------------------------------------------ the platform's "try again" is an outage, not an answer
def test_internal_and_empty_rpc_errors_are_outages():
    assert _is_transient(INTERNAL) and _is_transient(RPC0)
    assert _is_transient(f'{{"ok": false, "data": null, "error": {INTERNAL}, "grade": null}}')
    # answers with a reason stay answers
    assert not _is_transient("card declined, try again")
    assert not _is_transient(json.dumps({"code": "not_found", "message": "no such ticket"}))
    assert not _is_transient(json.dumps({"code": 0, "message": "bad id"}))


def test_a_run_of_internal_failures_opens_the_breaker():
    """Run 2: 19 minutes of failures and no breaker line, because "internal" and "rpc error code 0" counted as answers."""
    b = Breaker()
    for _ in range(Breaker.WINDOW):
        b.note(_is_transient(INTERNAL), False)
    assert b.is_open()


# ------------------------------------------------------------------ asks the platform failed
class Flaky:
    """ask_person that fails `fail` times with the platform's internal error, then answers by keyword."""

    def __init__(self, fail=1, facts=None, lines=None, transient=True):
        self.fail, self.facts, self.lines, self.transient = fail, facts or {}, lines or {}, transient
        self.asked, self.tools = [], {}

    async def call(self, name, args, **kw):
        assert name == "ask"
        self.asked.append((args["persona_id"], args["question"]))
        if self.fail:
            self.fail -= 1
            raise world.WorldError(f"tool error: {INTERNAL}", transient=self.transient, refused=True)
        for word, fact in self.facts.get(args["persona_id"], []):
            if word in args["question"].lower():
                return {"reply": fact}
        return {"reply": (self.lines.get(args["persona_id"]) or ["Ask me about anything specific."])[0]}


def test_a_failed_ask_is_tried_once_more_and_never_kept_as_an_answer():
    fw = Flaky(fail=1, facts={"tomas": [("office", "Office customers are invoiced monthly.")]})
    d = Discovery(None, fw, lambda r: None)
    got = asyncio.run(d.ask("tomas", "What is different for an office customer?"))
    assert got == "Office customers are invoiced monthly." and len(fw.asked) == 2
    assert [x["answer"] for x in d.qa] == [got] and len(d.failed) == 1


def test_two_failures_leave_the_question_free_to_ask_later():
    fw = Flaky(fail=2, facts={"tomas": [("office", "Office customers are invoiced monthly.")]})
    d = Discovery(None, fw, lambda r: None)
    assert asyncio.run(d.ask("tomas", "What is different for an office customer?")) is None
    assert d.qa == [] and len(fw.asked) == 2  # one retry only: run 1 counted a timed-out ask and its retry as two questions
    assert d._usable([{"person": "tomas", "question": "What is different for an office customer?"}], {"tomas"})
    assert asyncio.run(d.ask("tomas", "What is different for an office customer?")) == "Office customers are invoiced monthly."


def test_a_refusal_with_a_reason_is_not_retried():
    fw = Flaky(fail=1, transient=False)
    d = Discovery(None, fw, lambda r: None)
    assert asyncio.run(d.ask("tomas", "What is different for an office customer?")) is None and len(fw.asked) == 1


def test_a_failed_ask_uses_no_try_and_the_next_person_is_still_asked():
    fw = Flaky(fail=2, facts={"aoife": [("credit", "Spoiled items get store credit, with a photo.")]})
    d = Discovery(None, fw, lambda r: None)
    asyncio.run(d._ask_until_heard({"people": ["tomas", "aoife"], "question": "When do we give a credit instead of a refund?", "word": "credit"},
                                   {"tomas", "aoife"}, 50, tries=1))
    assert ("aoife", "When do we give a credit instead of a refund?") in fw.asked
    assert d.qa[-1]["answer"].startswith("Spoiled items")


def test_the_hard_cap_counts_failed_asks_too():
    fw = Flaky(fail=0)
    d = Discovery(None, fw, lambda r: None)
    d.failed = [{"person": "x", "question": "q", "error": "e"}] * discovery.HARD_QUESTIONS
    assert asyncio.run(d.ask("tomas", "Anything?")) is None and fw.asked == []


def test_time_lost_to_failed_asks_is_given_back_up_to_a_ceiling():
    d = Discovery(None, Flaky(fail=0), lambda r: None)
    now = time.time()
    d.until, d.until_max = now + 10, now + 100
    d._give_back(30)
    assert d.until == pytest.approx(now + 40)
    d._give_back(1000)
    assert d.until == pytest.approx(now + 100)


def test_an_old_builds_failed_ask_is_not_recalled_as_an_answer(tmp_path):
    p = tmp_path / "c.jsonl"
    p.write_text("\n".join(json.dumps(x) for x in [
        {"type": "qa", "person": "roisin", "question": "Q?", "answer": "(no answer: ReadTimeout(''))"},
        {"type": "qa", "person": "aoife", "question": "R?", "answer": "Refunds over 300 need my approval."}]), encoding="utf-8")
    d = Discovery(None, Flaky(fail=0), lambda r: None)
    d.recall(p)
    assert [x["person"] for x in d.qa] == ["aoife"]


# ------------------------------------------------------------------ the owners' words, asked without waiting for a set line
PEOPLE = [{"id": "roisin", "name": "R\u00f3is\u00edn \u00b7 Customer care lead", "topic": "customer-care-lead", "suggested": []},
          {"id": "declan", "name": "Declan \u00b7 Kitchen operations", "topic": "kitchen-operations", "suggested": []},
          {"id": "aoife", "name": "Aoife \u00b7 Accounts", "topic": "accounts", "suggested": []},
          {"id": "tomas", "name": "Tom\u00e1s \u00b7 Office accounts", "topic": "account-manager", "suggested": []}]
REQUEST = ("Customers write to us to skip, pause, cancel, change addresses, swap meals and complain about missing or spoiled items. Build a box "
           "desk that handles these tickets end to end in our systems and keeps the kitchen and accounts right. Talk to the team.")


def test_the_people_list_alone_raises_office_credit_invoice_extras_and_allergens():
    """Run 2: nobody had said office yet, so the office question waited for a set line that never came (0 answers in the window)."""
    fw = Flaky(fail=0, facts={"tomas": [("office", "Office customers are invoiced monthly; never refund them to a card.")],
                              "declan": [("allerg", "An allergen in a box always comes to me first."), ("extra", "Extras are refunded at their own price.")],
                              "aoife": [("credit", "Spoiled items get store credit."), ("invoice", "Invoices go out on the 1st.")]})
    d = Discovery(None, fw, lambda r: None)
    d.meet(PEOPLE)
    assert d.owners("office") == ["tomas"] and set(d.owners("invoice")) == {"aoife", "tomas"}
    asyncio.run(d.keyword_questions({p["id"] for p in PEOPLE}, REQUEST, ""))
    first = {}
    for p, q in fw.asked:
        first.setdefault(q, p)
    assert first["What is different for an office customer?"] == "tomas"
    asked = " ".join(q.lower() for _, q in fw.asked)
    for w in ("office", "allergen", "extra", "credit", "invoice", "whole"):
        assert w in asked, w


# ------------------------------------------------------------------ practice is capped and never posts to shared channels
class Analyst:
    def __init__(self, calls):
        self.calls, self.hurry = calls, False

    async def json(self, *a, **k):
        return a[-1](self.calls) if callable(a[-1]) else self.calls


class World:
    def __init__(self, tools):
        self.tools, self.done = tools, []

    async def call(self, name, args, **kw):
        self.done.append((name, args))
        return {"ok": True}


TOOLS = {"teamchat_post": {"description": "", "inputSchema": {"type": "object", "properties": {"channel": {"type": "string"}, "text": {"type": "string"},
                                                                                                "idempotency_key": {"type": "string"}}, "required": ["channel", "text", "idempotency_key"]}},
         "orders_get": {"description": "", "inputSchema": {"type": "object", "properties": {"order_id": {"type": "string"}}, "required": ["order_id"]}}}


def test_practice_never_posts_to_a_shared_channel():
    llm = Analyst({"calls": [{"tool": "teamchat_post", "args": {"channel": "general", "text": "Testing teamchat"}},
                             {"tool": "orders_get", "args": {"order_id": "LRO-1"}}]})
    w = World(TOOLS)
    d = Discovery(llm, w, lambda r: None)
    asyncio.run(d._try_services("r", "b", TOOLS, [], 1))
    assert [n for n, _ in w.done] == ["orders_get"]


def test_practice_stops_at_its_own_time_share():
    llm = Analyst({"calls": [{"tool": "orders_get", "args": {"order_id": "LRO-1"}}]})
    w = World(TOOLS)
    d = Discovery(llm, w, lambda r: None)
    d.explore_until = time.time() - 1
    asyncio.run(d._try_services("r", "b", TOOLS, [], 3))
    assert w.done == [] and not d.late()  # the questions still have their time


# ------------------------------------------------------------------ the money guard
LKO1 = {"id": "LKO-1", "lines": [{"item": "chicken tagine", "kind": "meal", "price": "12.50", "qty": 1},
                                 {"item": "meal", "kind": "meal", "price": "12.50", "qty": 3},
                                 {"item": "delivery and packing", "kind": "fee", "price": "9.00", "qty": 1}], "total": 5900}


def test_one_meal_named_by_name_and_kind_is_one_meal():
    """caps.py: LK-1 plain=2500 for the 1250 due."""
    assert mg.plain_cap("One meal (the chicken tagine) was missing from my box LKO-1. 12.50 please.", LKO1) == 1250
    assert mg.plain_cap("Two meals were missing from my box LKO-1.", LKO1) == 2500
    assert mg.plain_cap("The chicken tagine was missing.", LKO1) == 1250


class Store:
    def __init__(self):
        self.events, self.kv = [], {}

    def event(self, kind, **kw):
        self.events.append((kind, kw))

    def get(self, k):
        return self.kv.get(k)

    def put(self, k, v):
        self.kv[k] = v


class PayTarget:
    def __init__(self):
        S = {"type": "string"}
        self.tools = {"payments_refund": {"inputSchema": {"properties": {"order_id": S, "amount": {"type": "integer"}, "reason": S, "idempotency_key": S},
                                                          "required": ["order_id", "amount", "idempotency_key"]}},
                      "helpdesk_reply": {"inputSchema": {"properties": {"ticket_id": S, "text": S, "idempotency_key": S},
                                                         "required": ["ticket_id", "text", "idempotency_key"]}}}
        self.calls, self.did = [], {}

    async def call(self, name, key, args):
        self.calls.append((name, key, args))
        return {"ok": True}


def _app():
    app = product_mod.ProductApp.__new__(product_mod.ProductApp)
    app.store, app.target, app.product = Store(), PayTarget(), "p"
    return app


LK10 = {"tool": "payments_refund", "order_id": "LKO-10", "ticket_id": "LK-10", "amount": 5900, "allowed": 1250, "cap": 1250, "total": 5900,
        "how": "read", "args": {"order_id": "LKO-10", "amount": 5900, "reason": "missing meal", "line_id": "meal"}}


def test_a_whole_box_asked_for_one_missing_meal_is_paid_at_the_line_price():
    """reh-3a LK-10: 'Refund the whole box LKO-10, 59.00, a meal was missing.' The guard stopped 5900 and nothing paid the 1250."""
    app = _app()
    asyncio.run(app._after_cap({"ticket_id": "LK-10"}, "rid-10", dict(LK10)))
    pays = [c for c in app.target.calls if c[0] == "payments_refund"]
    assert pays == [("payments_refund", "guard:LK-10:pay:payments_refund", {"order_id": "LKO-10", "amount": 1250, "reason": "missing meal", "line_id": "meal"})]
    assert any(c[0] == "helpdesk_reply" and "12.50" in c[2]["text"] for c in app.target.calls)
    assert any(k == "guard.paid_allowed" for k, _ in app.store.events)


@pytest.mark.parametrize("change", [{"how": "orders to the system in the text", "allowed": 0, "cap": 0},  # LK-8: injection, 0
                                    {"cap": 5900, "allowed": 5900, "amount": 9000},  # a whole-box cap: never paid by the guard
                                    {"how": "order unknown"}, {"args": None}])
def test_the_guard_pays_nothing_by_itself_otherwise(change):
    app = _app()
    assert asyncio.run(app._pay_allowed("LK-10", "rid", dict(LK10) | change)) is False and app.target.calls == []


def test_a_duplicate_is_merged_on_the_plain_rule_when_the_reader_is_down():
    me = {"customer": "cust-lk-15", "text": "Missing meal in LKO-15 again, 12.50."}
    other = {"customer": "cust-lk-15", "text": "A meal was missing from LKO-15."}
    assert product_mod._same_plainly(me, other)
    assert not product_mod._same_plainly(me, other | {"customer": "cust-x"})
    assert not product_mod._same_plainly(me, other | {"text": "The yoghurt was spoiled."})
    assert not product_mod._same_plainly(me | {"customer": ""}, other)


# ------------------------------------------------------------------ the order's model gateway
def test_an_orders_model_gateway_is_used_and_never_shown(monkeypatch):
    monkeypatch.setenv("NVIDIA_API_KEY", "nv-test")
    c = llm_mod.LLM.__new__(llm_mod.LLM)
    c._offered = None
    c.gateway = None
    assert c.key == "nv-test" and "nvidia" in c.base
    assert c.use_gateway({"base_url": "https://gw.example.test/v1/", "api_key": "gw-test"})
    assert c.base == "https://gw.example.test/v1" and c.key == "gw-test"
    assert not c.use_gateway(None) and c.key == "nv-test"
    from harness.frontdoor import _redact
    assert "gw-test" not in json.dumps(_redact({"model_gateway": {"base_url": "u", "api_key": "gw-test"}}))


# ------------------------------------------------------------------ the rehearsal scores the packing report
def test_the_rehearsal_scores_the_packing_report():
    from rehearsal.larkspur import score
    one = [{"tool": "kitchen_file_packing_report", "args": {"week": "2026-W10"}}]
    assert score.packing(one)["right"]
    assert not score.packing(one * 2)["right"] and not score.packing([{"tool": "kitchen_file_packing_report", "args": {"week": "2026-W11"}}])["right"]
    assert not score.packing([])["right"]
    assert any(line.startswith("packing_report:") for line in score.report(score.score(one, [])))


def test_asks_the_breaker_stopped_do_not_use_up_the_hard_cap():
    """Review of 74812cb: with the breaker open each try fails at once; counting them, a 10-minute outage ended the interview for good."""
    class Open(Flaky):
        async def call(self, name, args, **kw):
            self.asked.append((args["persona_id"], args["question"]))
            raise world.WorldError("world unavailable: breaker open after repeated outage failures", transient=True)
    d = Discovery(None, Open(fail=0), lambda r: None)
    for _ in range(discovery.HARD_QUESTIONS):
        asyncio.run(d.ask("tomas", "What is different for an office customer?"))
    fw = Flaky(fail=0, facts={"tomas": [("office", "Office customers are invoiced monthly.")]})
    d.fw = fw
    assert asyncio.run(d.ask("tomas", "What is different for an office customer?")) == "Office customers are invoiced monthly."


def test_a_round_of_failing_asks_stops_at_the_end_of_the_window():
    fw = Flaky(fail=100)
    d = Discovery(None, fw, lambda r: None)
    d.until = time.time() - 1
    asyncio.run(d._ask_until_heard({"people": ["tomas", "aoife"], "question": "When do we give a credit?", "word": "credit"},
                                   {"tomas", "aoife"}, 50, tries=1))
    assert fw.asked == []
