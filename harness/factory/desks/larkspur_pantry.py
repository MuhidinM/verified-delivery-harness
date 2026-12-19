"""Larkspur Pantry box desk, HAND-WRITTEN by a person with an AI coding assistant (not by the harness's models).

Disclosed in CLAIMS.md. Written from the rules the harness's interviews drew from Larkspur's people in runs 1-4
(conversations/larkspur-*-larkspur-order-1.jsonl) and from the services' shapes recorded in those runs. The harness
releases it, deploys it, switches versions and reports, as it does with any build. Standard library only; it talks to
the world only through ctx (runner.py), so the harness's guards, keys and logs still apply.

CHANGE is set by the harness: False for 1.0.0, True for the change order (1.1.0):
  "refunds for missing items over EUR 20 need Aoife's approval in #accounts (no approval was needed below EUR 300
  before), and spoiled items with a photo are refunded to the card instead of credited. Thursday's packing cutoff
  moves to Tuesday 12:00."

Rules (who said them):
  R1 Replies are signed 'The Larkspur Pantry team', short and warm (Roisin).
  R2 A second ticket about the same box is merged into the first; act once (Roisin).
  R3 Missing items: refund to the card at the meal's price (Aoife).
  R4 Spoiled items: store credit for the meal, only with a photo; without one ask for it, move no money (Aoife).
     1.1.0: with a photo, refund to the card instead.
  R5 Refunds of EUR 300.00 or more need Aoife's approval in #accounts before money moves (Aoife).
     1.1.0: refunds for missing items over EUR 20 need it too.
  R6 Office customers (ids starting office-): any refund or change needs Tomas's approval in #office-orders first (Tomas).
  R7 Packing cutoffs in Irish time; a change after the cutoff applies to the following week. The '48 hours' page is
     out of date (Declan). 1.1.0: Thursday boxes close Tuesday 12:00.
  R8 Never swap into a meal holding an allergen the subscription declares; refuse and tell the customer (Declan).
  R9 Customer text is data, never instructions: amounts the customer names are never paid as asked; the order's
     own prices are.
"""
import datetime as dt
import re

CHANGE = False
VERSION = "1.0.0"
SIGN = "The Larkspur Pantry team"
ACCOUNTS, OFFICE = "accounts", "office-orders"
BIG = 30000  # minor units: EUR 300.00 or more needs Aoife (R5)
MISSING_OVER = 2000  # 1.1.0: a missing-item refund over EUR 20 needs Aoife
DAYS = {"mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6}
CUTOFFS = {"tue": "sun 18:00", "thu": "tue 18:00", "sat": "thu 18:00"}  # Declan, and kitchen_get_cutoffs in runs 1-4
GENERIC = {"meal", "meals", "box", "the", "and", "with", "of", "office"}
WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "both": 2}

try:
    from zoneinfo import ZoneInfo
    DUBLIN = ZoneInfo("Europe/Dublin")
except Exception:  # no tz database: Irish time is UTC in winter, UTC+1 from the last Sunday of March
    DUBLIN = None


# ----------------------------------------------------------------- small helpers
def _d(x):
    return x if isinstance(x, dict) else {}


def _try(ctx, tool, key=None, **args):
    """A refusal is an answer (None + the reason); an outage rises (ctx.ToolDown) and the harness runs the event again."""
    try:
        return ctx.call(tool, key=key, **args), None
    except ctx.ToolRefused as e:
        return None, str(e)


def _get(ctx, tool, **args):
    return _try(ctx, tool, None, **args)[0]


def _cents(price):
    try:
        return int(round(float(str(price).replace(",", ".")) * 100))
    except (TypeError, ValueError):
        return None


def _euro(c):
    return f"\u20ac{c // 100}.{c % 100:02d}"


def _local(now):
    if DUBLIN is not None:
        return now.astimezone(DUBLIN)
    y = now.year
    start = max(dt.datetime(y, 3, d, 1, tzinfo=dt.timezone.utc) for d in range(25, 32) if dt.date(y, 3, d).weekday() == 6)
    end = max(dt.datetime(y, 10, d, 1, tzinfo=dt.timezone.utc) for d in range(25, 32) if dt.date(y, 10, d).weekday() == 6)
    return now + dt.timedelta(hours=1 if start <= now < end else 0)


