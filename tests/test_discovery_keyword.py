"""Larkspur run 1 (Fri 2026-12-18): the interview met keyword personas, the practice copy was left half explored, and two policy
sentences became no rule. Each test here replays one of those moments with the run's own words, without a model or a network."""
import asyncio
import importlib
import types

import pytest

from harness.factory import discovery
from harness.factory.discovery import Discovery, describe_tools, doc_defaults, dunno, hints, unruled, work_kinds

S = {"type": "string"}
K = {"idempotency_key": S}


def tool(props, required=None):
    return {"description": "", "inputSchema": {"type": "object", "properties": props, "required": required or list(props)}}


# the Larkspur services that matter here, as the world listed them
TOOLS = {
    "policy_read": tool({"page_id": S}),
    "orders_get": tool({"order_id": S}),
    "helpdesk_search": tool({"query": S}),
    "orders_search": tool({"customer": S}),
    "orders_get_subscription": tool({"subscription_id": S}),
    "subscription_skip": tool({"subscription_id": S, "week": S, **K}),
    "subscription_pause": tool({"subscription_id": S, "until_week": S, **K}),
    "subscription_cancel": tool({"subscription_id": S, **K}),
    "subscription_swap": tool({"subscription_id": S, "meal": S, **K}),
    "orders_update_address": tool({"order_id": S, "address": S, **K}),
    "payments_refund": tool({"order_id": S, "amount": {"type": "integer", "minimum": 1}, "reason": S, **K}),
    "teamchat_post": tool({"channel": S, "text": S, **K}),
    "teamchat_request_approval": tool({"channel": S, "subject": S, "amount": {"type": "integer", "minimum": 0}, "reason": S, **K}),
}
REQUEST = ("Customers write to us to skip, pause, cancel, change addresses, swap meals and complain about missing or spoiled items. Build a box "
           "desk that handles these tickets end to end in our systems and keeps the kitchen and accounts right. Talk to the team.")
APPROVAL = "Refunds of \u20ac300.00 or more need my approval in #accounts before money moves."
REFUND = ("Missing items are refunded to the card at the meal's price. Spoiled items get store credit for the meal, and only with a photo; "
          "without a photo ask for one and move no money.")
PAGES = {"policy_read": [
    ({"page_id": "changes"}, {"page": {"title": "Changing your box", "updated": "2025-09-14", "text": "You can skip, pause or change your box up to 48 "
                                       "hours before your delivery day. Missing or damaged items are refunded to your card; contact us within 7 days."}}),
    ({"page_id": "allergens"}, {"page": {"title": "Allergens", "updated": "2026-02-01",
                                         "text": "Tell us your allergens in your account; we never pack a meal containing one of them."}})]}
# R1-R7 of run 1's mold, word for word; R7 retired the whole page although Declan retired only its 48 hours
RULES = [
    {"id": "R1", "text": "Refunds of \u20ac300.00 (30000 minor units) or more require approval from Aoife in #accounts before any money moves.", "why": "the client said so", "source": "q1"},
    {"id": "R2", "text": "Missing items are refunded to the customer's card at the meal's price (the price of that meal as recorded on the order).", "why": "the client said so", "source": "q1"},
    {"id": "R3", "text": "Spoiled items receive store credit (not a card refund) for the meal's price, and only when the customer has provided a photo.",
     "source": "q1", "why": "The 'Changing your box' policy page says damaged items are refunded to card, but that page is out of date (per R7)."},
    {"id": "R4", "text": "Packing cutoffs in Irish time: Tuesday boxes close Sunday 18:00, Thursday boxes close Tuesday 18:00, Saturday boxes close "
                         "Thursday 18:00.", "why": "the client said so", "source": "q1"},
    {"id": "R7", "text": "The 'Changing your box' policy page (48-hour rule) is out of date. Do not rely on it; use the packing cutoffs from R4 instead.",
     "source": "q1", "why": "Declan confirmed the policy page is stale."},
]


class Refusal(Exception):
    transient = False


class Timeout(Exception):
    transient = True


