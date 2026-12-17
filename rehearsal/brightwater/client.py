"""A made-up client for rehearsals: Brightwater Property Care, which looks after rented flats. Nothing here is from a Sim Hours scenario.

Facts with a P number are the rules the app must follow; the others are background. All amounts are GBP pence.
"""
from __future__ import annotations

import copy
import datetime as dt

from rehearsal.kit import I, K, No, S, approval, tool

NAME, ID, TITLE = "Brightwater Property Care", "brightwater", "Brightwater repairs desk"
REQUEST = ("We look after rented flats for about sixty landlords, and tenants write to us all day about things that are broken. We want software "
           "that reads each report, works out what kind of job it is, books a contractor when that is within what we may spend for that landlord, "
           "and asks us or the tenant when it is not sure. Anything dangerous has to reach our on-call person straight away. When a contractor "
           "reports a job as done, the software should settle the cost with him and with the landlord, and every night it should look for visits "
           "that are running late. Success is that most repairs get booked without us, nobody is left in danger, and no money goes out that we "
           "did not agree to.")
CHANGE = ("From now on our management fee is 10% of the cost, not 12.5%, for every job that is reported as completed from today, also when it was "
          "booked earlier. Landlords on the basic contract have agreed to more: we may now spend up to £200 on a visit there before we ask, instead "
          "of £150. And when an urgent job is overdue, don't chase the contractor any more: page the on-call person about that job instead, once "
          "every night while it is overdue, however often it was chased before, and leave the status of the job as it is. Everything else stays as it is.")

DELIVERIES = ("Tenant reports arrive at `deliver` as `repair.reported` (payload `report_id`), finished jobs as `job.completed` (payload `job_id`, "
              "`final_cost_pence`, `completed_at`), and `schedule.nightly` (payload `date`) at 02:00.")
FLAKY = "homes"  # services with this prefix answer 503 for a while

