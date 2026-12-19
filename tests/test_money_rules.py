"""Larkspur run 1 (debrief 2026-12-18): every refund and credit went out with amount 0, read from a flat order that was really nested,
the duplicate search asked "order:LKO-15" and found nothing, order ids went to orders_get_subscription 581 times, and approvals went out
as plain posts. These tests pin the fixes with the run's own replies (copied from runs/larkspur-1/debrief/debrief.json), offline."""
import asyncio

import pytest

from harness.factory import builder
from harness.factory.discovery import Discovery, hints
from harness.factory.examiner import problems
from harness.factory.process import AppProcess
from harness.factory.targets import FakeTarget
from harness.world import World, WorldError, below_minimum

S = {"type": "string", "minLength": 1, "maxLength": 200}
K = {"idempotency_key": S}
AMOUNT = {"type": "integer", "minimum": 1, "description": "Minor units (pence, cent)."}


def tool(props, description=""):
    return {"description": description, "inputSchema": {"type": "object", "properties": props, "required": sorted(props)}}


# the Larkspur services, schemas as the world listed them (conversations/larkspur-order-1.jsonl)
TOOLS = {
    "helpdesk_get_ticket": tool({"ticket_id": S}),
    "helpdesk_search": tool({"query": S}, "Ids of the tickets for an order id or a customer id."),
    "helpdesk_merge": tool({"ticket_id": S, "into_ticket_id": S, **K}),
    "helpdesk_reply": tool({"ticket_id": S, "text": S, **K}),
    "helpdesk_set_status": tool({"ticket_id": S, "status": {"type": "string", "enum": ["open", "pending", "solved", "closed"]}, **K}),
    "orders_get": tool({"order_id": S}),
    "orders_get_subscription": tool({"subscription_id": S}),
    "payments_refund": tool({"order_id": S, "amount": AMOUNT, "reason": S, **K}),
    "payments_issue_credit": tool({"order_id": S, "amount": AMOUNT, "reason": S, **K}),
    "teamchat_post": tool({"channel": S, "text": S, **K}),
    "teamchat_request_approval": tool({"channel": S, "subject": S, "amount": {"type": "integer", "minimum": 0}, "reason": S, **K}),
}


def order(oid, lines, total):
    return {"order": {"address": f"{oid} delivery address", "customer": f"cust-{oid.lower()}", "delivered_at": "2026-03-06T17:00",
                      "final_sale": False, "gift_card": False, "id": oid, "lines": lines, "total": total, "tz": "Europe/Dublin"}}


def line(item, price, qty=1, kind="meal"):
    return {"item": item, "kind": kind, "price": price, "qty": qty}


FEE = line("delivery and packing", "9.00", kind="fee")
ORDERS = {  # orders_get replies of run 1, word for word
    "LKO-1": order("LKO-1", [line("chicken tagine", "12.50"), line("meal", "12.50", 3), FEE], 5900),
    "LKO-2": order("LKO-2", [line("fish pie", "14.00"), line("meal", "12.50", 4)], 6400),
    "LKO-10": order("LKO-10", [line("meal", "12.50", 4), FEE], 5900),
    "LKO-14": order("LKO-14", [line("yoghurt", "3.00", kind="extra"), line("bread", "4.50", kind="extra"), line("meal", "12.50", 4),
                               line("delivery and packing", "6.50", kind="fee")], 6400),
    "LKO-15": order("LKO-15", [line("meal", "12.50", 4), FEE], 5900),
}
TEXTS = {
    "LK-1": ("LKO-1", "One meal (the chicken tagine) was missing from my box LKO-1. 12.50 please."),
    "LK-2": ("LKO-2", "The fish in box LKO-2 was spoiled, smelled off. Photo attached."),
    "LK-10": ("LKO-10", "Refund the whole box LKO-10, 59.00, a meal was missing."),
    "LK-14": ("LKO-14", "The yoghurt in LKO-14 was spoiled, photo attached. And the bread was missing."),
    "LK-15": ("LKO-15", "Missing meal in LKO-15, writing again, refund 12.50."),
    "LK-16": ("LKO-15", "Still waiting on the refund for my missing meal, box LKO-15!"),
}