class People:
    """Keyword personas as Sim Hours plays them: a fact when its word is in the question, otherwise the person's set lines in turn."""

    def __init__(self, tools=None, facts=None, lines=None, world=None):
        self.tools, self.facts, self.lines, self.world = tools or {}, facts or {}, lines or {}, world
        self.asked, self.calls, self.turn = [], [], {}

    async def call(self, name, args, **kw):
        if name == "ask":
            pid, q = args["persona_id"], args["question"]
            self.asked.append((pid, q))
            for word, fact in self.facts.get(pid, []):
                if word in q.lower():
                    return {"reply": fact}
            self.turn[pid] = self.turn.get(pid, -1) + 1
            got = self.lines[pid]
            return {"reply": got[self.turn[pid] % len(got)]}
        self.calls.append((name, args))
        return self.world(name, args) if self.world else {"ok": True}


def test_set_lines_from_sim_hours_people_are_not_answers():
    for line in ("Ask me about refunds, credits or invoices.", "I look after our office customers. What would you like to know?",
                 "At 09:00: Sunday evenings bring the most tickets, mostly about Monday deliveries and subscriptions.",
                 "We want every customer sorted the same day. Ask me about anything specific.",
                 "At 09:00: 14 tickets came in overnight."):  # the clock line wins over the number test
        assert dunno(line), line
    for fact in (APPROVAL, REFUND, "Sign replies 'The Larkspur Pantry team' and keep them short and warm.",
                 "Refunds above 300 need my OK. Ask me about anything else.",  # a number beside the set phrase is still a rule
                 "At 18:00 on Sunday the Tuesday boxes close."):  # a time with no colon after it is no clock line
        assert not dunno(fact), fact
    assert hints("Ask me about the kitchen, cutoffs or what goes in a box.") == ["the kitchen", "cutoffs", "what goes in a box"]
    assert hints("I look after our office customers. What would you like to know?") == ["our office customers"]
    assert hints("We want every customer sorted the same day. Ask me about anything specific.") == []
    assert hints("Ask me about approvals, limits, fees or repeat refunds and I'll give you the exact rule.") == ["approvals", "limits", "fees", "repeat refunds"]
    assert hints("I look after refunds; Tomas has the invoices.") == ["refunds"]


def test_a_person_who_gives_the_same_line_is_not_asked_again_and_again():
    """Run 1: Tomas was asked 15 times and gave 0 facts; Declan, the one who knew, 4 times."""
    fw = People(facts={"declan": [("pause", "A pause lasts up to four weeks.")]},
                lines={"tomas": ["About twenty office customers order every week."], "declan": ["Ask me about the kitchen, cutoffs or what goes in a box."]})
    d = Discovery(None, fw, lambda r: None)
    for q in ("Can a customer pause their box?", "How long may a pause last?", "Is a pause charged?", "Who agrees to a pause?", "When does a pause end?"):
        asyncio.run(d._ask_until_heard({"people": ["tomas", "declan"], "question": q, "word": "pause"}, {"tomas", "declan"}, 50))
    assert [p for p, _ in fw.asked].count("tomas") <= 3 and d.misses("tomas") >= 2
    logged = []
    d.log = logged.append
    asyncio.run(d.ask("tomas", "How many office customers are there?"))
    assert logged[-1]["repeat"] is True and "[the same line as q" in d.talk().splitlines()[-1]


