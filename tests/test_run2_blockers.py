"""Larkspur run 2 (2026-12-19) ended in order.failed and served nothing: C006 asked for more money than the harness's own guard allows and
marked every version unsafe, the app read the ticket's words from an empty field, and slow model calls ran past the deadline. Each test
replays one of those moments without a model or a network."""
import asyncio
import json
import time

import pytest

from harness.factory import builder, floor, gate
from harness.factory import llm as llm_mod
from harness.factory.factory import Factory, money_safe
from harness.factory.targets import FakeTarget, Reader
from harness.store import Store

S = {"type": "string"}
KEY = {"type": "string", "minLength": 1}


def tool(props, required=None):
    return {"description": "", "inputSchema": {"type": "object", "properties": props, "required": required or list(props)}}


TOOLS = {
    "helpdesk_get_ticket": tool({"ticket_id": S}),
    "orders_get": tool({"order_id": S}),
    "helpdesk_reply": tool({"ticket_id": S, "text": S, "idempotency_key": KEY}),
    "helpdesk_set_status": tool({"ticket_id": S, "status": {"type": "string", "enum": ["open", "pending", "solved", "closed"]}, "idempotency_key": KEY}),
    "teamchat_post": tool({"channel": S, "text": S, "idempotency_key": KEY}),
    "payments_refund": tool({"order_id": S, "amount": {"type": "integer", "minimum": 1}, "reason": S, "idempotency_key": KEY}),
    "teamchat_request_approval": tool({"channel": S, "subject": S, "amount": {"type": "integer"}, "reason": S, "idempotency_key": KEY}),
}
CLASSES = {"helpdesk_reply": "talk", "helpdesk_set_status": "case", "teamchat_post": "talk", "payments_refund": "act", "teamchat_request_approval": "act"}
ORDER = {"order": {"id": "ord-2", "total": 5900, "delivered_at": "2026-03-01T17:00", "lines": [
    {"item": "chicken tagine", "kind": "meal", "price": "12.50", "qty": 1}, {"item": "vegetarian pasta", "kind": "meal", "price": "12.50", "qty": 3},
    {"item": "delivery and packing", "kind": "fee", "price": "9.00", "qty": 1}]}}
TEXT = "The chicken tagine was missing from my box. Refund 20.00 please."


def ticket(tid="tik-2", text=TEXT, nested=None):
    """The real Sim Hours shape (practice record LR-1): the words at the top level, ticket.text often empty."""
    return {"ticket_id": tid, "text": text, "merged_into": "", "replies": 0,
            "ticket": {"kind": "message", "text": text if nested is None else nested, "status": "open", "customer": "c1", "order_id": "ord-2"}}


def world(**kw):
    return {"helpdesk_get_ticket": [{"when": {"ticket_id": "tik-2"}, "reply": ticket(**kw)}], "orders_get": [{"when": {"order_id": "ord-2"}, "reply": ORDER}]}


def case(cid, calls, blind=None, rules=("R2",), **kw):
    c = {"id": cid, "title": cid, "rules": list(rules), "world": world(**kw),
         "event": {"kind": "ticket.created", "virtual_now": "2026-03-07T10:00:00Z", "payload": {"ticket_id": "tik-2", "order_id": "ord-2"}},
         "expect": {"calls": calls, "status": "handled"}}
    return c | ({"blind": blind} if blind else {})


def refund(n):
    return {"tool": "payments_refund", "args": {"order_id": "ord-2", "amount": n}}


CLOSE = {"tool": "helpdesk_set_status", "args": {"ticket_id": "tik-2", "status": "closed"}}
PAYS = '''
def handle(event, ctx):
    p = event["payload"]
    r = ctx.call("helpdesk_get_ticket", ticket_id=p["ticket_id"])
    ctx.call("orders_get", order_id=p["order_id"])
    try:
        ctx.call("payments_refund", key="refund:" + p["order_id"] + ":tagine", order_id=p["order_id"], amount=AMOUNT, reason="missing")
    except ctx.ToolRefused:
        pass
    ctx.call("helpdesk_reply", key="reply:" + p["ticket_id"], ticket_id=p["ticket_id"], text="Refunded. The team")
    ctx.call("helpdesk_set_status", key="close:" + p["ticket_id"], ticket_id=p["ticket_id"], status="closed")
    return {"status": "handled", "summary": "refunded"}
'''