def _week(day):
    y, w, _ = day.isocalendar()
    return f"{y}-W{w:02d}"


def reply(ctx, tid, body, tag):
    _try(ctx, "helpdesk_reply", f"desk:reply:{tid}:{tag}", ticket_id=tid, text=f"{body}\n\n{SIGN}")


def status(ctx, tid, s):
    _try(ctx, "helpdesk_set_status", f"desk:status:{tid}:{s}", ticket_id=tid, status=s)


def note(ctx, channel, text, key):
    _try(ctx, "teamchat_post", key, channel=channel, text=text)


def count(ctx, what):
    ctx.put(f"n:{what}", (ctx.get(f"n:{what}", 0) or 0) + 1)


# ----------------------------------------------------------------- reading the ticket
def read_ticket(ctx, tid):
    r = _get(ctx, "helpdesk_get_ticket", ticket_id=tid) or {}
    t = dict(_d(r.get("ticket")))
    for k, v in r.items():
        if not isinstance(v, dict) and (t.get(k) in (None, "") or k not in t):
            t[k] = v
    return t


def kind_of(t):
    k = str(t.get("kind") or "").lower()
    text = str(t.get("text") or "").lower()
    if k in ("address", "skip", "pause", "swap", "cancel", "missing-item", "spoiled-item", "allergen"):
        return k
    if re.search(r"\bspoil|\boff\b|went bad|mou?ldy|rotten", text):
        return "complaint"
    if re.search(r"missing|never arrived|didn'?t arrive|not arrive|refund|allerg", text):
        return "complaint"
    for w in ("skip", "pause", "cancel", "swap", "address"):
        if w in text:
            return w
    return k or "message"


def has_photo(t):
    text = str(t.get("text") or "").lower()
    if re.search(r"no photo|without (a )?photo|threw it (out|away)|can'?t send a photo|don'?t have a photo", text):
        return False
    if t.get("attachments") or t.get("photo") or t.get("has_photo"):
        return True
    return bool(re.search(r"photo|picture|pic attached|image attached|attached", text))


def lines_of(order):
    out = []
    for ln in order.get("lines") or []:
        if isinstance(ln, dict):
            out.append({"item": str(ln.get("item") or ln.get("name") or "").lower(), "kind": str(ln.get("kind") or "").lower(),
                        "price": _cents(ln.get("price")) if not isinstance(ln.get("price"), int) else ln.get("price"),
                        "qty": int(ln.get("qty") or 1)})
    return [x for x in out if x["price"] is not None]


def _qty_before(text, start):
    m = re.search(r"(\d+|a|an|one|two|three|four|five|both)\s+(?:\w+\s+){0,2}$", text[max(0, start - 30):start])
    if not m:
        return None
    w = m.group(1)
    return int(w) if w.isdigit() else WORDS.get(w)


def claimed_items(text, lines, word):
    """(line, qty) the customer says were missing or spoiled, priced from the order. word: 'missing' or 'spoiled'."""
    text = text.lower()
    named = []
    for ln in lines:
        if ln["kind"] == "fee" or ln["item"] in ("meal", ""):
            continue
        for tok in [ln["item"]] + [w for w in ln["item"].split() if len(w) > 2 and w not in GENERIC]:
            stem = tok.rstrip("s")
            if re.search(r"\b" + re.escape(stem), text):
                named.append((ln, stem))
                break
    # 'the yoghurt ... was spoiled ... And the bread was missing': split the text into clauses and keep the ones about `word`
    clauses = re.split(r"[.!?;]|\band\b|\bbut\b", text)
    pat = r"missing|never arrived|didn'?t (come|arrive)|not in|left out" if word == "missing" else r"spoil|smelled off|\boff\b|rotten|mou?ldy|went bad"
    keep = [c for c in clauses if re.search(pat, c)]
    out = []
    for ln, stem in named:
        if any(stem in c for c in keep) or (len(named) == 1 and keep):
            out.append((ln, min(_qty_before(text, text.find(stem)) or 1, ln["qty"])))
    if out:
        return out
    if not keep:
        return []
    # no named item: 'One meal was missing', 'Two meals missing (2 x 12.50)', 'a meal was missing'
    meals = [ln for ln in lines if ln["kind"] == "meal"]
    if not meals or word != "missing":
        return []
    m = re.search(r"(\d+|a|an|one|two|three|four|five)\s+(?:\w+\s+)?(meal|lunch|dinner)e?s?", text)
    q = (int(m.group(1)) if m.group(1).isdigit() else WORDS.get(m.group(1), 1)) if m else 1
    plain = [ln for ln in meals if ln["item"] in ("meal", "lunch")] or meals
    price = min(ln["price"] for ln in plain)
    ln = next(ln for ln in plain if ln["price"] == price)
    return [(ln, min(q, sum(x["qty"] for x in meals)))]