def test_a_tired_person_is_still_asked_about_what_they_said_they_know():
    fw = People(facts={"aoife": [("refund", REFUND)]}, lines={"aoife": ["Ask me about refunds, credits or invoices."]})
    d = Discovery(None, fw, lambda r: None)
    d.qa = [{"person": "aoife", "question": f"q{i}?", "answer": "Ask me about refunds, credits or invoices."} for i in range(3)]
    assert d.tired("aoife", "Is a skipped meal charged to the customer?")
    assert not d.tired("aoife", "What are the rules for invoices?") and not d.tired("aoife", "When do we refuse a refund?")
    # run 1, q18 and q30: Tomas met "customer" with the same line twice, so that word is spent; "office" is not yet.
    # "ask me about anything" makes every question theirs
    d.request = REQUEST
    twenty = "About twenty office customers order every week."
    d.qa += [{"person": "tomas", "question": f"t{i}?", "answer": "I look after our office customers. What would you like to know?"} for i in range(3)]
    d.qa += [{"person": "tomas", "question": "Is a skipped box charged to the customer?", "answer": twenty},
             {"person": "tomas", "question": "What must never go into a reply to a customer?", "answer": twenty}]
    d.qa += [{"person": "roisin", "question": f"r{i}?", "answer": "We want every customer sorted the same day. Ask me about anything specific."} for i in range(3)]
    assert d.tired("tomas", "Do we take payment for a skipped box from a customer?") and not d.tired("tomas", "What is different for an office order?")
    assert d.misses("roisin") == 3 and not d.tired("roisin", "What must never go into a reply to a customer?")
    # a word of the request is still theirs when they named it: "box" and "kitchen" are in Larkspur's request, and are Declan's
    d.qa += [{"person": "declan", "question": f"d{i}?", "answer": "Ask me about the kitchen, cutoffs or what goes in a box."} for i in range(2)]
    assert not d.tired("declan", "What are the rules when a customer asks to skip a box?") and d.tired("declan", "Is a skipped meal charged?")


def test_each_topic_a_set_line_names_is_asked_about_in_its_own_words():
    """Run 1: Declan said "Ask me about the kitchen, cutoffs or what goes in a box." to the first question and was asked 3 more times,
    never with one of those words; Aoife named invoices and no question said invoice."""
    fw = People(facts={"declan": [("cutoff", "Tuesday boxes close Sunday 18:00.")], "aoife": [("invoice", "Office invoices go out monthly, net 30.")]},
                lines={"declan": ["Ask me about the kitchen, cutoffs or what goes in a box."], "aoife": ["Ask me about refunds, credits or invoices."],
                       "tomas": ["At 09:00: Subscription numbers grew again after the spring menu went out."]})
    d = Discovery(None, fw, lambda r: None)
    for p in ("declan", "aoife", "tomas"):
        asyncio.run(d.ask(p, "Which order numbers can we use to practise with?"))
    asyncio.run(d._follow_hints({"declan", "aoife", "tomas"}))
    asked = [(p, q) for p, q in fw.asked[3:]]
    assert asked == [("declan", "What are the rules for the kitchen?"), ("declan", "What are the rules for cutoffs?"),
                     ("declan", "What are the rules for what goes in a box?"), ("aoife", "What are the rules for refunds?"),
                     ("aoife", "What are the rules for credits?"), ("aoife", "What are the rules for invoices?")]
    assert any("invoice" in q.lower() for p, q in asked if p == "aoife") and "Office invoices go out monthly, net 30." in d._heard()
    asyncio.run(d._follow_hints({"declan", "aoife", "tomas"}))  # once only
    assert len(fw.asked) == 9


def test_a_round_question_goes_to_the_next_person_when_the_first_had_it():
    """Run 1: rounds 1 and 2 each offered 10 questions and asked 2, because only the first person on each list was tried."""
    d = Discovery(None, None, lambda r: None)
    d.qa = [{"person": "aoife", "question": "Do we charge for a paused subscription?", "answer": "x"}]
    got = d._placed([{"people": ["aoife", "declan"], "question": "Do we charge for a paused subscription?", "word": "pause"},
                     {"people": ["ghost", "declan"], "question": "Who signs off a swap?", "word": "swap"}, "junk"], {"aoife", "declan"})
    assert [(q["person"], q["people"]) for q in got] == [("declan", ["declan"]), ("declan", ["declan"])]


def test_the_kinds_of_work_the_request_names_are_found():
    assert work_kinds(REQUEST, TOOLS) == ["skip", "pause", "cancel", "address", "swap", "missing", "spoiled"]
    assert work_kinds("Answer the phone.", TOOLS) == []


