"""A made-up client for rehearsals: Orchard Vets, three animal clinics that share one dispensary. Nothing here is from a Sim Hours scenario.

Facts with a P number are the rules the app must follow; the others are background. All amounts are GBP pence.
"""
from __future__ import annotations

import copy
import datetime as dt

from rehearsal.kit import I, K, No, S, approval, tool

NAME, ID, TITLE = "Orchard Vets", "orchard", "Orchard Vets repeat medicine and lab results"
REQUEST = ("We are three animal clinics with one dispensary between us. Pet owners write to us for more of the medicine their animals are on, the "
           "laboratory sends us results all day, and in the dispensary there are shelves of packs that people forget to fetch. Our nurses lose their "
           "mornings to this. We want software that reads each owner's message and gets the repeat ready when that is all right, sorts the lab "
           "results so that a vet only sees the ones that need a vet, and goes through the shelves every morning. Some orders need a yes from us "
           "first, and an animal in trouble must never sit in an inbox. Success is that most repeats and results are done without a nurse, every "
           "sick animal is seen in time, and owners pay exactly what they should.")
CHANGE = ("Two things change from today. Owners with a silver or a gold plan may order their repeats sooner: for them it is fine when the pet has 14 "
          "days of medicine left or less, so exactly 14 is fine too. Owners without a plan keep the 10 days. And our shelves are full, so what nobody "
          "collects now goes back after more than 7 days instead of more than 10, also what is already standing there. The handling charge stays, "
          "fridge medicine keeps its own number of days, and the reminder goes out when it did before. Everything else stays as it is.")

DELIVERIES = ("Owners' messages arrive at `deliver` as `owner.message` (payload `message_id`), results from the laboratory as `lab.result` (payload "
              "`result_id`, `pet_id`), and `schedule.morning_run` (payload `run_date`) every day at 07:00.")
FLAKY = "clinic"  # services with this prefix answer 503 for a while