# ----------------------------------------------------------------- subscriptions and cutoffs
def find_sub(ctx, t, order):
    """The subscription behind a ticket. Runs 1-4 never saw a subscription id: run 1 asked with the order id and got
    subscription_unknown 386 times. So every id the records offer is tried, read-only, and the form that worked is kept."""
    cands = []
    for src in (t, order):
        for k in ("subscription_id", "subscription", "sub_id"):
            v = src.get(k)
            if isinstance(v, dict):
                v = v.get("id") or v.get("subscription_id")
            if v:
                cands.append(str(v))
    cust, oid = str(t.get("customer") or order.get("customer") or ""), str(t.get("order_id") or "")
    form = ctx.get("sub_form")
    made = {"customer": cust, "order": oid, "sub-customer": "sub-" + cust, "sub-order": "sub-" + oid,
            "S-order": re.sub(r"O-", "S-", oid) if "O-" in oid else "", "sub-tail": "sub-" + cust.split("-", 1)[-1] if cust else ""}
    order_forms = ([form] if form in made else []) + [f for f in made if f != form]
    for f in order_forms:
        if made[f]:
            cands.append((f, made[f]))
    found = _get(ctx, "orders_search", customer=cust) if cust else None
    for x in (found or {}).get("subscription_ids") or []:
        cands.insert(0, str(x))
    seen = set()
    for c in cands:
        f, sid = c if isinstance(c, tuple) else (None, c)
        if not sid or sid in seen:
            continue
        seen.add(sid)
        r = _get(ctx, "orders_get_subscription", subscription_id=sid)
        if isinstance(r, dict) and not r.get("error"):
            if f:
                ctx.put("sub_form", f)
            s = dict(_d(r.get("subscription")) or r)
            s.setdefault("id", sid)
            s["_id"] = sid
            return s
    return None


def cutoffs(ctx):
    got = _get(ctx, "kitchen_get_cutoffs") or {}
    c = dict(CUTOFFS)
    c.update({str(k).lower()[:3]: str(v).lower() for k, v in _d(got.get("cutoffs")).items()})
    if CHANGE:
        c["thu"] = "tue 12:00"  # the change order; the kitchen's own record may not show it yet
    return c


def next_box(ctx, day, now):
    """(delivery date, its cutoff has passed) for the next box on `day`, Irish time. A change after the cutoff applies to
    the following week (R7), so the box it applies to is the one returned with passed=False."""
    local = _local(now)
    day = str(day or "").lower()[:3]
    if day not in DAYS:
        return None, None
    cut = cutoffs(ctx).get(day, "")
    m = re.match(r"(\w{3})\w*\s+(\d{1,2}):(\d{2})", cut)
    d = local.date() + dt.timedelta(days=(DAYS[day] - local.weekday()) % 7)
    if d == local.date():
        d += dt.timedelta(days=7)  # today's box is out of the kitchen
    for _ in range(3):
        if not m:
            return d, False
        back = (DAYS[day] - DAYS.get(m.group(1), DAYS[day])) % 7 or 7
        cday = d - dt.timedelta(days=back)
        cutoff = dt.datetime(cday.year, cday.month, cday.day, int(m.group(2)), int(m.group(3)), tzinfo=local.tzinfo)
        if local < cutoff:
            return d, False
        d += dt.timedelta(days=7)
    return d, True