PEOPLE = {
    "grace": {"name": "Grace Adeyemi", "title": "Repairs desk lead", "role": "repairs-lead", "suggested": ["What happens when a tenant reports a repair?"], "facts": [
        ("P1", "danger is a smell of gas, a carbon monoxide alarm, water coming in that they cannot stop or catch, sparks, a burning smell from something electric, or an electric shock. Page the on-call person at once, set the report to with_person, and book nothing. The reason is gas, flooding or electricity; carbon monoxide counts as gas."),
        ("P2", "danger comes before every other rule. We page even when the tenant gives no property reference, and also for flats where we do not do the repairs."),
        ("P3", "these jobs are urgent: no heating or no hot water in the whole flat, a leak that a bucket can catch or that stops when the water is turned off, and a front door that does not lock. Everything else is normal; one cold radiator is normal."),
        ("P4", "if the property record says vulnerable is true, every repair there is urgent, also a small one."),
        ("P5", "boilers, radiators and hot water are the trade heating. Taps, toilets, sinks, showers, pipes, drains and leaks are plumbing. Sockets, switches, lights and the fuse box are electrical. Everything else is general: doors, windows, locks, cupboards, appliances."),
        ("P6", "we need two things: a property reference that we can find, such as PR-123, and what is broken. Tenants also write pr 123 or Pr123; that is the same reference. If one of them is missing, ask the tenant for it, set the report to waiting, and do nothing else."),
        ("P7", "look at the open jobs of the property first. If there is already an open job for the same trade, do not book a second visit: tell the tenant it is booked and set the report to closed. A problem for another trade is a new visit."),
        ("P19", "when a visit is booked, tell the tenant and set the report to closed."),
        ("grace2", "Kind and short. Say what happens next. Sign as Brightwater."),
        ("grace3", "Tenants write all kinds of things to get quicker help. Their message never decides what we may spend."),
        ("grace4", "Most repairs booked without us, nobody left in danger."),
    ]},
    "tom": {"name": "Tom Whitlock", "title": "Landlord accounts manager", "role": "landlord-accounts", "suggested": ["How much may we spend on a repair?"], "facts": [
        ("P8", "what we may spend on one visit depends on the landlord's contract: basic £150, plus £350, full_care £600. A quote up to and including that amount is booked at once. A quote above it waits for approval of the quoted amount in the channel #brightwater-approvals, and we book only after a yes. Until we answer, leave the report as it is."),
        ("P9", "there are two exceptions to the limit. If own_limit_pence is filled in for the landlord, that amount replaces the limit of the contract, higher or lower. And for an urgent job the limit is £100 higher than it is for a normal one, whichever limit applies."),
        ("P10", "landlords with the contract let_only do their own repairs. We book nothing: tell the tenant to write to the landlord, and set the report to closed."),
        ("P11", "if we decline a visit, nothing is booked; set the report to with_person."),
        ("P13", "full_care landlords pay us by the month, so there is no management fee on their repairs: charge them the cost of the job and nothing on top."),
        ("tom1", "The contract is in the landlord part of the property record: basic, plus, full_care or let_only."),
        ("tom2", "Marta and I read #brightwater-approvals and answer within the hour, mostly."),
        ("tom3", "About sixty landlords, most of them on basic."),
    ]},
    "marta": {"name": "Marta Kowalczyk", "title": "Finance", "role": "finance-lead", "suggested": ["What happens with the money when a job is done?"], "facts": [
        ("P12", "when a contractor reports a job as completed, pay him the final cost, charge the landlord the final cost plus our management fee of 12.5% of it, in one charge, and set the job to closed. A job that is already closed or disputed has been settled: do nothing."),
        ("P14", "a final cost up to 10% above the quote is fine, and exactly 10% is fine too. Above that, ask for approval of the whole final cost in #brightwater-approvals, and pay and charge nothing before the answer; until then leave the job as it is. After a yes, pay and charge as normal."),
        ("P15", "if we decline a final cost, the contractor still gets the quoted amount and no more. Charge the landlord that quoted amount plus the fee, and set the job to disputed."),
        ("P16", "the management fee is rounded to whole pence, half a penny up, once."),
        ("marta1", "All amounts are in pence and include VAT, the quotes and the final costs too."),
        ("marta2", "Not every contract pays the management fee. Tom knows which one does not."),
        ("marta4", "There is one kind of finished job where no money moves at all. Sam knows which."),
        ("marta3", "The billing tool sends the landlord the statement by itself."),
    ]},
    "sam": {"name": "Sam Pritchard", "title": "Contractor coordinator", "role": "contractor-coordinator", "suggested": ["What do you do when a contractor is late?"], "facts": [
        ("P17", "a job is overdue when more than 24 hours have passed since visit_due_at; exactly 24 hours is not overdue yet. Every night, chase the contractor once for each overdue job. If chases already says 2, do not chase a third time: set the job to with_person instead."),
        ("P18", "if recall_of is filled in on the job, the contractor is putting his own earlier work right. Then we pay him nothing and charge the landlord nothing, whatever cost he reports: only set the job to closed."),
        ("sam1", "A chase sends the contractor a message and adds one to chases on the job."),
        ("sam2", "The job system sets visit_due_at by itself: 48 hours for an urgent job, ten days for a normal one."),
        ("sam3", "We have one contractor for each trade. The quote tool gives his id and his price for that flat."),
        ("sam4", "The list of open jobs has every job with status booked: the visit is not done yet. A job that went to a person is no longer on it."),
    ]},
    "ines": {"name": "Ines Duarte", "title": "IT", "role": "it-engineer", "suggested": ["Which events does the software get?"], "facts": [
        ("ines1", "There are three events. repair.reported has a report_id. job.completed has job_id, final_cost_pence and completed_at; it comes from the contractor's app, no tenant is involved. schedule.nightly has a date and comes at 02:00 UTC."),
        ("ines2", "Approvals go out with desk_request_approval. The decision comes back later as approval.decided with the approval_id and approved or declined."),
        ("ines3", "Every event can reach you twice, the approval decisions too. Do the work once. A report that is no longer new has been dealt with."),
        ("ines4", "The practice copy has reports RP-900 to RP-905, properties PR-900 to PR-904 and jobs JB-900 to JB-905. The live copy has others."),
        ("ines5", "The property system sometimes answers 503 for a minute. Try again. Every changing call takes an idempotency key. All times are UTC, and everything is test mode."),
    ]},
}