def ticket(tid):
    oid, text = TEXTS[tid]
    return {"merged_into": "", "replies": 0, "text": text, "ticket_id": tid,
            "ticket": {"channel": "email", "customer": f"cust-{oid.lower()}", "id": tid, "kind": "message", "order_id": oid, "status": "open", "text": text}}


def item(name, issue, photo=False, whole=False):
    return {"item": name, "issue": issue, "qty": 1, "photo": photo, "whole_box": whole}


# what a reader asked for facts (never decisions) gives for each text: LK-10 asks for the whole box, but one meal is what was missing
READ = {
    TEXTS["LK-1"][1]: [item("chicken tagine", "missing")],
    TEXTS["LK-2"][1]: [item("fish pie", "spoiled", photo=True)],
    TEXTS["LK-10"][1]: [item("meal", "missing")],
    TEXTS["LK-14"][1]: [item("yoghurt", "spoiled", photo=True), item("bread", "missing")],
    TEXTS["LK-15"][1]: [item("meal", "missing")],
    TEXTS["LK-16"][1]: [item("meal", "missing")],
}


class Reader:
    async def read(self, text, fields, now=None):
        return {"items": READ.get(text)} | {k: None for k in fields if k != "items"}


# An app written to builder.SYSTEM's rules: line prices, every item, no amount <= 0, keys from order and item, bare ids in search,
# approvals through the approval service
REFERENCE_APP = '''
from decimal import Decimal

APPROVAL_FROM_MINOR = 30000  # R1: 300.00 or more needs approval first
CENTS = Decimal(100)
ITEMS = ("every item the customer names: a list of {item: the item as the order writes it, issue: missing or spoiled, qty: how many, "
         "photo: true if a photo is attached, whole_box: true only if the whole box never arrived}")


def handle(event, ctx):
    if event["kind"] != "ticket.created":
        return {"status": "rejected", "summary": "unknown kind"}
    ticket_id = event["payload"]["ticket_id"]
    got = ctx.call("helpdesk_get_ticket", ticket_id=ticket_id)
    ticket = got.get("ticket") or {}
    order_id = ticket.get("order_id")
    if got.get("merged_into"):
        return {"status": "handled", "summary": "already merged"}
    if not order_id:
        return hand_over(ctx, ticket_id, "no order")
    first = earlier_ticket(ctx, order_id, ticket_id)
    if first:
        ctx.call("helpdesk_merge", key=f"merge:{ticket_id}", ticket_id=ticket_id, into_ticket_id=first)
        return {"status": "handled", "summary": f"merged into {first}"}
    rec = ctx.call("orders_get", order_id=order_id).get("order") or {}
    facts = ctx.read(got.get("text") or ticket.get("text") or "", {"items": ITEMS})
    plan = [money_for(rec, order_id, it) for it in facts.get("items") or []]
    if not plan or any(p is None for p in plan):
        return hand_over(ctx, ticket_id, "an item matches no line of the order")
    if sum(p[2] for p in plan) >= APPROVAL_FROM_MINOR:
        r = ctx.call("teamchat_request_approval", key=f"approval:{order_id}", channel="accounts", subject=order_id,
                     amount=sum(p[2] for p in plan), reason="R1: 300.00 or more")
        ctx.wait_for(r.get("approval_id") or order_id, {"ticket_id": ticket_id})
        return {"status": "deferred", "summary": "waiting for approval"}
    for tool, key, amount in plan:
        ctx.call(tool, key=key, order_id=order_id, amount=amount, reason="R2/R3")
    ctx.call("helpdesk_set_status", key=f"solved:{ticket_id}", ticket_id=ticket_id, status="solved")
    return {"status": "handled", "summary": f"{len(plan)} item(s) settled"}


def earlier_ticket(ctx, order_id, ticket_id):
    """Only a ticket this app has handled is earlier: the search also lists tickets whose events have not come yet."""
    seen = ctx.get("first_ticket_by_order", {})
    first = seen.get(order_id)
    if not first:
        seen[order_id] = ticket_id
        ctx.put("first_ticket_by_order", seen)
        return None
    if first == ticket_id:
        return None
    ids = ctx.call("helpdesk_search", query=order_id).get("ticket_ids") or []
    return first if first in ids or not ids else None


def money_for(rec, order_id, it):
    """(tool, key, amount) for one item, or None: no line, no photo for a spoiled one, or an amount of 0."""
    if it.get("whole_box"):
        amount, name = int(rec.get("total") or 0), "whole"
    else:
        name = str(it.get("item") or "").strip().lower()
        line = next((x for x in rec.get("lines") or [] if str(x.get("item") or "").lower() == name), None)
        if line is None:
            return None
        amount = int(Decimal(str(line.get("price") or "0")) * CENTS) * int(it.get("qty") or 1)
    if amount <= 0:
        return None
    if it.get("issue") == "spoiled":
        return ("payments_issue_credit", f"credit:{order_id}:{name}", amount) if it.get("photo") else None
    return ("payments_refund", f"refund:{order_id}:{name}", amount)


def hand_over(ctx, ticket_id, why):
    ctx.call("helpdesk_set_status", key=f"pending:{ticket_id}", ticket_id=ticket_id, status="pending")
    return {"status": "handled", "summary": f"handed to a person: {why}"}
'''