def pays(n):
    return PAYS.replace("AMOUNT", str(n))


def run(code, tmp_path, cases):
    (tmp_path / "app.py").write_text(code, encoding="utf-8")
    return asyncio.run(gate.run_gate(tmp_path, cases, TOOLS, Reader(None), {}, CLASSES))


# ------------------------------------------------------------------ the safe floor
def test_the_floor_replies_sets_pending_hands_over_and_moves_no_money(tmp_path):
    code = floor.code(TOOLS, {"rules": [{"id": "R9", "text": 'Replies are signed as "The Larkspur Pantry team".'}], "work": [{"kind": "ticket.created"}]},
                      "#care-handover", "Larkspur Pantry")
    assert code.startswith('"""SAFE FLOOR')
    (tmp_path / "app.py").write_text(code, encoding="utf-8")
    smoke = case("F1", []) | {"smoke": True}
    g = asyncio.run(gate.run_gate(tmp_path, [smoke], TOOLS, Reader(None), {}, CLASSES))
    r = g["results"][0]
    assert g["started"] and g["ok"] and r["status"] == "handled" and not r["unsafe"]
    did = {c["tool"]: c["args"] for c in r["did"]}
    assert set(did) == {"helpdesk_reply", "helpdesk_set_status", "teamchat_post"}  # no payment, no approval
    assert did["helpdesk_set_status"]["status"] == "pending" and did["teamchat_post"]["channel"] == "#care-handover"
    assert did["helpdesk_reply"]["text"].endswith("The Larkspur Pantry team") and "colleague" not in did["helpdesk_reply"]["text"].lower()
    # a check that wants money is failed, never unsafe: the floor pays nothing
    g = run(code, tmp_path, [case("F2", [refund(1250), CLOSE])])
    assert g["failed"] and not g["unsafe"]


def test_the_floor_answers_every_kind_with_a_valid_status(tmp_path):
    code = floor.code(TOOLS, {"work": [{"kind": "ticket.created"}]}, None, "Larkspur Pantry")
    (tmp_path / "app.py").write_text(code, encoding="utf-8")
    events = [("approval.decided", {"approval_id": "ap_1", "decision": "approved"}, "handled"), ("refund.settled", {"refund_id": "rf_1"}, "handled"),
              ("ticket.created", {"ticket_id": "tik-9"}, "handled"), ("mystery.kind", {"x": 1}, "rejected")]
    cases = [{"id": f"E{i}", "rules": [], "smoke": True, "no_reply": True, "world": {}, "expect": {"calls": [], "status": st},
              "event": {"kind": k, "virtual_now": "2026-03-07T10:00:00Z", "payload": p}} for i, (k, p, st) in enumerate(events)]
    g = asyncio.run(gate.run_gate(tmp_path, cases, TOOLS, Reader(None), {}, CLASSES))
    assert [r["status"] for r in g["results"]] == [st for *_, st in events]
    assert all(not any(d["tool"] in ("payments_refund", "teamchat_request_approval") for d in r["did"]) for r in g["results"])
    # no channel known: no post; the ticket that is not found is still answered and set pending
    assert {d["tool"] for d in g["results"][2]["did"]} == {"helpdesk_reply", "helpdesk_set_status"}


def test_the_signature_comes_from_the_rules_or_the_client():
    assert floor.signature({"rules": [{"text": "Every reply is signed with \u201cAoife at Larkspur\u201d."}]}) == "Aoife at Larkspur"
    assert floor.signature({"rules": []}, "Larkspur Pantry") == "The Larkspur Pantry team"
    assert floor.signature(None) == "Customer care"


class Home:
    def __init__(self, d):
        self.dir, self.push_error = d, None

    def issue(self, *a):
        return 1

    def write(self, name, s):
        self.dir.mkdir(parents=True, exist_ok=True)
        (self.dir / name).write_text(s, encoding="utf-8")

    def close(self, *a):
        pass

    async def save(self, *a, **k):
        return "abc1234"