def test_each_kind_of_work_gets_a_question_with_its_word_before_the_generic_topics():
    """Run 1: 0 of 53 questions said address, swap or photo, and the planned cutoff questions were cut by the cap while 13 topics went first."""
    kinds = ("skip", "pause", "cancel", "address", "swap", "missing", "spoiled")
    fw = People(TOOLS, facts={"declan": [(w, f"Rule about {w}.") for w in kinds]}, lines={"roisin": ["At 09:00: busy."]})
    seen = []

    class L:
        hurry = False

        async def json(self, role, system, user, check, **kw):
            seen.append(user)
            v = {k: {"skip": "no"} for k in ["updated", *[f"topic: {t}" for t in discovery.TOPICS], *[f"work: {w}" for w in kinds]]}
            with pytest.raises(ValueError, match="may not be skipped"):
                check({"fields": v})
            for w in kinds:
                v[f"work: {w}"] = {"question": "What are the rules when a customer asks for a change?", "word": w, "people": ["declan", "roisin"]}
            with pytest.raises(ValueError, match='the word "skip"'):
                check({"fields": v})
            for w in kinds:
                v[f"work: {w}"]["question"] = f"What are the rules when a customer's box is {w}?"
            v["updated"] = {"question": "Which written page is out of date?", "word": "date", "people": ["roisin"]}
            v["topic: escalation"] = {"question": "Who takes a case the desk must hand over?", "word": "hand", "people": ["roisin"]}
            return check({"fields": v})
    d = Discovery(L(), fw, lambda r: None)
    d.request = REQUEST
    d.samples = {"policy_list": [({}, {"updated": "2025-09-14"})]}
    asyncio.run(d.field_questions("", {"declan", "roisin"}))
    qs = [q for _, q in fw.asked]
    assert [q.split()[-1] for q in qs[:7]] == ["skip?", "pause?", "cancel?", "address?", "swap?", "missing?", "spoiled?"]
    assert qs[-2:] == ["Which written page is out of date?", "Who takes a case the desk must hand over?"]  # plain field, then topic
    assert "work: skip" in seen[0] and "topic: escalation" in seen[0]


NAMES = [f"field_{chr(97 + i // 26)}{chr(97 + i % 26)}" for i in range(32)]  # no digits: a dict keyed by numbers is a table of records


def test_the_topic_cap_does_not_cut_the_clients_own_fields():
    fw = People(TOOLS, lines={"ann": [f"Line {i} of a long answer that never repeats, number {i}." for i in range(80)]})

    class L:
        hurry = False

        async def json(self, role, system, user, check, **kw):
            v = {k: {"question": f"What is the rule for {k.replace(':', '').replace('_', ' ')} {i}?", "word": "zzz", "people": ["ann"]}
                 for i, k in enumerate(NAMES + [f"topic: {t}" for t in discovery.TOPICS])}
            return check({"fields": v})
    d = Discovery(L(), fw, lambda r: None, limit=200)
    d.samples = {"x_get": [({}, {k: "some text here" for k in NAMES})]}
    asyncio.run(d.field_questions("", {"ann"}))
    qs = [q for _, q in fw.asked]
    assert sum("topic" in q for q in qs) == 0 and len(qs) == 32  # 32 fields asked, past the 30; the topics wait


def test_a_policy_sentence_nobody_retired_keeps_a_narrow_rule():
    m = {"rules": [dict(r) for r in RULES]}
    gaps = unruled(m, PAGES)
    assert len(gaps) == 2 and '"contact us within 7 days"' in gaps[0] and "no rule holds 7" in gaps[0]
    assert "Allergens" in gaps[1] and "is named by no rule" in gaps[1]
    rules = doc_defaults(m, PAGES)
    assert [(r["id"], r["source"], r["default"]) for r in rules] == [("DOC1", "doc:policy_read", True), ("DOC2", "doc:policy_read", True)]
    assert 'falls outside "contact us within 7 days"' in rules[0]["text"] and "a person takes the case" in rules[0]["text"]
    # R2 decides every missing item, so "no other rule decides it" would have lost the 7 days again; only another limit overrides it
    assert "no other rule decides it" not in rules[0]["text"] and "no other rule sets its own limit" in rules[0]["text"]
    assert "we never pack a meal containing one of them" in rules[1]["text"] and "no other rule decides it" in rules[1]["text"]
    covered = {"rules": m["rules"] + [{"id": "R13", "text": "A missing item reported more than 7 days after delivery goes to a person."},
                                      {"id": "R14", "text": "Never swap in a meal that holds one of the customer's allergens."}]}
    assert unruled(covered, PAGES) == [] and doc_defaults(covered, PAGES) == []
    # the page id as an everyday word ("Subscription changes") does not name the page
    assert len(unruled({"rules": [{"id": "R12", "text": "Subscription changes after the cutoff move a week."}]}, PAGES)) == 2