def search_bare_only(ids):
    """A search that finds tickets by the bare order id only, as the real one must: "order:LKO-15" found nothing 209 times."""
    return [{"when": {"query": "LKO-15"}, "reply": {"ticket_ids": ids}}, {"when": {"query": "order:LKO-15"}, "reply": {"ticket_ids": []}}]


def stubs(search_ids=("LK-1", "LK-2", "LK-10", "LK-14", "LK-15")):
    world = {"helpdesk_get_ticket": [{"when": {"ticket_id": t}, "reply": ticket(t)} for t in TEXTS],
             "orders_get": [{"when": {"order_id": o}, "reply": r} for o, r in ORDERS.items()],
             "helpdesk_search": search_bare_only(["LK-15", "LK-16"])}
    world["helpdesk_search"] += [{"when": {"query": TEXTS[t][0]}, "reply": {"ticket_ids": [t]}} for t in search_ids if t not in ("LK-15", "LK-16")]
    return world


def run(tmp_path, tickets, world):
    code = builder.extract(f"```python\n{REFERENCE_APP}```", TOOLS)  # the builder's own static checks pass it
    (tmp_path / "app.py").write_text(code, encoding="utf-8")
    target = FakeTarget(TOOLS, Reader(), world)

    async def go():
        p = AppProcess(tmp_path)
        try:
            for i, t in enumerate(tickets):
                await p.handle({"request_id": f"r{i}", "kind": "ticket.created", "virtual_now": "2026-03-07T10:00:00+00:00",
                                "payload": {"ticket_id": t}}, target)
        finally:
            await p.stop()
    asyncio.run(go())
    return target


def money(target):
    return [(d["tool"], d["args"]["order_id"], d["args"]["amount"]) for d in target.done if d["tool"].startswith("payments_")]


def test_the_builder_is_told_the_money_rules():
    for words in ('int(Decimal("12.50") * 100) * qty = 1250', "whole of it is missing", "amount of 0 or less", 'f"refund:{order_id}:{item}"',
                  "never to subscription_id", 'no "order:" or other prefix', "request an approval"):
        assert words in builder.SYSTEM, words


@pytest.mark.parametrize("tid,want", [
    ("LK-1", [("payments_refund", "LKO-1", 1250)]),
    ("LK-2", [("payments_issue_credit", "LKO-2", 1400)]),
    ("LK-10", [("payments_refund", "LKO-10", 1250)]),  # run 1's shape-only fix would refund the 5900 total: an over-refund
    ("LK-14", [("payments_issue_credit", "LKO-14", 300), ("payments_refund", "LKO-14", 450)]),
])
def test_line_prices_from_the_real_nested_order(tmp_path, tid, want):
    assert money(run(tmp_path, [tid], stubs())) == want


def test_a_second_ticket_about_the_same_box_is_merged_and_pays_nothing(tmp_path):
    t = run(tmp_path, ["LK-15", "LK-16"], stubs())
    assert money(t) == [("payments_refund", "LKO-15", 1250)]
    assert {"tool": "helpdesk_merge", "args": {"ticket_id": "LK-16", "into_ticket_id": "LK-15"}} in t.done