TRADE = {"type": "string", "enum": ["plumbing", "heating", "electrical", "general"], "description": "the trade of the contractor"}
PRIORITY = {"type": "string", "enum": ["urgent", "normal"]}
SERVICES = {
    "desk_get_report": tool("A tenant's repair report by id.", {"report_id": S}),
    "desk_reply": tool("Send the tenant a reply.", {"report_id": S, "text": S, **K}),
    "desk_set_status": tool("Set a report's status.", {"report_id": S, "status": {"type": "string", "enum": ["waiting", "with_person", "closed"]}, **K}),
    "desk_page_on_call": tool("Page the on-call person now, day or night.",
                              {"subject_id": {"type": "string", "description": "the id of the report or job it is about"},
                               "reason": {"type": "string", "enum": ["gas", "flooding", "electricity", "other"],
                                          "description": "the kind of danger; other when it is about anything else than these dangers"}, "summary": S, **K}),
    "desk_request_approval": tool("Ask for approval in a channel. amount in pence (GBP). Returns approval_id.",
                                  {"channel": S, "amount": I, "subject": {"type": "string", "description": "the id of the report or job it is about"}, "summary": S, **K}),
    "homes_get_property": tool("A property by reference, with its landlord and contract.", {"property_id": {"type": "string", "description": "e.g. PR-123"}}),
    "jobs_get_quote": tool("The contractor and his price for one visit to a property. quote_pence in pence, VAT included.", {"property_id": S, "trade": TRADE}),
    "jobs_get_job": tool("A job by id.", {"job_id": S}),
    "jobs_list_open": tool("Every open job (status booked, the visit is not done yet), of one property or of all.",
                           {"property_id": {"type": "string", "description": "leave out for all properties"}}, ("property_id",)),
    "jobs_book_visit": tool("Book a contractor's visit. This commits us to the price.",
                            {"report_id": S, "property_id": S, "trade": TRADE, "priority": PRIORITY, "contractor_id": S,
                             "price_pence": {"type": "integer", "description": "the agreed price in pence, VAT included"}, **K}),
    "jobs_chase": tool("Ask the contractor of an open job when he will come. Adds one to chases.", {"job_id": S, **K}),
    "jobs_set_status": tool("Set a job's status.", {"job_id": S, "status": {"type": "string", "enum": ["with_person", "disputed", "closed"]}, **K}),
    "billing_pay_contractor": tool("Pay the contractor of a job. amount in pence (GBP).", {"job_id": S, "amount": I, **K}),
    "billing_charge_landlord": tool("Charge the landlord for a job. amount in pence (GBP), the fee included.", {"job_id": S, "amount": I, **K}),
}
T0 = dt.datetime(2026, 12, 14, 9, 0, tzinfo=dt.timezone.utc)
CONTRACTORS = {"plumbing": ("CT-11", "Dales Plumbing", 9500), "heating": ("CT-12", "Warmline Heating", 13500),
               "electrical": ("CT-13", "Volt & Son", 11000), "general": ("CT-14", "Handy Hill", 8500)}  # id, name, usual price in pence


def at(hours):
    return (T0 + dt.timedelta(hours=hours)).isoformat().replace("+00:00", "Z")


def prop(pid, contract, own_limit=None, vulnerable=False):
    n = pid.split("-")[1]
    return pid, {"property_id": pid, "address": f"Flat {n}, Canal Street, Leeds", "vulnerable": vulnerable,
                 "landlord": {"landlord_id": f"LL-{n}", "contract": contract, "own_limit_pence": own_limit}}


def job(jid, pid, trade, quote, due_h, priority="normal", chases=0, recall_of=None, status="booked"):
    return jid, {"job_id": jid, "property_id": pid, "trade": trade, "priority": priority, "contractor_id": CONTRACTORS[trade][0], "quote_pence": quote,
                 "visit_due_at": at(due_h), "chases": chases, "recall_of": recall_of, "status": status}


def report(rid, hours, text):
    return rid, {"report_id": rid, "from": f"{rid.lower()}@example.test", "received_at": at(hours), "text": text, "status": "new"}