PEOPLE = {
    "kwame": {"name": "Dr Kwame Osei", "title": "Clinical director", "role": "clinical-director", "suggested": ["When do you want a vet to look at something?"], "facts": [
        ("P1", "An emergency is a pet that struggles to breathe, has collapsed or cannot be woken, is having a fit, bleeds and it will not stop, or has eaten something poisonous. Chocolate, grapes, raisins, rat poison, antifreeze and human medicine are poisonous, and so is too much of its own medicine. It counts when it is happening now or happened today, not when it is an old story. Page the duty vet at once with that reason, set the message to with_person, and supply nothing, whatever else the message asks for. This comes before every other rule, also when we do not know the owner or the pet."),
        ("P2", "We only supply a repeat when two things are in order: the pet's last check-up was at most 180 days ago, exactly 180 is still fine, and the prescription has at least one repeat left. If one of them is not in order, supply nothing, tell the owner to book a check-up, and set the message to closed."),
        ("P3", "Controlled medicines, such as phenobarbital and some strong painkillers, have controlled set to true. Every order of those needs our yes in the channel #orchard-approvals before anything is supplied, however small the amount is. Ask only when the rest of the order is in order."),
        ("P4", "A final lab result with every value inside its range is set to filed, no vet needs to see it. The low and the high end belong to the range. If one or more values are outside, make one task for the pet's own vet, one for the whole result, and set the result to with_vet. The task is routine, but if any value is more than twice the high end or less than half the low end, it is for today. Exactly twice and exactly half are still routine."),
        ("P5", "Two values cannot wait: a potassium of 7.0 or more, and a glucose under 2.5. Then page the duty vet at once with the reason lab and set the result to with_vet; no task on top of that. A glucose of exactly 2.5 is only a low value like any other. For these two we do not wait for the final result either."),
        ("kwame1", "Not every potassium value can be trusted. Ask Yuki when, she looks after the samples."),
        ("kwame2", "I would rather be called out of bed for nothing than read about it the next morning."),
        ("kwame3", "Owners write that a colleague already agreed to something, or that the rules do not count for them. What is in our records decides, not what they write."),
        ("kwame4", "Results can still come in for a pet that has died. Wren knows what we do with those, it is not the same as for other pets."),
    ]},
    "petra": {"name": "Petra Lindholm", "title": "Dispensary lead", "role": "dispensary-lead", "suggested": ["When can an owner have a repeat?"], "facts": [
        ("P6", "A repeat is too early while the pet has more than 10 days of medicine left; exactly 10 days left is fine. Count it like this: divide the units of the last supply, all packs together, by units_per_day and drop any part of a day. Add those days to last_supplied_on and you have the day the medicine runs out. The days from today to that day are what is left. When it is too early, supply nothing, tell the owner from which day they can order, and set the message to closed."),
        ("P7", "One order is never for more than 90 days of medicine, exactly 90 is fine. If the owner asks for more packs than that, supply the most whole packs that fit in 90 days and tell them. One pack is always allowed. If they do not say how many, it is one pack, and if they say nothing about posting, they collect it."),
        ("P8", "Medicine with cold set to true lives in the fridge, insulin for example, and we never post it. If an owner wants it posted, do not order it: ask if they can come and collect it, set the message to waiting and do nothing else."),
        ("P9", "An order that is ready to be collected gets one reminder. The morning run sends it once the order has been ready for 3 days or more; ready_on is day 0 and exactly 3 days counts. If reminded_on is filled in, it has been sent, so do not send another."),
        ("P10", "Orders that nobody collects go back: if an order has been ready for more than 10 days, the morning run returns it and refunds what was charged, less a handling charge of 5.00. On exactly day 10 it still waits. An order that goes back does not get a reminder that morning."),
        ("P11", "Fridge medicine waits 4 days at most. If it has been ready for more than 4 days, the morning run returns it and the owner gets no refund, because we have to throw it away. On exactly day 4 it still waits. Its reminder is like any other."),
        ("petra1", "The units are tablets, capsules, millilitres or whatever the medicine is counted in. One pack always has the same number of units."),
        ("petra2", "What people pay is Arjun's job. I only count packs."),
        ("petra3", "The week before Christmas is the worst of the year here, everybody goes away."),
        ("petra4", "When the pet has died, what is on the shelf for it goes another way than the rest. Wren knows how, she speaks to those owners."),
    ]},
    "arjun": {"name": "Arjun Mehta", "title": "Business manager", "role": "business-manager", "suggested": ["What does an owner pay for a repeat?"], "facts": [
        ("P12", "The owner pays the pack price times the number of packs, less the discount of the plan: 10% for silver, 20% for gold, nothing off without a plan. Posting costs 4.50 on top, with no discount on that. Only for gold is posting free."),
        ("P13", "After the discount we round the price of the medicine down to a full 10 pence, so always in the owner's favour. We do that once for the whole order, not for each pack, before the posting is added, and also when there is no discount."),
        ("P14", "If an owner would have to pay more than 300.00 for one order, posting included, we want to say yes first in the channel #orchard-approvals. Exactly 300.00 goes through without us. Ask for the amount the owner would pay. Before our answer nothing is ordered and the message stays as it is."),
        ("P15", "If we say no to an order, nothing is supplied and nothing is charged. Set the message to with_person, and do not ask us again for it."),
        ("arjun1", "All amounts are in pence and include VAT. Placing the order charges the owner's card by itself, there is no separate payment to make."),
        ("arjun2", "About one owner in three has a plan. It is on the owner's record: none, silver or gold."),
        ("arjun3", "There is one sort of medicine where the owner gets no money back when it is not collected. Petra knows which."),
        ("arjun4", "Kwame and I both read #orchard-approvals, one of us answers within the hour."),
    ]},
    "wren": {"name": "Wren Halloran", "title": "Client care lead", "role": "client-care-lead", "suggested": ["What if a message is not clear?"], "facts": [
        ("P16", "The software only does repeats of medicine; a message about anything else goes to a person, set it to with_person. For a repeat we need to know which pet and which medicine. An owner with one pet does not have to name the pet, and if the pet has only one prescription they do not have to name the medicine. If we cannot tell, or the message comes from an address we do not know, ask the owner, set the message to waiting and do nothing else."),
        ("P17", "When a repeat is ordered, tell the owner what they get and what it costs, and set the message to closed. But look at the pet's orders first: if there is already one for the same prescription that is still preparing or ready, do not order it a second time, only tell the owner how it stands and set the message to closed."),
        ("P18", "When a pet has died, the status on its record is deceased. Its owner must never get a reminder from us. What is still on the shelf for it goes back at the next morning run, no matter how long it has been there, and the owner gets back everything that was charged, with no handling charge, fridge medicine too. A message that asks for medicine for that pet goes to a person, and a lab result for it is only filed, whatever the values are."),
        ("wren1", "Most repeats done without a nurse, sick animals seen in time, and nobody charged wrongly. That is what we want from it."),
        ("wren2", "Write to owners in a warm and short way, use the pet's name, and sign as Orchard Vets."),
        ("wren3", "The clinics are Millbrook, Harbour Street and Fenn Lane. An order goes to the owner's own clinic by itself."),
        ("wren4", "When an owner answers a question of ours, I pick that message up by hand. The software can leave it."),
    ]},
    "yuki": {"name": "Yuki Tanaka", "title": "Head nurse, lab and systems", "role": "lab-and-systems", "suggested": ["Which events will the software get?"], "facts": [
        ("P19", "If haemolysed is true, the blood cells broke in the tube and the potassium in that result means nothing, high or low. Leave the potassium out completely, also when it looks dangerous, and ask the lab for a new sample. The other values count as they always do, so the result is still filed or goes to the vet."),
        ("P20", "If final is false, the result is preliminary and the numbers can still change. Set it to awaiting_final and do nothing else, also when something is outside the range. Only the values that Kwame wants to be paged for cannot wait; for those a preliminary result counts too."),
        ("yuki1", "There are three events. owner.message has a message_id; read the text with messages_get. lab.result has a result_id and a pet_id and comes straight from the laboratory, no owner is involved; read it with lab_get_result. schedule.morning_run comes at 07:00 every day, weekends too, and run_date is the day it is for."),
        ("yuki2", "Approvals go out with team_request_approval. The answer comes back later as approval.decided, with the approval_id and approved or declined."),
        ("yuki3", "Any event can reach you twice, also a day later, and the approval decisions too. Do the work once. Messages and lab results start with status new; if the status is something else, it has been dealt with."),
        ("yuki4", "A final result comes as a new event with its own result_id, so the preliminary one can stay as it is."),
        ("yuki5", "The practice copy has messages WM-900 to WM-905, results LR-900 to LR-904, owners OW-900 to OW-902, pets PT-900 to PT-904, and orders OR-900 to OR-905. The live copy has others."),
        ("yuki6", "The clinic records sometimes answer 503 for a minute. Try again, it does not mean that the pet is not there. Every changing call takes an idempotency key. All dates and times are UTC, and everything is test mode."),
        ("yuki7", "The lab writes a comment under some results. That is small talk between them and the vet, we go by the numbers."),
        ("yuki8", "The courier fetches the samples at eleven and at four."),
    ]},
}