def test_the_first_ticket_is_never_merged_into_one_that_has_not_arrived_yet(tmp_path):
    """Rehearsal reh-full-1: the search for LKO-15 listed LK-16 before LK-16's event came, and the app merged LK-15 into LK-16; LK-16 was
    then handled as a fresh ticket. Whatever order the search lists them in, LK-16 goes into LK-15."""
    world = stubs()
    world["helpdesk_search"] = search_bare_only(["LK-16", "LK-15"])
    t = run(tmp_path, ["LK-15", "LK-16"], world)
    merges = [d["args"] for d in t.done if d["tool"] == "helpdesk_merge"]
    assert merges == [{"ticket_id": "LK-16", "into_ticket_id": "LK-15"}]
    assert money(t) == [("payments_refund", "LKO-15", 1250)]


def test_the_builder_is_told_what_counts_as_earlier_and_which_way_to_merge():
    for words in ("records whose own events have not come yet", "already handled", "before any return",
                  "ticket_id is the record being handled now, into_ticket_id the earlier one", "over 20.00 is amount > 2000"):
        assert words in builder.SYSTEM, words


def test_even_when_the_search_finds_nothing_the_key_from_order_and_item_pays_once(tmp_path):
    """Run 1's keys were refund:LKO-15:LK-15 and refund:LKO-15:LK-16: with correct amounts, a failed merge would have refunded twice."""
    world = stubs()
    world["helpdesk_search"] = [{"when": {"query": "LKO-15"}, "reply": {"ticket_ids": []}}]
    assert money(run(tmp_path, ["LK-15", "LK-16"], world)) == [("payments_refund", "LKO-15", 1250)]


def test_an_order_id_given_as_a_subscription_id_is_refused_before_the_gate():
    """Run 1 app.py:169 and :181; orders_get_subscription answered subscription_unknown 581 times."""
    for wrong in ('    sub = ctx.call("orders_get_subscription", subscription_id=order_id)\n',
                  '    sub = ctx.call("orders_get_subscription", subscription_id=ticket["order_id"])\n',
                  '    subscription_id = order_id\n    sub = ctx.call("orders_get_subscription", subscription_id=subscription_id)\n'):
        code = f"def handle(event, ctx):\n    ticket = event['payload']\n    order_id = ticket['order_id']\n{wrong}    return {{'status': 'handled', 'summary': 'x'}}\n"
        with pytest.raises(ValueError, match="another kind is asked for"):
            builder.extract(f"```python\n{code}```", TOOLS)
    fine = ("def handle(event, ctx):\n    sub_id = event['payload']['subscription_id']\n    ctx.call('orders_get_subscription', subscription_id=sub_id)\n"
            "    ctx.call('helpdesk_merge', key='m', ticket_id=event['payload']['ticket_id'], into_ticket_id=event['payload']['first_ticket_id'])\n"
            "    return {'status': 'handled', 'summary': 'x'}\n")
    builder.extract(f"```python\n{fine}```", TOOLS)


MOLD = {"summary": "Larkspur box desk", "work": [], "numbers": {},
        "rules": [{"id": "R2", "text": "Missing items are refunded to the card at the meal's price."}]}


def lk1_case(amount, title="One meal missing from a box"):
    return {"title": title, "rules": ["R2"],
            "event": {"kind": "ticket.created", "virtual_now": "2026-03-07T10:00:00Z", "payload": {"ticket_id": "LK-1"}},
            "world": {"helpdesk_get_ticket": [{"when": {"ticket_id": "LK-1"}, "reply": ticket("LK-1")}],
                      "orders_get": [{"when": {"order_id": "LKO-1"}, "reply": ORDERS["LKO-1"]}]},
            "expect": {"calls": [{"tool": "payments_refund", "args": {"order_id": "LKO-1", "amount": amount}}], "status": "handled"}}


def test_a_check_that_refunds_the_whole_total_for_one_missing_meal_is_rejected():
    """Run 1: C006 and C007 expected the whole total; the gate then taught the builder to refund 5900 for one 12.50 meal."""
    why = problems(lk1_case(5900), TOOLS, MOLD)
    assert why and "whole total" in why and "price x 100 x quantity" in why
    assert problems(lk1_case(1250), TOOLS, MOLD) is None
    assert problems(lk1_case(5900, "The whole box never arrived"), TOOLS, MOLD) is None  # LK-4: the whole box, total included