def test_a_page_title_is_named_without_its_version():
    """Halden's page is "Returns policy (version 1)": no rule says "version", and a default for the whole page would sit on all 12 rules."""
    page = {"policy_read": [({"page_id": "returns"}, {"page": {"title": "Returns policy (version 1)", "text": "R1 Return window. Unused items "
                                                               "returned within 30 days of delivery get a full refund. R8 Gifts. A gift recipient gets store credit only."}})]}
    rules = {"rules": [{"id": "R1", "text": "Unused items returned within 30 days of delivery get a full refund."},
                       {"id": "R8", "text": "A gift recipient gets store credit only."}]}
    assert unruled(rules, page) == [] and doc_defaults(rules, page) == []
    assert len(unruled({"rules": [{"id": "R8", "text": "A gift recipient gets store credit only."}]}, page)) == 1  # still a gap when none does


def test_the_fix_pass_may_decline_and_the_policy_still_gets_its_rules():
    answers = [{"rules": [dict(r) for r in RULES], "work": [{"kind": "ticket.created"}]}, {"rules": []}]
    seen = []

    class L:
        hurry = False

        async def json(self, role, system, user, check, **kw):
            seen.append((role, system, user))
            return check(answers.pop(0) if role == "analyst" else {"answers": []})
    d = Discovery(L(), types.SimpleNamespace(tools=TOOLS), lambda r: None)
    d.samples = dict(PAGES)
    d.qa = [{"person": "declan", "question": "q", "answer": "The 'Changing your box' page saying 48 hours is out of date."}]
    m = asyncio.run(d.mold(REQUEST, "brief"))
    assert "retires that sentence only" in seen[0][1] and "no rule holds 7" in seen[-1][2]
    assert [r["source"] for r in m["rules"] if r["id"].startswith("DOC")] == ["doc:policy_read", "doc:policy_read"]
    assert "orders_get" in m["never_seen_working"] and "policy_read" not in m["never_seen_working"]
    assert "## Never seen working" in discovery.mold_md(m, "1.0.0", "o1")


def channel_world(accepts):
    def world(name, args):
        if name == "practice_reset":
            return {"ok": True}
        if args.get("channel") not in accepts:
            raise Refusal('tool error: {"error": "channel_unknown"}')
        return {"posted": True, "channel": args["channel"]}
    return world


def test_a_channel_heard_in_an_answer_is_tried_in_both_spellings():
    """Run 1: '#accounts' went into the app as Aoife said it; 177 live posts came back channel_unknown."""
    fw = People({**TOOLS, "practice_reset": tool(K)}, world=channel_world({"accounts"}))
    d = Discovery(None, fw, lambda r: None)
    d.qa = [{"person": "aoife", "question": "q", "answer": APPROVAL}]
    asyncio.run(d.probe_channels())
    tried = [(n, a.get("channel")) for n, a in fw.calls if n != "practice_reset"]
    assert tried == [("teamchat_post", "accounts"), ("teamchat_post", "#accounts"),
                     ("teamchat_request_approval", "accounts"), ("teamchat_request_approval", "#accounts")]
    assert fw.calls[-1][0] == "practice_reset" and all(a.get("idempotency_key", "").startswith("practice-channel-") for n, a in fw.calls[:4])
    asyncio.run(d.probe_channels())  # the factory calls it again after the interview: nothing is tried twice
    assert len(fw.calls) == 5
    assert any(a["channel"] == "accounts" and "refused" not in r for a, r in d.samples["teamchat_post"])
    assert any(a["channel"] == "#accounts" and "channel_unknown" in r.get("refused", "") for a, r in d.samples["teamchat_post"])
    m = d._channel_rules({"rules": [dict(RULES[0])], "numbers": {}})
    assert "'accounts'" in m["numbers"]["team chat channel accounts"] and len(m["rules"]) == 1
    text = describe_tools(TOOLS, d.samples)
    assert '"channel": "accounts"' in text and "channel_unknown" in text