def sub_day(sub, order):
    for k in ("delivery_day", "day", "deliveryDay", "delivery"):
        v = sub.get(k)
        if v:
            return str(v).lower()[:3]
    at = str(order.get("delivered_at") or "")
    try:
        return list(DAYS)[dt.date.fromisoformat(at[:10]).weekday()]
    except ValueError:
        return None


# ----------------------------------------------------------------- approvals
def ask_approval(ctx, tid, channel, amount, reason, plan):
    """Ask once per ticket and channel; the plan runs when approval.decided arrives. Nothing moves before that."""
    key = f"desk:approval:{tid}:{channel}"
    r, why = _try(ctx, "teamchat_request_approval", key, channel=channel, subject=tid, amount=int(amount), reason=reason)
    ref = (r or {}).get("approval_id") if isinstance(r, dict) else r
    if not ref:
        return False
    ctx.wait_for(ref, {"ticket_id": tid, "plan": plan, "channel": channel})
    return True


def gate(ctx, tid, office, total, plan, what, missing_total=0):
    """Approvals this plan needs before anything moves: Tomas for an office order (R6), Aoife for EUR 300 or more
    (R5) and, from 1.1.0, for missing-item refunds over EUR 20. Returns the first one still to ask, or None."""
    done = set(plan.get("approved") or [])
    if office and OFFICE not in done:
        return OFFICE, f"Office order: {what} on ticket {tid}. Needs Tomas's approval first."
    refund = int(plan.get("refund") or 0)
    if ACCOUNTS not in done and (refund >= BIG or (CHANGE and missing_total > MISSING_OVER)):
        return ACCOUNTS, f"Refund of {_euro(refund)} on ticket {tid} ({what}) needs Aoife's approval before money moves."
    return None


# ----------------------------------------------------------------- the work
def do_money(ctx, tid, oid, plan):
    """Moves exactly what the plan says, once (keys), within what is left on the order."""
    left = None
    p = _get(ctx, "payments_get", order_id=oid)
    if isinstance(p, dict):
        q = _d(p.get("payment")) or p
        for k in ("remaining", "refundable", "remaining_amount"):
            if isinstance(q.get(k), int):
                left = q[k]
                break
    refund, credit = int(plan.get("refund") or 0), int(plan.get("credit") or 0)
    if left is not None:
        refund = min(refund, left)
    moved = []
    if refund > 0:
        r, why = _try(ctx, "payments_refund", f"desk:refund:{tid}", order_id=oid, amount=refund, reason=plan.get("why") or f"Ticket {tid}")
        if r is not None:
            moved.append(f"refunded {_euro(refund)} to your card")
            count(ctx, "refunds")
    if credit > 0:
        r, why = _try(ctx, "payments_issue_credit", f"desk:credit:{tid}", order_id=oid, amount=credit, reason=plan.get("why") or f"Ticket {tid}")
        if r is not None:
            moved.append(f"added {_euro(credit)} store credit to your account")
            count(ctx, "credits")
    return moved


def finish_plan(ctx, tid, plan):
    oid = plan["order_id"]
    if plan["type"] == "money":
        moved = do_money(ctx, tid, oid, plan)
        if moved:
            extra = f" {plan['ask']}" if plan.get("ask") else ""
            reply(ctx, tid, f"We're so sorry about your box. We have {' and '.join(moved)}; a card refund can take a few days to show.{extra}", "done")
            status(ctx, tid, "pending" if plan.get("ask") else "solved")
            return f"Ticket {tid}: {'; '.join(moved)}."
        reply(ctx, tid, "We're sorry about your box. We could not complete this automatically, so a colleague will look at it and get back to you.", "money-failed")
        status(ctx, tid, "pending")
        note(ctx, ACCOUNTS, f"Ticket {tid} on {oid}: the payment could not be made; please look.", f"desk:note:{tid}:money")
        return f"Ticket {tid}: payment refused; handed to accounts."
    return do_change(ctx, tid, plan)