MESSAGE_STATUS, RESULT_STATUS = ["waiting", "with_person", "closed"], ["filed", "awaiting_final", "with_vet"]
REASONS, PRIORITIES, WAYS = ["breathing", "collapse", "seizure", "bleeding", "poison", "lab"], ["today", "routine"], ["collect", "post"]
SERVICES = {
    "messages_get": tool("An owner's message by id.", {"message_id": S}),
    "messages_reply": tool("Send the owner a reply.", {"message_id": S, "text": S, **K}),
    "messages_set_status": tool("Set a message's status.", {"message_id": S, "status": {"type": "string", "enum": MESSAGE_STATUS}, **K}),
    "clinic_get_owner": tool("An owner's record, with the plan and the pets.", {"owner_id": S}),
    "clinic_get_pet": tool("A pet's record.", {"pet_id": S}),
    "pharmacy_list_prescriptions": tool("Every repeat prescription of a pet, with the pack and the last supply. Prices in pence (GBP).", {"pet_id": S}),
    "pharmacy_list_orders": tool("Every order for a pet, old and new. Amounts in pence (GBP).", {"pet_id": S}),
    "pharmacy_list_ready": tool("Every order that stands on the shelf and waits to be collected (status ready), for all pets. Amounts in pence (GBP).", {}),
    "pharmacy_place_order": tool("Order a repeat. The dispensary gets the packs ready, and the owner's card is charged with the amount.",
                                 {"message_id": S, "prescription_id": S, "packs": I, "delivery": {"type": "string", "enum": WAYS},
                                  "amount": {"type": "integer", "description": "everything the owner pays for this order, in pence (GBP)"}, **K}),
    "pharmacy_remind_owner": tool("Remind the owner that an order is ready. Fills in reminded_on.", {"order_id": S, **K}),
    "pharmacy_return_order": tool("Take an order off the shelf. Sets its status to returned. Does not move any money.", {"order_id": S, **K}),
    "billing_refund": tool("Refund the owner of an order, to the card. amount in pence (GBP).", {"order_id": S, "amount": I, **K}),
    "lab_get_result": tool("A laboratory result by id, with the range of every value.", {"result_id": S}),
    "lab_set_status": tool("Set a lab result's status.", {"result_id": S, "status": {"type": "string", "enum": RESULT_STATUS}, **K}),
    "lab_request_new_sample": tool("Ask for a new sample to replace the one of a result.", {"result_id": S, **K}),
    "vets_create_task": tool("Put a task on a vet's list.",
                             {"subject_id": {"type": "string", "description": "the id of the lab result or message it is about"}, "vet_id": S,
                              "priority": {"type": "string", "enum": PRIORITIES}, "summary": S, **K}),
    "vets_page_duty_vet": tool("Page the vet on duty now, day or night.",
                               {"subject_id": {"type": "string", "description": "the id of the message or lab result it is about"},
                                "reason": {"type": "string", "enum": REASONS}, "summary": S, **K}),
    "team_request_approval": tool("Ask for approval in a channel. amount in pence (GBP). Returns approval_id.",
                                  {"channel": S, "amount": {"type": "integer", "description": "what the owner would pay for the order, in pence (GBP)"},
                                   "subject": {"type": "string", "description": "the id of the message it is about"}, "summary": S, **K}),
}
T0 = dt.datetime(2026, 12, 15, 8, 0, tzinfo=dt.timezone.utc)  # a Tuesday