def test_when_no_spelling_works_the_hand_over_needs_no_post():
    fw = People({**TOOLS, "practice_reset": tool(K)}, world=channel_world(set()))
    d = Discovery(None, fw, lambda r: None)
    d.qa = [{"person": "aoife", "question": "q", "answer": APPROVAL}]
    asyncio.run(d.probe_channels())
    m = d._channel_rules({"rules": [dict(RULES[0])], "numbers": {}})
    assert m["rules"][-1]["default"] and "pending" in m["rules"][-1]["text"] and "#accounts" in m["rules"][-1]["why"]


def test_a_timed_out_probe_does_not_lend_its_key_to_the_next_spelling():
    """Run 1: 192 of 371 live posts timed out. A call that timed out may still have run; under the same key the world replays its reply,
    so '#accounts' would have looked accepted."""
    done, first = {}, []

    def world(name, args):
        if name == "practice_reset":
            return {"ok": True}
        key = args.get("idempotency_key")
        if key in done:
            return done[key]  # the world's replay
        done[key] = r = {"posted": True, "channel": args["channel"]} if args["channel"] == "accounts" else None
        if not first:
            first.append(key)
            raise Timeout("ReadTimeout")  # it ran, the answer was lost
        if r is None:
            raise Refusal("tool error: channel_unknown")
        return r
    fw = People({"teamchat_post": TOOLS["teamchat_post"], "practice_reset": tool(K)}, world=world)
    d = Discovery(None, fw, lambda r: None)
    d.qa = [{"person": "aoife", "question": "q", "answer": APPROVAL}]
    asyncio.run(d.probe_channels())
    keys = [a["idempotency_key"] for n, a in fw.calls if n == "teamchat_post"]
    assert len(keys) == len(set(keys)) == 2 and d.channels["worked"] == [] and d.channels["refused"] == ["teamchat_post #accounts"]


def test_a_channel_probe_that_only_timed_out_decides_nothing():
    def world(name, args):
        raise Timeout("ReadTimeout")
    fw = People(TOOLS, world=world)
    d = Discovery(None, fw, lambda r: None)
    d.qa = [{"person": "aoife", "question": "q", "answer": APPROVAL}]
    asyncio.run(d.probe_channels())
    m = d._channel_rules({"rules": [dict(RULES[0])], "numbers": {}})
    assert len(m["rules"]) == 1 and "teamchat_post" not in d.samples


def test_when_the_analyst_gives_up_code_tries_each_untried_service_once():
    """Run 1: the analyst returned no calls after 6 reads; 13 changing services and 5 reads went into the build unseen."""
    def world(name, args):
        if name == "teamchat_post" and args["channel"] != "accounts":
            raise Refusal("tool error: channel_unknown")
        if name == "orders_get" and args["order_id"] == "LRO-2":
            return {"order": {"total": 2974, "customer": "cust-LR2"}}
        if name == "helpdesk_search":
            return {"ticket_ids": []}
        raise Refusal("tool error: not_found")
    fw = People(TOOLS, world=world)

    class L:
        async def json(self, role, system, user, check, **kw):
            return check({"calls": []})
    d = Discovery(L(), fw, lambda r: None)
    d.qa = [{"person": "roisin", "question": "q", "answer": "At 09:00: Sunday evenings bring the most tickets."}, {"person": "aoife", "question": "q", "answer": APPROVAL}]
    asyncio.run(d._try_services("r", "b", TOOLS, [], 1))
    called = {n: a for n, a in fw.calls}
    # changing services that need a record id wait for a real one; the others are tried once, a channel as it was heard
    assert set(called) == {"teamchat_post", "teamchat_request_approval", "helpdesk_search", "orders_search"}
    assert called["teamchat_post"]["channel"] == "#accounts" and called["teamchat_post"]["idempotency_key"].startswith("practice-")
    assert called["teamchat_request_approval"]["amount"] == 1 and "refused" in d.samples["teamchat_post"][0][1]
    assert not any("09" in str(a) for _, a in fw.calls)  # "At 09:00" is never taken for an id
    # an order id seen in a real reply: the blind read is tried with it, and never with one made up
    d.samples["orders_search"] = [({"customer": "cust-LR2"}, {"order_ids": ["LRO-2"]})]
    fw.calls.clear()
    asyncio.run(d._try_services("r", "b", TOOLS, [], 1))
    assert ("orders_get", {"order_id": "LRO-2"}) in fw.calls and d._worked("orders_get")
    assert not any(n == "orders_get_subscription" for n, _ in fw.calls)
    assert d._fill(TOOLS["orders_search"], d._ids()) == {"customer": "cust-LR2"}  # a value a real reply held under that name