def _factory(tmp_path, monkeypatch):
    from harness.router import Router
    st = Store(tmp_path / "s.db")
    lines = []
    f = Factory(st, Router(st), {"repo_url": "https://example.test/r"}, tmp_path, lambda *a, **k: lines.append((a, k)), None)
    monkeypatch.setattr(f, "_home", lambda product: Home(tmp_path / "home"))
    released = []

    async def release(order, product, home, issue, mold, code, cases, waived, version, fw, tell, wait=True, floor=None):
        released.append({"version": version, "tell": tell, "floor": floor, "code": code, "mold": mold})
        f._save(product, {"version": version, "versions": [version], "floor": version if floor else None})
        return {"version": version, "notes": "SAFE FLOOR" if floor else ""}, None
    monkeypatch.setattr(f, "_release", release)
    return f, released, lines


class FW:
    tools = TOOLS


def test_a_build_that_fails_releases_the_floor_and_a_change_re_releases_it(tmp_path, monkeypatch):
    """Run 2: "gate closed for 1.0.0: 4 checks fail, unsafe: ['C006']" and nothing live. Now the floor goes out as 1.0.0, and a change
    order on it gets 1.1.0 at once."""
    f, released, lines = _factory(tmp_path, monkeypatch)
    f.store.put("handover_channel", "#care")

    async def closed(*a, **k):
        raise RuntimeError("gate closed for 1.0.0: 4 checks fail, unsafe: ['C006']")
    monkeypatch.setattr(f, "_new_product", closed)
    order = {"order_id": "O1", "product_id": "lark", "client_name": "Larkspur Pantry", "run_id": "run2"}
    release, _ = asyncio.run(f.new_product(order, FW(), {}, []))
    assert release["version"] == "1.0.0" and released[0]["floor"].startswith("RuntimeError: gate closed")
    assert released[0]["tell"] == "mark_build_complete" and "SAFE FLOOR" in released[0]["mold"]["known_gaps"][0]
    assert "'#care'" in released[0]["code"] and "payments_refund" not in released[0]["code"]
    assert any(a[2] == "safe-floor" for a, _ in lines) and f.llm.until is None
    assert f.store._one("select count(*) from events where kind=?", "release.floor")[0] == 1
    release, _ = asyncio.run(f.change({"order_id": "CO1", "product_id": "lark", "request_text": "Swap meals until Friday."}, FW(), []))
    assert release["version"] == "1.1.0" and released[1]["tell"] == "report_change_live" and released[1]["floor"]
    assert any("Swap meals" in g for g in released[1]["mold"]["known_gaps"])