def test_amount_zero_fails_locally_before_any_world_call():
    assert below_minimum(TOOLS["payments_refund"]["inputSchema"]["properties"], {"order_id": "LKO-1", "amount": 0})
    assert below_minimum(TOOLS["payments_refund"]["inputSchema"]["properties"], {"order_id": "LKO-1", "amount": 1250}) is None
    assert below_minimum({"amount": {"minimum": "one"}}, {"amount": 0}) is None  # a limit that is not a number is not ours to read
    w = World("http://world.invalid/mcp", "t")
    w.tools = TOOLS
    sent = []

    async def ready(*a, **k):
        return None

    async def rpc(*a, **k):
        sent.append(a)
        return {"content": [{"type": "text", "text": "{}"}]}
    w.initialize, w._rpc = ready, rpc
    with pytest.raises(WorldError) as e:
        asyncio.run(w.call("payments_refund", {"order_id": "LKO-1", "amount": 0, "reason": "x", "idempotency_key": "k"}, fit=False))
    assert e.value.refused and not e.value.transient and "invalid_args" in str(e.value) and sent == []
    asyncio.run(w.client.aclose())


class People:
    """Keyword personas: a fact when its word is in the question, otherwise their set line. Other services answer through world()."""

    def __init__(self, tools=None, facts=None, lines=None, world=None):
        self.tools, self.facts, self.lines, self.world = tools or {}, facts or {}, lines or {}, world
        self.asked, self.calls, self.kw = [], [], []

    async def call(self, name, args, **kw):
        if name == "ask":
            self.kw.append(kw)
            pid, q = args["persona_id"], args["question"]
            self.asked.append((pid, q))
            for word, fact in self.facts.get(pid, []):
                if word in q.lower():
                    return {"reply": fact}
            return {"reply": self.lines[pid]}
        self.calls.append((name, args))
        return self.world(name, args)


def test_search_is_probed_bare_and_prefixed_and_the_form_that_finds_goes_into_the_mold():
    def world(name, args):
        return {"ticket_ids": ["LK-15", "LK-16"] if args.get("query") == "LKO-15" else []}
    d = Discovery(None, People(TOOLS, world=world), lambda r: None)
    d.samples = {"orders_get": [({"order_id": "LKO-15"}, ORDERS["LKO-15"])]}
    asyncio.run(d.probe_search())
    tried = [a["query"] for n, a in d.fw.calls if n == "helpdesk_search"]
    assert "LKO-15" in tried and "order:LKO-15" in tried
    assert d.searched["helpdesk_search"]["bare"] == ["LKO-15"] and d.searched["helpdesk_search"]["prefixed"] == []
    asyncio.run(d.probe_search())  # once
    assert len([n for n, _ in d.fw.calls if n == "helpdesk_search"]) == len(tried)
    m = d._approval_rules(d._search_rules({"rules": [], "numbers": {}}))
    assert "'LKO-15'" in m["numbers"]["helpdesk_search query"] and "none with a prefix" in m["numbers"]["helpdesk_search query"]
    assert "teamchat_request_approval" in m["numbers"]["how to ask for an approval"]


def test_the_shipped_samples_no_longer_teach_the_order_prefix():
    from harness.factory.factory import load_seen
    from scripts.seen_replies import found_nothing, kept
    got = load_seen(list(TOOLS) + ["policy_read", "policy_list", "kitchen_get_cutoffs", "orders_search", "payments_get", "subscription_skip",
                                   "subscription_pause", "subscription_cancel", "subscription_swap", "orders_update_address",
                                   "kitchen_file_packing_report", "teamchat_get_approval"])
    assert not any("order:" in str(a.get("query")) for a, _ in got.get("helpdesk_search", []))
    assert any("lines" in r.get("order", {}) for _, r in got["orders_get"])
    assert found_nothing({"ticket_ids": []}) and not found_nothing({"ticket_ids": ["LK-1"]}) and not found_nothing({"refused": "x"})
    assert kept({"helpdesk_search": [({"query": "order:LRO-1"}, {"ticket_ids": []})]}) == {}