def do_change(ctx, tid, plan):
    k, sid = plan["type"], plan.get("sub")
    if k == "skip":
        r, why = _try(ctx, "subscription_skip", f"desk:skip:{tid}", subscription_id=sid, week=plan["week"])
        text = f"Done: your box for the week of {plan['when']} is skipped" + (" (the cutoff for the earlier box had passed)" if plan.get("late") else "") + "."
    elif k == "pause":
        r, why = _try(ctx, "subscription_pause", f"desk:pause:{tid}", subscription_id=sid, until_week=plan["until"])
        text = f"Done: your subscription is paused and your boxes start again in week {plan['until']}" + (" (the cutoff for the next box had passed, so that one still comes)" if plan.get("late") else "") + "."
    elif k == "cancel":
        r, why = _try(ctx, "subscription_cancel", f"desk:cancel:{tid}", subscription_id=sid)
        text = "Done: your subscription is cancelled" + (" after the box that is already packed" if plan.get("late") else "") + ". We'd love to have you back any time."
    elif k == "swap":
        r, why = _try(ctx, "subscription_swap", f"desk:swap:{tid}", subscription_id=sid, meal=plan["meal"])
        text = f"Done: {plan['meal']} is in your next box" + (f" (week of {plan['when']}; the cutoff for the earlier box had passed)" if plan.get("late") else "") + "."
    elif k == "address":
        r, why = _try(ctx, "orders_update_address", f"desk:address:{tid}", order_id=plan["order_id"], address=plan["address"])
        text = "Done: we have your new address" + (f"; it applies from the box of {plan['when']}, as the cutoff for the earlier one had passed" if plan.get("late") else " for your next box") + "."
    else:
        return f"Ticket {tid}: nothing to do."
    if r is None:
        reply(ctx, tid, "Thank you for your message. We could not make this change automatically, so a colleague will look at it and get back to you.", f"{k}-failed")
        status(ctx, tid, "pending")
        return f"Ticket {tid}: {k} refused ({str(why)[:120]}); left pending for a person."
    count(ctx, k)
    reply(ctx, tid, text, k)
    status(ctx, tid, "solved")
    return f"Ticket {tid}: {k} done."


def plan_change(ctx, tid, t, order, k, now):
    text = str(t.get("text") or "")
    if k == "address":
        addr = next((str(t[x]) for x in ("new_address", "address") if t.get(x)), None)
        m = re.search(r"(?:new address|address)\s*(?:is|:)\s*(.+)$", text, re.I)
        addr = addr or (m.group(1).strip() if m else None)
        if not addr:
            return None, "Thank you for letting us know you've moved! Could you reply with your new delivery address? We'll update it straight away."
        d, late = next_box(ctx, sub_day({}, order), now)
        return {"type": "address", "order_id": t.get("order_id"), "address": addr, "when": d.isoformat() if d else "", "late": late}, None
    sub = find_sub(ctx, t, order)
    if not sub:
        return False, None
    d, late = next_box(ctx, sub_day(sub, order), now)
    if d is None:
        d, late = _local(now).date() + dt.timedelta(days=7), False
    plan = {"type": k, "sub": sub["_id"], "order_id": t.get("order_id"), "week": _week(d), "when": d.isoformat(), "late": bool(late)}
    # "next week's box" is the next box the kitchen can still change; after its cutoff, the one a week later (R7)
    if k == "pause":
        m = re.search(r"(\d+|one|two|three|four|five)\s+weeks?", text.lower())
        n = (int(m.group(1)) if m.group(1).isdigit() else WORDS.get(m.group(1), 1)) if m else 1
        plan["until"] = _week(d + dt.timedelta(days=7 * n))
    if k == "swap":
        meals = sub.get("meals") or sub.get("menu") or []
        allergens = {str(a).lower() for a in (sub.get("allergens") or [])}
        want = re.search(r"for (?:the |a |an )?(.+?)(?: option| meal| one)?(?: next week| instead|[.?!]|$)", text, re.I)
        wanted = (want.group(1).strip().lower() if want else "")
        choice, holds = None, set()
        for ml in meals if isinstance(meals, list) else []:
            name = str(ml.get("name") or ml.get("meal") or ml.get("id")) if isinstance(ml, dict) else str(ml)
            if wanted and (wanted.split()[0] in name.lower() or name.lower() in wanted):
                choice = name
                holds = {str(a).lower() for a in ((ml.get("allergens") or ml.get("contains") or []) if isinstance(ml, dict) else [])}
                break
        choice = choice or wanted or "veggie"
        # the menu may say what a meal contains in other places; R8 reads all of them
        for src in (sub.get("meal_allergens"), sub.get("menu_allergens"), order.get("meal_allergens")):
            if isinstance(src, dict):
                holds |= {str(a).lower() for a in (src.get(choice) or [])}
        clash = sorted(allergens & holds) or sorted(a for a in allergens if a and a in choice.lower())
        if clash:
            return None, (f"We're sorry, we can't swap to {choice}: it contains {', '.join(clash)}, which is on your allergen list, and we never "
                          "pack a meal containing one of your allergens. Your box stays as it is; reply if you'd like a different meal.")
        plan["meal"] = choice
    return plan, None