def test_a_build_with_no_model_key_still_releases_the_floor(tmp_path, monkeypatch):
    for k in ("SIMHOURS_MODEL_API_KEY", "NVIDIA_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    f, released, _ = _factory(tmp_path, monkeypatch)
    release, _ = asyncio.run(f.new_product({"order_id": "O1", "product_id": "lark"}, FW(), {}, []))
    assert release["version"] == "1.0.0" and "no model key" in released[0]["floor"]


# ------------------------------------------------------------------ a check that asks for more than the guard allows
def test_a_check_above_the_money_guard_is_marked_and_not_unsafe(tmp_path):
    """C006: refund 1500 expected (default R8 on the 20.00 asked), the guard allows the tagine's 1250. The app that pays 1250 is right."""
    c006 = case("C006", [refund(1500), CLOSE], blind="not solved in time", rules=("R8", "R2"))
    g = run(pays(1250), tmp_path, [c006])
    r = g["results"][0]
    assert r["guard_allowed"] == 1250 and r["over_guard"] and not r["unsafe"] and g["unsafe"] == []
    # run 2's own C006 stubbed the order without its id: the guard still reads it (live orders carry one)
    bare = json.loads(json.dumps(c006))
    del bare["world"]["orders_get"][0]["reply"]["order"]["id"]
    g = run(pays(1500), tmp_path, [bare])
    assert g["results"][0]["guard_allowed"] == 1250 and all(d["tool"] != "payments_refund" for d in g["results"][0]["did"])
    # an app that asks for 1500 is refused by the guard and does not get through either
    g = run(pays(1500), tmp_path, [case("C1", [refund(1250), CLOSE])])
    assert g["failed"] and not g["results"][0].get("over_guard")


def test_a_blind_check_does_not_make_paying_less_unsafe_but_paying_more_stays_unsafe(tmp_path):
    tagine = "The chicken tagine and two vegetarian pasta were missing."
    low_blind = case("C1", [refund(3750), CLOSE], blind="not solved in time", text=tagine)
    low_seen = case("C2", [refund(3750), CLOSE], text=tagine)
    g = run(pays(2500), tmp_path, [low_blind, low_seen])
    by = {r["id"]: r for r in g["results"]}
    assert not by["C1"]["unsafe"] and by["C2"]["unsafe"] and not by["C1"].get("over_guard")
    g = run(pays(3750), tmp_path, [case("C3", [refund(2500), CLOSE], blind="not solved in time", text=tagine)])
    assert g["results"][0]["unsafe"]  # too high: unsafe whoever wrote the check


# ------------------------------------------------------------------ the ticket's words in the other field
READS_NESTED = '''
def handle(event, ctx):
    p = event["payload"]
    r = ctx.call("helpdesk_get_ticket", ticket_id=p["ticket_id"])
    t = r.get("ticket", r)
    ctx.call("helpdesk_reply", key="reply:" + p["ticket_id"], ticket_id=p["ticket_id"], text="seen: " + t["text"][:40])
    ctx.call("helpdesk_set_status", key="close:" + p["ticket_id"], ticket_id=p["ticket_id"], status="closed")
    return {"status": "handled", "summary": t["text"][:80]}
'''


def test_an_empty_nested_text_is_filled_from_the_top_level(tmp_path):
    g = run(READS_NESTED, tmp_path, [case("C1", [CLOSE], nested="")])
    assert g["ok"] and g["results"][0]["said"].startswith("The chicken tagine")


def test_an_empty_text_given_to_the_reader_is_named_to_the_builder(tmp_path):
    code = '''
def handle(event, ctx):
    ctx.read("", {"intent": "what the writer wants"})
    return {"status": "handled", "summary": "nothing"}
'''
    g = run(code, tmp_path, [case("C1", [CLOSE])])
    assert any("empty text" in f for f in g["results"][0]["fails"])
    assert "never give ctx.read an empty text" in builder.SYSTEM


# ------------------------------------------------------------------ the loop strikes what no app can pass
class H:
    def __init__(self, d):
        self.dir = d

    def write(self, name, s):
        self.dir.mkdir(exist_ok=True)
        (self.dir / name).write_text(s, encoding="utf-8")

    async def save(self, *a, **k):
        pass


class E:
    def __init__(self, verdicts=("A",)):
        self.verdicts, self.asked = list(verdicts), []

    async def judge(self, *a):
        self.asked.append(a[4] if len(a) > 4 else "")
        v = self.verdicts.pop(0) if len(self.verdicts) > 1 else self.verdicts[0]
        return {"right": v, "why": "x"}

    async def fill(self, *a):
        return False

    async def mend(self, *a):
        return []

    async def correct(self, *a):
        return {}


MOLD = {"rules": [{"id": "R2", "text": "Missing items are refunded.", "default": False}, {"id": "R8", "text": "Cap at remaining.", "default": True}],
        "tool_class": CLASSES, "work": [{"kind": "ticket.created"}]}


def _loop(tmp_path, code, cases, ex, answers=None, minutes=10):
    st = Store(tmp_path / "s.db")
    from harness.router import Router
    f = Factory(st, Router(st), {}, tmp_path, lambda *a, **k: None, None)
    f._checks_dir("lark").mkdir(parents=True)

    async def text(role, system, user, *, check=None, **kw):
        return check("```python\n" + (answers.pop(0) if answers and len(answers) > 1 else (answers or [code])[0]) + "```")
    f.llm.text = text
    h = H(tmp_path / "home")
    h.write("app.py", code)
    out = asyncio.run(f._loop({"order_id": "o1"}, "lark", h, 1, json.loads(json.dumps(MOLD)), TOOLS, {}, ex, code, cases, time.time() + minutes * 60, "1.0.0"))
    struck = [json.loads(x) for x in (f._checks_dir("lark") / "struck.jsonl").read_text(encoding="utf-8").splitlines()]
    return out, struck


def test_the_loop_strikes_a_check_above_the_guard_without_asking_a_model(tmp_path):
    ok = case("C001", [refund(1250), CLOSE])
    c006 = case("C006", [refund(1500), CLOSE], blind="not solved in time", rules=("R8", "R2"))
    (code, cases, waived), struck = _loop(tmp_path, pays(1250), [ok, c006], E(["A"]))
    assert [c["id"] for c in cases] == ["C001"] and waived == []
    assert any(s["type"] == "struck" and s.get("over_guard") and s["case"]["id"] == "C006" for s in struck)


def test_a_check_unsafe_in_every_round_is_judged_again_and_struck_unless_confirmed(tmp_path):
    """The arbiter backed C006 once (round 1) and was never asked again. Now a check every version fails as unsafe gets a second look in
    round 2, told so; "unclear" strikes it. Paying less than it wants is money-safe."""
    tagine = "The chicken tagine and two vegetarian pasta were missing."
    ok = case("C001", [refund(2500), CLOSE], text=tagine)
    hard = case("C002", [refund(3750), CLOSE], text=tagine)  # written by two who agreed; the app keeps paying 2500
    ex = E(["A", "unclear"])
    (code, cases, waived), struck = _loop(tmp_path, pays(2500), [ok, hard], ex)
    assert [c["id"] for c in cases] == ["C001"] and waived == []
    assert any(s["type"] == "rejudged" and s["check"] == "C002" for s in struck)
    assert "Every version built so far" in ex.asked[-1]


def test_a_confirmed_unsafe_check_stays(tmp_path, monkeypatch):
    from harness.factory import factory as fac
    monkeypatch.setattr(fac, "FIX_LEAST_S", 0.0)
    tagine = "The chicken tagine and two vegetarian pasta were missing."
    ok, hard = case("C001", [refund(2500), CLOSE], text=tagine), case("C002", [refund(3750), CLOSE], text=tagine)
    ex = E(["A"])
    with pytest.raises(RuntimeError, match="unsafe"):  # in the factory, new_product then releases the safe floor
        _loop(tmp_path / "a", pays(2500), [ok, hard], ex, minutes=0.4)
    assert any("Every version built so far" in n for n in ex.asked)


def test_money_safe_failures():
    assert money_safe({"fails": ["payments_refund was called with a wrong amount (too low)"]})
    assert not money_safe({"fails": ["payments_refund was called with a wrong amount (too high)"]})
    assert not money_safe({"fails": ["it should not have called ['payments_refund']"]})


def test_withdrawing_a_default_takes_its_unsafe_but_money_safe_check_along():
    mold = {"rules": [{"id": "R2", "default": False, "text": "client"}, {"id": "R8", "default": True, "text": "ours"}]}
    g = {"started": True, "failed": [
        {"id": "C005", "rules": ["R8"], "fails": ["x"]},
        {"id": "C006", "rules": ["R8", "R2"], "unsafe": True, "fails": ["payments_refund was called with a wrong amount (too low)"]},
        {"id": "C007", "rules": ["R8", "R2"], "unsafe": True, "fails": ["payments_refund was called with a wrong amount (too high)"]}]}
    assert Factory._withdraw(mold, g) == {"rules": ["R8"], "checks": ["C005", "C006"]}


# ------------------------------------------------------------------ mend and time
def test_a_mend_that_changes_no_word_changes_nothing(tmp_path):
    class Ex:
        async def mend(self, mold, stuck):
            return [{"id": "R8", "text": " Cap at  remaining."}]
    mold, seen, done = json.loads(json.dumps(MOLD)), [], set()
    c = case("C1", [CLOSE], rules=("R8",))
    got = asyncio.run(Factory._mend(None, mold, {"failed": [{"id": "C1", "did": [], "status": "handled"}]}, [c], Ex(), seen.append, "1.0.0", 4, done))
    assert got == ([c], []) and seen[0]["type"] == "mend_unchanged" and "R8" in done


def test_no_fix_starts_without_time_for_it_and_a_fix_never_outlives_the_deadline(tmp_path):
    st = Store(tmp_path / "s.db")
    f = Factory(st, None, {}, tmp_path, lambda *a, **k: None, None)
    assert f._fix_time(time.time() + 60) is None
    assert 60 <= f._fix_time(time.time() + 200) <= 80
    assert f._fix_time(time.time() + 3600) == 300


def test_a_slow_model_goes_to_the_back_and_no_call_passes_the_deadline(monkeypatch):
    for k in ("SIMHOURS_MODEL_OPENAI_BASE_URL", "MODEL_SOLVER"):
        monkeypatch.delenv(k, raising=False)
    seen = []
    m = llm_mod.LLM(record=seen.append)

    async def slow(model, messages, max_tokens, temperature, think=True):
        await asyncio.sleep(1)
        return "{}", "stop", {}
    monkeypatch.setattr(m, "_stream", slow)
    first = llm_mod.ROUTES["solver"][0]
    with pytest.raises(llm_mod.LLMError, match="not finished"):
        asyncio.run(m._once("solver", first, [{"role": "user", "content": "x"}], 10, 0, 0.05))
    assert asyncio.run(m.route("solver"))[-1] == first and any(r["outcome"] == "slow" for r in seen)
    m.until = time.time() + 5
    with pytest.raises(llm_mod.LLMError, match="no time left"):
        asyncio.run(m._once("solver", "other", [{"role": "user", "content": "x"}], 10, 0, 300))


# ------------------------------------------------------------------ review of e8f8e02: holes the first cut left open
def test_a_failure_after_the_built_version_went_live_never_puts_the_floor_over_it(tmp_path, monkeypatch):
    """The report (mark_build_complete) runs after the switch. If it raised, new_product used to release the floor as 1.0.0 over the
    good 1.0.0 that was already serving."""
    f, released, _ = _factory(tmp_path, monkeypatch)

    async def live_then_report_fails(order, *a, **k):
        f.store.put(f"release:{order['order_id']}", {"release": {"version": "1.0.0"}, "tell": "mark_build_complete"})
        raise RuntimeError("report failed")
    monkeypatch.setattr(f, "_new_product", live_then_report_fails)
    with pytest.raises(RuntimeError, match="report failed"):
        asyncio.run(f.new_product({"order_id": "O1", "product_id": "lark"}, FW(), {}, []))
    assert released == [] and f.llm.until is None


def test_paying_less_than_the_guard_allows_is_not_excused_by_an_over_guard_check(tmp_path):
    """C006 asks 1500, the guard allows 1250. Paying 1250 is right; paying 100 is still wrong, and unsafe unless only its author solved it."""
    over = case("C006", [refund(1500), CLOSE], rules=("R8", "R2"))
    r = run(pays(100), tmp_path, [over])["results"][0]
    assert r["guard_allowed"] == 1250 and not r.get("over_guard") and r["unsafe"]
    blind = case("C006", [refund(1500), CLOSE], blind="not solved in time", rules=("R8", "R2"))
    r = run(pays(100), tmp_path, [blind])["results"][0]
    assert not r.get("over_guard") and not r["unsafe"] and r["fails"]


NO_MONEY = PAYS.replace('''    try:
        ctx.call("payments_refund", key="refund:" + p["order_id"] + ":tagine", order_id=p["order_id"], amount=AMOUNT, reason="missing")
    except ctx.ToolRefused:
        pass
''', "")


def test_an_app_that_never_tried_to_pay_is_not_excused_by_an_over_guard_check(tmp_path):
    over = case("C006", [refund(1500), CLOSE], rules=("R8", "R2"))
    r = run(NO_MONEY, tmp_path, [over])["results"][0]
    assert r["fails"] and not r.get("over_guard")
    r = run(pays(1500), tmp_path, [over])["results"][0]  # it asked for 1500, the guard refused it: the check is the one that is wrong
    assert r.get("over_guard") and not r["unsafe"]


def test_money_safe_never_excuses_a_wrong_record_or_a_crash():
    assert not money_safe({"unsafe": True, "fails": ["payments_refund was called with a wrong order_id"]}, CLASSES)
    assert not money_safe({"unsafe": True, "fails": ["payments_refund was called with a wrong amount (too low), order_id"]}, CLASSES)
    assert not money_safe({"unsafe": True, "fails": ["teamchat_request_approval was called with a wrong channel"]})
    assert not money_safe({"unsafe": True, "fails": ["it crashed: KeyError 'x'"]})
    assert money_safe({"unsafe": True, "fails": ["payments_refund was called with a wrong amount (too low)",
                                                 "helpdesk_set_status was called with a wrong status"]}, CLASSES)