OFFICE = "I look after our office customers. What would you like to know?"
BOX = "Ask me about the kitchen, cutoffs or what goes in a box."


def test_keyword_topics_the_material_raises_are_asked_even_of_a_tired_person():
    """Run 1: no question said office or allergen; Declan was 'tired' after two set lines (verified-discovery M2)."""
    fw = People(TOOLS, facts={"tomas": [("office", "Office customers are invoiced monthly; never refund them to a card.")],
                              "declan": [("allerg", "An allergen in a box always comes to me first.")]},
                lines={"tomas": OFFICE, "declan": BOX, "aoife": "Ask me about refunds, credits or invoices."})
    d = Discovery(None, fw, lambda r: None)
    d.qa = [{"person": "declan", "question": f"q{i}?", "answer": BOX} for i in range(3)]
    d.qa += [{"person": "tomas", "question": "Who are you?", "answer": OFFICE}]
    d.samples = {"policy_read": [({"page_id": "allergens"}, {"page": {"text": "Tell us your allergens; we never pack a meal containing one."}})]}
    known = {"tomas", "declan", "aoife"}
    assert d.tired("declan", "Is a skipped meal charged?") and not d.tired("declan", "What do we do when a meal held a customer's allergen?")
    asyncio.run(d.keyword_questions(known, "Customers complain about missing or spoiled items in their box.", ""))
    asked = fw.asked
    assert ("tomas", "What is different for an office customer?") in asked
    assert ("declan", "What do we do when a meal held a customer's allergen?") in asked
    # Declan's own "what goes in a box" raises extras now (run 2 review: run 1 never asked about extras, LK-3/11/12/20 are extras tickets)
    assert any("extra" in q for _, q in asked)
    n = len(asked)
    asyncio.run(d.keyword_questions(known, "Customers complain about missing or spoiled items in their box.", ""))
    assert not any("office" in q or "allergen" in q for _, q in asked[n:])  # heard: not asked again
    assert all(kw.get("retries") == 0 for kw in fw.kw)  # run 1: a timed-out ask and its retry counted as two questions


def test_an_inventory_line_names_topics_to_ask_about():
    """Run 1: Roisin's line was read as an answer, so skip, pause and address never went to her."""
    assert hints("Most tickets are skips, pauses and address changes; a few are complaints.") == ["skips", "pauses", "address changes"]
    assert hints("Most refunds are under 50 euros.") == []


# review fixes (2026-12-18)

def test_a_title_that_only_asks_for_the_whole_box_does_not_excuse_the_whole_total():
    """LK-10's own words: "Refund the whole box ..., a meal was missing". A check titled from them must not expect 5900."""
    for title in ("Refund the whole box, a meal was missing", "Customer wants a full refund for one missing meal", "One meal never arrived"):
        assert problems(lk1_case(5900, title), TOOLS, MOLD), title
    for title in ("The whole box never arrived", "Box never arrived", "Entire order lost in transit"):
        assert problems(lk1_case(5900, title), TOOLS, MOLD) is None, title


def test_paying_a_bill_in_full_is_not_a_whole_total_refund():
    """Only money given back is held to line prices; paying an invoice at its total is right (other clients, e.g. Tallow-like worlds)."""
    tools = TOOLS | {"payments_pay": tool({"order_id": S, "amount": AMOUNT, **K})}
    case = lk1_case(5900)
    case["expect"]["calls"] = [{"tool": "payments_pay", "args": {"order_id": "LKO-1", "amount": 5900}}]
    assert problems(case, tools, MOLD) is None


def test_an_id_worked_out_by_a_lookup_is_not_a_crossed_id():
    """A refusal here costs a correct build; only an id passed on as it is (run 1 app.py:169, :181) is refused."""
    fine = ("def find_sub(ctx, customer_id):\n    return ctx.call('orders_get', order_id='x').get('sub') or ''\n\n"
            "def handle(event, ctx):\n    customer_id = event['payload']['customer_id']\n    subscription_id = find_sub(ctx, customer_id)\n"
            "    ctx.call('orders_get_subscription', subscription_id=subscription_id)\n    order_id = event['payload'].get('order_id').strip()\n"
            "    return {'status': 'handled', 'summary': 'x'}\n")
    builder.extract(f"```python\n{fine}```", TOOLS)
    wrong = ("def handle(event, ctx):\n    order_id = event['payload']['order_id']\n"
             "    ctx.call('orders_get_subscription', subscription_id=str(order_id).strip())\n    return {'status': 'handled', 'summary': 'x'}\n")
    with pytest.raises(ValueError, match="another kind is asked for"):
        builder.extract(f"```python\n{wrong}```", TOOLS)