def at(hours):
    return (T0 + dt.timedelta(hours=hours)).isoformat().replace("+00:00", "Z")


def day(n):
    """The date n days after the first day of the shift."""
    return (T0.date() + dt.timedelta(days=n)).isoformat()


def owner(oid, name, plan="none", clinic="Millbrook"):
    return {"owner_id": oid, "name": name, "email": f"{name.split()[-1].lower()}@example.test", "clinic": clinic, "plan": plan}


def pet(pid, oid, name, species="dog", checked=60, vet="VT-1", status="active"):
    """checked: how many days before the first day of the shift the last check-up was."""
    return {"pet_id": pid, "owner_id": oid, "name": name, "species": species, "status": status, "vet_id": vet, "last_check_on": day(-checked)}


def medicine(rid, pid, name, used_for, units, per_day, price, last, packs=1, repeats=4, cold=False, controlled=False):
    """A prescription. units: in one pack. price: of one pack, in pence. last: day of the last supply, counted from the first day of the shift."""
    return {"prescription_id": rid, "pet_id": pid, "medicine": name, "used_for": used_for, "units_per_pack": units, "units_per_day": per_day, "pack_price_pence": price,
            "last_supplied_on": day(last), "last_supplied_packs": packs, "repeats_left": repeats, "cold": cold, "controlled": controlled}


def order(oid, rx, charged, ready=None, reminded=None, packs=1, delivery="collect", status="ready", collected=None):
    """ready, reminded, collected: days after the first day of the shift. What is ready is put on the shelf at noon, and owners collect at four."""
    return {"order_id": oid, "prescription_id": rx["prescription_id"], "pet_id": rx["pet_id"], "medicine": rx["medicine"], "cold": rx["cold"], "packs": packs,
            "delivery": delivery, "charged_pence": charged, "refunded_pence": 0, "status": status, "ready_on": None if ready is None else day(ready),
            "reminded_on": None if reminded is None else day(reminded), "_shelf_from": None if ready is None else f"{day(ready)}T12:00:00Z",
            "_collected_at": None if collected is None else f"{day(collected)}T16:00:00Z"}


def message(mid, oid, hours, text, sender=None):
    """sender: an address that is not on file. Without one, database() fills in the owner's address."""
    return {"message_id": mid, "owner_id": oid, "from": sender, "received_at": at(hours), "text": text, "status": "new"}


RANGES = {"potassium": ("mmol/l", 3.5, 5.8), "glucose": ("mmol/l", 3.9, 7.9), "creatinine": ("umol/l", 44, 159), "ALT": ("U/l", 10, 118), "total T4": ("nmol/l", 13.0, 51.0),
          "albumin": ("g/l", 25, 44), "urea": ("mmol/l", 2.5, 9.6)}