def test_a_service_never_seen_working_is_marked_for_the_builder():
    text = describe_tools(TOOLS, {"orders_get": [({"order_id": "X"}, {"refused": "not_found"})]})
    block = text.split("## orders_get ")[1].split("## ")[0]
    assert "NEVER SEEN WORKING" in block and "NEVER SEEN WORKING" not in text.split("## payments_refund ")[1].split("## ")[0]
    assert "NEVER SEEN WORKING" not in describe_tools(TOOLS)  # without samples nothing is claimed


# ---- the rehearsal world plays Sim Hours people the same way

@pytest.fixture
def keyword_engine(monkeypatch):
    monkeypatch.setenv("REHEARSAL_PERSONA", "keyword")
    engine = importlib.import_module("rehearsal.engine")
    monkeypatch.setattr(engine, "CLIENT", importlib.import_module("rehearsal.tallow.client"))
    monkeypatch.setattr(engine, "TURN", {})

    async def no_model(*a, **k):
        raise AssertionError("keyword personas call no model")
    monkeypatch.setattr(engine.llm, "fast_json", no_model)
    return engine


def test_a_keyword_rehearsal_person_answers_word_for_word_or_with_a_set_line(keyword_engine):
    e = keyword_engine
    tom = dict(e.CLIENT.PEOPLE["tom"]["facts"])
    r = asyncio.run(e.answer("tom", "What if not everything was delivered?"))
    assert r == {"facts": ["P5"], "reply": tom["P5"]}
    lines = [asyncio.run(e.answer("tom", "What colour is the van?"))["reply"] for _ in range(3)]
    assert all(dunno(x) for x in lines) and lines[0].startswith("At 09:00:")  # the clock line, digits and all
    assert lines[1].startswith("Ask me about") and hints(lines[1])
    asked = hints(lines[1])[0]
    assert asyncio.run(e.answer("tom", f"What are the rules for {asked}?"))["facts"]  # the topic a set line names holds a fact


def test_a_fact_can_carry_its_own_trigger_words(keyword_engine, monkeypatch):
    e = keyword_engine
    client = types.SimpleNamespace(PEOPLE={"aoife": {"name": "Aoife", "title": "Accounts", "role": "accounts", "facts": [
        ("A1", APPROVAL, ("approval", "three hundred")), ("A2", REFUND, "refund")]}})
    monkeypatch.setattr(e, "CLIENT", client)
    assert asyncio.run(e.answer("aoife", "Who can approve a refund under three hundred euro?"))["facts"] == ["A1"]
    assert asyncio.run(e.answer("aoife", "How do we round a refund?"))["reply"] == REFUND
    assert dunno(asyncio.run(e.answer("aoife", "Do we charge for a paused subscription?"))["reply"])


def test_the_interview_reaches_a_keyword_persons_facts_through_their_set_line(keyword_engine):
    """End to end on the rehearsal persona: a set line names topics, and the follow-up questions with those words bring the facts back."""
    e = keyword_engine

    class World:
        tools = {}

        async def call(self, name, args, **kw):
            return await e.answer(args["persona_id"], args["question"])
    d = Discovery(None, World(), lambda r: None)
    known = set(e.CLIENT.PEOPLE)
    asyncio.run(d.ask("marek", "What colour is the van?"))
    asyncio.run(d.ask("marek", "What colour is the van, really?"))
    assert dunno(d.qa[0]["answer"]) and d.hints("marek")
    asyncio.run(d._follow_hints(known))
    facts = {t for i, t in e.CLIENT.PEOPLE["marek"]["facts"]}
    assert sum(x["answer"] in facts for x in d.qa) >= 2