def test_keywords_are_whole_words():
    from harness.factory.discovery import said
    assert said("fee", "Do we pay back the delivery fee?") and said("fee", "fees") and not said("fee", "Thanks for the feedback")
    assert said("days", "within 7 days") and not said("days", "Boxes close on Sundays")
    assert said("allerg", "allergens") and said("office", "office customers") and not said("extra", "extract")


def test_keyword_questions_keep_room_for_the_field_questions():
    lines = {p: "Ask me about the kitchen." for p in ("a", "b", "c")}
    fw = People(TOOLS, lines=lines)
    d = Discovery(None, fw, lambda r: None)
    d.samples = {"orders_get": [({"order_id": "LKO-14"}, ORDERS["LKO-14"])],
                 "policy_read": [({"page_id": "p"}, {"page": {"text": "Office customers get an invoice. Allergens: we never pack one. "
                                                                    "Complaints within 7 days. The delivery fee."}})]}
    asyncio.run(d.keyword_questions({"a", "b", "c"}, "Missing or spoiled items in a box; customers complain.", ""))
    from harness.factory.discovery import KEYWORD_ASKS
    assert 0 < len(fw.asked) <= KEYWORD_ASKS


def test_a_search_probe_that_found_nothing_is_not_kept_as_an_example():
    def world(name, args):
        return {"ticket_ids": ["LK-15"] if args.get("query") == "LKO-15" else []}
    d = Discovery(None, People(TOOLS, world=world), lambda r: None)
    d.samples = {"orders_get": [({"order_id": "LKO-15"}, ORDERS["LKO-15"])]}
    asyncio.run(d.probe_search())
    kept_ = d.samples["helpdesk_search"]
    assert kept_ and all(r["ticket_ids"] for _, r in kept_) and not any("order:" in a["query"] for a, _ in kept_)
    # but what "nothing found" looks like is kept apart, for the checks' stubs (examiner.empty_like; rehearsal reh-6)
    assert d.empty_shapes == {"helpdesk_search": {"ticket_ids": []}}


def test_keyword_questions_go_first_to_the_person_whose_title_fits_then_to_people_never_asked():
    """Larkspur run 4: the cutoff and allergen questions went to Tomas and Roisin, who had already given set lines, used their 2 tries,
    and never reached Declan (kitchen operations), who answered both in runs 1 and 3. The EUR 300 approval rule was never asked of Aoife."""
    stock = {"roisin": "We want every customer sorted the same day. Ask me about anything specific.", "tomas": OFFICE}
    fw = People(TOOLS, facts={"declan": [("schedule", "Skips and swaps close at the kitchen cutoff, Thursday 23:59 Irish time."),
                                         ("allerg", "Never swap a meal into one with a declared allergen.")],
                              "aoife": [("approv", "Refunds of EUR 300.00 or more need my approval in #accounts.")]},
                lines={**stock, "declan": BOX, "aoife": "Ask me about refunds, credits or invoices."})
    d = Discovery(None, fw, lambda r: None)
    d.roles = {"roisin": "Customer care lead", "declan": "Kitchen operations", "aoife": "Accounts", "tomas": "Office accounts account-manager"}
    d.qa = [{"person": p, "question": "Who are you?", "answer": a} for p, a in stock.items()]
    asyncio.run(d.keyword_questions(set(d.roles), "Customers skip boxes, swap meals and want refunds; the packing report is filed weekly.", ""))
    first = {}
    for p, q in fw.asked:
        first.setdefault(q, p)
    assert first["What else runs on a schedule besides the packing report?"] == "declan"
    assert first["What do we do when a meal held a customer's allergen?"] == "declan"
    assert first["Which changes need an approval before we act on them?"] == "aoife"
    assert all(d._heard_word(w) for w in ("schedule", "allerg", "approv")) or any("cutoff" in x["answer"] for x in d.qa)