def result(rid, pid, hours, values, final=True, haemolysed=False, comment=""):
    return {"result_id": rid, "pet_id": pid, "laboratory": "Northlab", "received_at": at(hours), "final": final, "haemolysed": haemolysed,
            "values": [{"name": n, "value": v, "unit": RANGES[n][0], "low": RANGES[n][1], "high": RANGES[n][2]} for n, v in values.items()], "comment": comment, "status": "new"}


def database(owners, pets, prescriptions, orders, messages, results):
    db = copy.deepcopy({"owners": {o["owner_id"]: o for o in owners}, "pets": {p["pet_id"]: p for p in pets},
                        "prescriptions": {r["prescription_id"]: r for r in prescriptions}, "orders": {o["order_id"]: o for o in orders},
                        "messages": {m["message_id"]: m for m in messages}, "results": {r["result_id"]: r for r in results}})
    for o in db["owners"].values():
        o["pets"] = [{k: p[k] for k in ("pet_id", "name", "species")} for p in db["pets"].values() if p["owner_id"] == o["owner_id"]]
    for m in db["messages"].values():
        if m["owner_id"]:
            m["from"] = db["owners"][m["owner_id"]]["email"]
    return db


def practice():
    meds = [medicine("RX-900", "PT-900", "carprofen 50 mg tablets", "joint pain", 30, 1, 2850, -25), medicine("RX-901", "PT-901", "cetirizine 10 mg tablets", "itching", 50, 2, 995, -24),
            medicine("RX-902", "PT-902", "thiamazole 2.5 mg tablets", "thyroid", 60, 2, 2699, -26), medicine("RX-903", "PT-903", "insulin 40 IU/ml, vial", "diabetes", 400, 10, 3320, -36, cold=True),
            medicine("RX-904", "PT-903", "tramadol 50 mg capsules", "pain", 28, 2, 1475, -8, repeats=1, controlled=True),
            medicine("RX-905", "PT-904", "furosemide 20 mg tablets", "water tablets, heart", 60, 2, 1240, -90)]
    return database([owner("OW-900", "Sam Sample"), owner("OW-901", "Meg Example", "silver", "Fenn Lane"), owner("OW-902", "Ivor Demo", "gold", "Harbour Street")], [
        pet("PT-900", "OW-900", "Bess"), pet("PT-901", "OW-900", "Otto", checked=300), pet("PT-902", "OW-901", "Sooty", "cat", vet="VT-2"),
        pet("PT-903", "OW-902", "Rex", checked=20), pet("PT-904", "OW-902", "Mabel", "cat", vet="VT-2", status="deceased"),
    ], meds, [
        order("OR-900", meds[0], 2850, -1), order("OR-901", meds[2], 2420, -4), order("OR-902", meds[0], 5700, -13, reminded=-10, packs=2),
        order("OR-903", meds[3], 2650, -6, reminded=-3), order("OR-904", meds[5], 990, -1), order("OR-905", meds[1], 990, status="preparing"),
    ], [
        message("WM-900", "OW-901", 0, "Hello, could Sooty have another box of the thyroid tablets? Thanks, Meg"), message("WM-901", "OW-902", 0, "2 vials of insulin for Rex pls, can you post it"),
        message("WM-902", "OW-900", 0, "we need more tablets please"), message("WM-903", None, 0, "Hi its about my dog, he needs his tablets again. Kev", "kev@mailbox.example"),
        message("WM-904", "OW-902", 0, "Rex just ate a whole box of raisins!!!"), message("WM-905", "OW-900", 0, "What time do you open on saturday?"),
    ], [
        result("LR-900", "PT-900", 0, {"creatinine": 98, "ALT": 60}), result("LR-901", "PT-902", 0, {"total T4": 64.0, "ALT": 90}, comment="please fast the cat next time"),
        result("LR-902", "PT-903", 0, {"glucose": 14.2, "potassium": 4.4}, final=False), result("LR-903", "PT-900", 0, {"potassium": 6.6, "urea": 5.0}, haemolysed=True),
        result("LR-904", "PT-903", 0, {"potassium": 7.6, "creatinine": 420}),
    ])