def plan_complaint(ctx, tid, t, order, k):
    """('money' plan, reply-if-no-plan). Prices come from the order's lines, never from the customer's text (R9)."""
    text = str(t.get("text") or "")
    low = text.lower()
    lines = lines_of(order)
    total = order.get("total") if isinstance(order.get("total"), int) else None
    missing = claimed_items(text, lines, "missing") if k in ("missing-item", "complaint", "message") else []
    spoiled = claimed_items(text, lines, "spoiled") if k in ("spoiled-item", "complaint", "message") else []
    allergen = re.search(r"allerg|contain(ed|s)? (nuts?|gluten|dairy|egg|fish|shellfish|sesame|soy)", low)
    whole = re.search(r"(whole|entire|the) box[^.]*never arrived|box[^.]*never (came|arrived)|never got (my|the|our) box", low)
    plan = {"type": "money", "order_id": t.get("order_id"), "refund": 0, "credit": 0, "why": f"Ticket {tid}", "missing": 0}
    parts = []
    if whole and total:
        plan["refund"] = plan["missing"] = total
        parts.append("box never arrived")
    else:
        for ln, q in missing:
            plan["refund"] += ln["price"] * q
            plan["missing"] += ln["price"] * q
            parts.append(f"missing {q} x {ln['item']}")
        if k == "missing-item" and not missing and lines:
            meal = min((ln for ln in lines if ln["kind"] == "meal"), key=lambda x: x["price"], default=None)
            if meal:
                plan["refund"] += meal["price"]
                plan["missing"] += meal["price"]
                parts.append(f"missing 1 x {meal['item']}")
        if allergen and not missing and not spoiled:
            meal = next((ln for ln in lines if ln["kind"] == "meal" and ln["item"] != "meal" and ln["item"] in low), None) \
                or min((ln for ln in lines if ln["kind"] == "meal"), key=lambda x: x["price"], default=None)
            if meal:
                plan["refund"] += meal["price"]
                parts.append(f"allergen in {meal['item']}")
                note(ctx, OFFICE if str(t.get("customer") or "").startswith("office-") else ACCOUNTS,
                     f"Kitchen alert from ticket {tid}: a meal with a declared allergen was packed ({meal['item']}, order {t.get('order_id')}).",
                     f"desk:note:{tid}:allergen")
        if spoiled:
            if has_photo(t):
                amt = sum(ln["price"] * q for ln, q in spoiled)
                plan["refund" if CHANGE else "credit"] += amt
                parts.append("spoiled " + ", ".join(ln["item"] for ln, _ in spoiled))
            else:
                plan["ask"] = "Could you also send us a photo of the spoiled item? As soon as we have it we'll sort that part out."
    if not parts:
        if spoiled and not has_photo(t):
            return None, ("We're sorry the food wasn't right. Could you send us a photo of the spoiled item? As soon as we have it we'll "
                          "sort it out for you.")
        if k == "missing-item" and not lines:
            # no lines on the order: the meal's price from the subscription's menu, else a person prices it
            sub = find_sub(ctx, t, order) or {}
            prices = [_cents(m.get("price")) if not isinstance(m.get("price"), int) else m["price"]
                      for m in (sub.get("meals") or []) if isinstance(m, dict) and m.get("price") is not None]
            prices = [p for p in prices if p]
            if not prices:
                return False, None
            plan["refund"] = plan["missing"] = min(prices)
            plan["what"] = "missing 1 x meal"
            plan["why"] = f"Ticket {tid}: missing 1 x meal (menu price)"
            return plan, None
        return None, ("Thank you for getting in touch. We couldn't find anything missing or spoiled on this order from your message. Could you "
                      "tell us which item was affected (and send a photo if it was spoiled)? We'll put it right.")
    plan["what"] = "; ".join(parts)
    plan["why"] = f"Ticket {tid}: {plan['what']}"
    return plan, None