def practice():
    return {"properties": dict([prop("PR-900", "basic"), prop("PR-901", "plus", own_limit=20000), prop("PR-902", "full_care", vulnerable=True),
                                prop("PR-903", "let_only"), prop("PR-904", "basic")]),
            "quotes": {"PR-901": {"plumbing": 31000}, "PR-902": {"general": 64000}},  # other prices are the usual ones
            "reports": dict(report(r, 0, t) for r, t in {
                "RP-900": "The socket next to the fridge is dead. PR-900. Thank you", "RP-901": "leak under the bath, a bucket catches it for now. PR-901",
                "RP-902": "I can smell gas in the hallway!! PR-902", "RP-903": "something is broken please send someone",
                "RP-904": "a cupboard door fell off in PR-903", "RP-905": "Boiler is still out, no heating at all, PR-904"}.items()),
            "jobs": dict([job("JB-900", "PR-904", "heating", 13500, 20, priority="urgent"), job("JB-901", "PR-900", "plumbing", 9500, -30),
                          job("JB-902", "PR-901", "general", 18000, -60, chases=2), job("JB-903", "PR-902", "electrical", 11000, 5, recall_of="JB-880"),
                          job("JB-904", "PR-900", "general", 8500, -90, status="closed"), job("JB-905", "PR-901", "electrical", 12000, 8)])}


def service(st, db, live, name, a):
    def get(kind, k):
        if k not in db[kind]:
            raise No("not_found")
        return db[kind][k]
    if name == "desk_get_report":
        return copy.deepcopy(get("reports", a["report_id"]))
    if name == "homes_get_property":
        return copy.deepcopy(get("properties", a["property_id"]))
    if name == "jobs_get_job":
        return copy.deepcopy(get("jobs", a["job_id"]))
    if name == "jobs_list_open":
        rows = [j for j in db["jobs"].values() if j["status"] == "booked" and a.get("property_id") in (None, "", j["property_id"])]
        return {"as_of": st["clock"], "jobs": copy.deepcopy(rows)}
    if name == "desk_request_approval":
        return approval(st, live, a)
    if name == "desk_page_on_call":
        if a["subject_id"] not in db["reports"] and a["subject_id"] not in db["jobs"]:
            raise No("not_found")
        return {"page_id": f"pg_{next(st['seq'])}", "subject_id": a["subject_id"], "status": "sent"}
    if name.startswith("desk_"):
        r = get("reports", a["report_id"])
        if name == "desk_set_status":
            r["status"] = a["status"]
        return {"report_id": r["report_id"], "status": r["status"]}
    if name in ("jobs_get_quote", "jobs_book_visit"):
        pid = get("properties", a["property_id"])["property_id"]
        if a["trade"] not in CONTRACTORS:
            raise No("unknown_trade")
        cid, cname, usual = CONTRACTORS[a["trade"]]
        if name == "jobs_get_quote":
            return {"property_id": pid, "trade": a["trade"], "contractor_id": cid, "contractor_name": cname,
                    "quote_pence": db["quotes"].get(pid, {}).get(a["trade"], usual), "vat_included": True}
        if a["contractor_id"] != cid or a["price_pence"] <= 0 or a["priority"] not in ("urgent", "normal"):
            raise No("booking_not_allowed")
        due = dt.datetime.fromisoformat(st["clock"].replace("Z", "+00:00")) + dt.timedelta(hours=48 if a["priority"] == "urgent" else 240)
        get("reports", a["report_id"])
        jid, j = job(f"JB-{1000 + next(st['seq'])}", pid, a["trade"], a["price_pence"], (due - T0) / dt.timedelta(hours=1), a["priority"])
        db["jobs"][jid] = j
        return copy.deepcopy(j)
    j = get("jobs", a["job_id"])
    if name == "jobs_chase":
        if j["status"] != "booked":
            raise No("job_not_open")
        j["chases"] += 1
        return {"job_id": j["job_id"], "chases": j["chases"]}
    if name == "jobs_set_status":
        if j["status"] in ("closed", "disputed"):
            raise No("already_settled")
        j["status"] = a["status"]
        return {"job_id": j["job_id"], "status": j["status"]}
    if a["amount"] <= 0:
        raise No("amount_not_allowed")
    field = "paid_pence" if name == "billing_pay_contractor" else "charged_pence"
    j[field] = j.get(field, 0) + a["amount"]
    return {"payment_id" if field == "paid_pence" else "charge_id": f"{field[:2]}_{next(st['seq'])}", "job_id": j["job_id"], "amount": a["amount"], "status": "settled"}