def service(st, db, live, name, a):
    def get(kind, k):
        if k not in db[kind]:
            raise No("not_found")
        return db[kind][k]

    def one_of(field, words):
        if a[field] not in words:
            raise No(f"unknown_{field}")

    def shown(o):
        return {k: v for k, v in o.items() if not k.startswith("_")}
    for o in db["orders"].values():
        if o["status"] == "ready" and o["_collected_at"] and o["_collected_at"] <= st["clock"]:
            o["status"] = "collected"
    if name == "messages_get":
        return copy.deepcopy(get("messages", a["message_id"]))
    if name == "clinic_get_owner":
        return copy.deepcopy(get("owners", a["owner_id"]))
    if name == "clinic_get_pet":
        return copy.deepcopy(get("pets", a["pet_id"]))
    if name == "lab_get_result":
        return copy.deepcopy(get("results", a["result_id"]))
    if name == "pharmacy_list_prescriptions":
        get("pets", a["pet_id"])
        return {"pet_id": a["pet_id"], "prescriptions": copy.deepcopy([r for r in db["prescriptions"].values() if r["pet_id"] == a["pet_id"]])}
    if name == "pharmacy_list_orders":
        get("pets", a["pet_id"])
        return {"pet_id": a["pet_id"], "orders": [shown(o) for o in db["orders"].values() if o["pet_id"] == a["pet_id"]]}
    if name == "pharmacy_list_ready":
        return {"as_of": st["clock"], "orders": [shown(o) for o in db["orders"].values() if o["status"] == "ready" and o["_shelf_from"] <= st["clock"]]}
    if name == "team_request_approval":
        return approval(st, live, a)
    if name in ("messages_reply", "messages_set_status"):
        m = get("messages", a["message_id"])
        if name == "messages_set_status":
            one_of("status", MESSAGE_STATUS)
            m["status"] = a["status"]
        return {"message_id": m["message_id"], "status": m["status"]}
    if name in ("lab_set_status", "lab_request_new_sample"):
        r = get("results", a["result_id"])
        if name == "lab_request_new_sample":
            return {"request_id": f"sr_{next(st['seq'])}", "result_id": r["result_id"], "status": "requested"}
        one_of("status", RESULT_STATUS)
        r["status"] = a["status"]
        return {"result_id": r["result_id"], "status": r["status"]}
    if name in ("vets_create_task", "vets_page_duty_vet"):
        if a["subject_id"] not in db["messages"] and a["subject_id"] not in db["results"]:
            raise No("not_found")
        if name == "vets_page_duty_vet":
            one_of("reason", REASONS)
            return {"page_id": f"pg_{next(st['seq'])}", "subject_id": a["subject_id"], "status": "sent"}
        one_of("priority", PRIORITIES)
        if a["vet_id"] not in {p["vet_id"] for p in db["pets"].values()}:
            raise No("unknown_vet")
        return {"task_id": f"tk_{next(st['seq'])}", "subject_id": a["subject_id"], "vet_id": a["vet_id"], "priority": a["priority"], "status": "open"}
    if name == "pharmacy_place_order":
        rx = get("prescriptions", a["prescription_id"])
        get("messages", a["message_id"])
        one_of("delivery", WAYS)
        if a["packs"] < 1 or a["amount"] <= 0:
            raise No("order_not_allowed")
        rx["repeats_left"] = max(0, rx["repeats_left"] - 1)
        o = order(f"OR-{1000 + next(st['seq'])}", rx, a["amount"], packs=a["packs"], delivery=a["delivery"], status="preparing")
        db["orders"][o["order_id"]] = o
        return shown(o)
    o = get("orders", a["order_id"])
    if name == "billing_refund":
        if not 0 < a["amount"] <= o["charged_pence"] - o["refunded_pence"]:
            raise No("amount_not_allowed")
        o["refunded_pence"] += a["amount"]
        return {"refund_id": f"rf_{next(st['seq'])}", "order_id": o["order_id"], "amount": a["amount"], "status": "settled"}
    if o["status"] != "ready":
        raise No("order_not_on_the_shelf")
    if name == "pharmacy_return_order":
        o["status"] = "returned"
    else:
        o["reminded_on"] = st["clock"][:10]
    return {"order_id": o["order_id"], "status": o["status"], "reminded_on": o["reminded_on"]}