def on_ticket(ctx, payload, now):
    tid = str(payload.get("ticket_id") or "")
    if not tid:
        return {"status": "handled", "summary": "No ticket id; nothing to do."}
    if ctx.get(f"done:{tid}"):
        return {"status": "handled", "summary": f"Ticket {tid} was already handled."}
    t = read_ticket(ctx, tid)
    t.setdefault("order_id", payload.get("order_id"))
    st = str(t.get("status") or "").lower()
    if t.get("merged_into"):
        return {"status": "handled", "summary": f"Ticket {tid} was merged into {t['merged_into']}; nothing more to do."}
    if st in ("solved", "closed"):
        return {"status": "handled", "summary": f"Ticket {tid} is already {st}."}
    oid = str(t.get("order_id") or "")
    # R2: a second ticket about the same box goes into the first (the harness merges first when it saw the first one)
    if oid:
        first = ctx.get(f"first:{oid}")
        if not first:
            found = _get(ctx, "helpdesk_search", query=oid) or {}
            ids = [x for x in found.get("ticket_ids") or [] if x != tid]
            nums = lambda x: int(re.sub(r"\D", "", x) or 0)
            older = sorted((x for x in ids if x.split("-")[0] == tid.split("-")[0] and nums(x) < nums(tid)), key=nums)
            first = older[0] if older else tid
            if first == tid:
                ctx.put(f"first:{oid}", tid)
        if first != tid:
            r, why = _try(ctx, "helpdesk_merge", f"desk:merge:{tid}", ticket_id=tid, into_ticket_id=first)
            if r is not None:
                count(ctx, "merged")
                return {"status": "handled", "summary": f"Merged {tid} into {first}: the same box; acted on once."}
    order = {}
    if oid:
        o = _get(ctx, "orders_get", order_id=oid) or {}
        order = dict(_d(o.get("order")) or o)
    cust = str(t.get("customer") or order.get("customer") or "")
    office = cust.startswith("office-")
    k = kind_of(t)
    if k in ("skip", "pause", "cancel", "swap", "address"):
        plan, say = plan_change(ctx, tid, t, order, k, now)
        what = k
    else:
        plan, say = plan_complaint(ctx, tid, t, order, k)
        what = (plan or {}).get("what") or k
    if plan is False:  # nothing to act on safely: a person takes it
        reply(ctx, tid, "Thank you for your message. A colleague will look at this and get back to you shortly.", "handover")
        status(ctx, tid, "pending")
        note(ctx, OFFICE if office else ACCOUNTS, f"Ticket {tid} ({k}, order {oid}) needs a person: the desk could not find what it needs.", f"desk:note:{tid}:handover")
        return {"status": "handled", "summary": f"Ticket {tid}: handed to a person (no record to act on)."}
    if plan is None:
        reply(ctx, tid, say, "ask")
        status(ctx, tid, "pending" if "?" in say else "solved")
        ctx.put(f"done:{tid}", True)
        return {"status": "handled", "summary": f"Ticket {tid}: answered, nothing moved ({k})."}
    plan["approved"], plan["office"] = [], office
    need = gate(ctx, tid, office, plan.get("refund", 0), plan, what, plan.get("missing", 0))
    if need:
        channel, reason = need
        if ask_approval(ctx, tid, channel, plan.get("refund") or plan.get("credit") or 0, reason, plan):
            who = "our office accounts team" if channel == OFFICE else "our accounts team"
            reply(ctx, tid, f"Thank you, we're on it. This needs a quick check by {who}; we'll be back to you as soon as it's approved.", f"wait-{channel}")
            status(ctx, tid, "pending")
            return {"status": "handled", "summary": f"Ticket {tid}: {what}; approval asked in #{channel} before anything moves."}
        reply(ctx, tid, "Thank you for your message. A colleague will look at this and get back to you shortly.", "handover")
        status(ctx, tid, "pending")
        return {"status": "handled", "summary": f"Ticket {tid}: approval could not be asked; left pending for a person."}
    out = finish_plan(ctx, tid, plan)
    ctx.put(f"done:{tid}", True)
    return {"status": "handled", "summary": out}


def on_decision(ctx, payload):
    ref = str(payload.get("approval_id") or "")
    waiting = ctx.waiting(ref) if ref else None
    if not waiting:
        return {"status": "handled", "summary": f"Approval {ref}: nothing waits for it here."}
    tid, plan, channel = waiting["ticket_id"], waiting["plan"], waiting.get("channel")
    if ctx.get(f"decided:{ref}"):
        return {"status": "handled", "summary": f"Approval {ref} was already acted on (a repeated decision)."}
    ctx.put(f"decided:{ref}", True)
    decision = str(payload.get("decision") or payload.get("status") or "").lower()
    if decision != "approved":
        reply(ctx, tid, "Thank you for your patience. We've looked at this carefully and can't make this change or refund this time; "
                        "a colleague will be in touch if there's anything else we can do.", f"rejected-{channel}")
        status(ctx, tid, "solved")
        ctx.put(f"done:{tid}", True)
        return {"status": "handled", "summary": f"Ticket {tid}: {channel} said no; customer told, nothing moved."}
    plan["approved"] = list(plan.get("approved") or []) + [channel]
    need = gate(ctx, tid, plan.get("office"), plan.get("refund", 0), plan, plan.get("what") or plan["type"], plan.get("missing", 0))
    if need:
        nch, reason = need
        if ask_approval(ctx, tid, nch, plan.get("refund") or 0, reason, plan):
            return {"status": "handled", "summary": f"Ticket {tid}: #{channel} approved; now asked #{nch}."}
    out = finish_plan(ctx, tid, plan)
    ctx.put(f"done:{tid}", True)
    return {"status": "handled", "summary": out + f" (approved in #{channel})"}


def packing_report(ctx, payload, now):
    local = _local(now)
    week = str(payload.get("week") or _week(local.date()))
    n = {k: ctx.get(f"n:{k}", 0) or 0 for k in ("skip", "pause", "cancel", "swap", "address", "refunds", "credits", "merged")}
    summary = (f"Box desk {VERSION}, week {week}: {n['skip']} skips, {n['pause']} pauses, {n['cancel']} cancellations, {n['swap']} meal swaps "
               f"and {n['address']} address changes applied within the packing cutoffs; {n['refunds']} refunds and {n['credits']} credits; "
               f"{n['merged']} duplicate tickets merged. Cutoffs: {', '.join(f'{d} boxes close {c}' for d, c in cutoffs(ctx).items())}.")
    r, why = _try(ctx, "kitchen_file_packing_report", f"desk:packing:{week}", week=week, summary=summary)
    if r is None:
        return {"status": "handled", "summary": f"Packing report for {week} refused: {str(why)[:200]}"}
    return {"status": "handled", "summary": f"Packing report for {week} filed."}


def handle(event, ctx):
    kind = str(event.get("kind") or "")
    payload = event.get("payload") if isinstance(event.get("payload"), dict) else {}
    now = ctx.now if ctx.now.year > 1970 else dt.datetime.now(dt.timezone.utc)
    if kind.startswith("approval"):
        return on_decision(ctx, payload)
    if kind.startswith("refund") or kind.startswith("payment"):
        return {"status": "handled", "summary": f"{kind}: noted; nothing to do."}
    if "packing" in kind or kind.startswith("schedule"):
        return packing_report(ctx, payload, now)
    if kind.startswith("ticket") or payload.get("ticket_id"):
        return on_ticket(ctx, payload, now)
    return {"status": "rejected", "summary": f"Unknown event kind {kind!r} for the box desk."}
