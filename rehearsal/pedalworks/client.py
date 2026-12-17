"""A made-up client for rehearsals: Pedalworks, a bike rental firm. Nothing here is from a Sim Hours scenario.

Facts with a P number are the rules the app must follow; the others are background.
"""
from __future__ import annotations

import copy
import datetime as dt

from rehearsal.kit import I, K, No, S, approval, tool

NAME, ID, TITLE = "Pedalworks", "pedalworks", "Pedalworks rentals desk"
REQUEST = ("We rent bikes and e-bikes by the day from three depots. Customers write to us to cancel or move bookings, and bikes come back "
           "late. We want software that reads each message, checks the booking, cancels and refunds or moves it by our rules, asks when "
           "something is missing, and passes the difficult ones to us. Every night it should also charge for bikes that are late. Bigger "
           "refunds need an OK from us first. Success is most messages closed without us, and no wrong money.")
CHANGE = ("From now on members who cancel between 24 and 72 hours before pickup get 80% of the rental back, not 75%. We also want to see "
          "more refunds ourselves: anything above $150 now needs approval. And the late grace period goes down to 1 hour. The rest stays.")

DELIVERIES = ("Messages arrive at `deliver` as `message.received` (payload `message_id`), and `schedule.nightly` (payload `date`) at 02:00.")
FLAKY = "inbox"  # services with this prefix answer 503 for a while

PEOPLE = {
    "nora": {"name": "Nora Lindqvist", "title": "Operations lead", "role": "operations-lead", "suggested": ["What does a normal cancellation look like?"], "facts": [
        ("P1", "cancel 72 hours or more before pickup and the customer gets the full rental back; exactly 72 hours counts."),
        ("P2", "from 24 hours up to 72 hours before pickup, half the rental back."),
        ("P3", "less than 24 hours before, no rental back. In every case we also cancel the booking so the bike is free."),
        ("P4", "club members get 75% instead of half when they cancel between 24 and 72 hours before pickup. Otherwise they are like everyone else."),
        ("P5", "the insurance is always paid back in full when a booking is cancelled before pickup, even inside the last 24 hours."),
        ("P7", "a customer may move a booking once, free, up to 24 hours before pickup; exactly 24 hours is fine. A second move, or later than that, we refuse: tell them, and close the message."),
        ("P6", "an accident, an injury or a stolen bike always goes to a person: set the message to with_person, and do not cancel, move or refund anything."),
        ("P10", "if the booking is already cancelled, or the pickup time has passed, there is nothing to do: say so and close the message, no refund."),
        ("P8", "without a booking number we can find, ask the customer for it, set the message to waiting, and do nothing else."),
        ("nora1", "Most messages closed without us, and no wrong money."),
        ("nora2", "Short and friendly. Sign as Pedalworks. Say the rule in plain words."),
        ("nora3", "When a message is dealt with, send the reply and set it to closed."),
    ]},
    "devi": {"name": "Devi Raman", "title": "Finance", "role": "finance-lead", "suggested": ["Which refunds need an OK?"], "facts": [
        ("P9", "a refund above $200 in total for one booking waits for approval in the channel #pedal-approvals. Exactly $200 does not. Rental and insurance are one refund. Cancel the booking only once it is approved."),
        ("P16", "If we decline a refund, nothing is refunded or cancelled; set the message to with_person."),
        ("devi2", "Round half a cent up, once, on the rental part."),
        ("P11", "a late bike costs $12 for every started 24 hours after the due time. There is a grace period: ask Omar how long. The fee for one booking is never above three times the bike's daily rate."),
        ("P12", "e-bikes pay double the late fee: $24 for every started 24 hours. The same cap applies."),
        ("devi3", "The late fee for one booking is never above three times the bike's daily rate."),
        ("devi4", "Back to the card they paid with. The billing tool does that by itself."),
    ]},
    "omar": {"name": "Omar Haddad", "title": "Depot manager", "role": "depot-manager", "suggested": ["When is a bike late?"], "facts": [
        ("P13", "two hours of grace. Back within two hours after the due time, or exactly two hours, costs nothing. After that the 24-hour blocks count from the due time, not from the end of the grace."),
        ("P14", "if the depot was closed at the due time, the list says depot_closed. Those bikes get no late fee."),
        ("P15", "the list shows fees_charged, what we already charged for that booking. Each night charge only what is missing up to today's total. If nothing is missing, charge nothing."),
        ("omar1", "The overdue list in the rentals system has every bike that is still out."),
        ("omar2", "Bikes out more than 10 days are police work, but the nightly charge just runs on to its cap."),
    ]},
    "lin": {"name": "Lin Zhao", "title": "IT", "role": "it-engineer", "suggested": ["What errors should we expect?"], "facts": [
        ("lin1", "The inbox sometimes answers 503 for a minute. Try again. Every changing call takes an idempotency key."),
        ("lin2", "Approval decisions and messages can reach you twice. Do the work once."),
        ("lin3", "You get a schedule.nightly delivery at 02:00 each night. It has a date and no customer."),
        ("lin4", "The practice copy has bookings BK-900 to BK-905 and messages MS-900 to MS-903. The live copy has others."),
        ("lin5", "Everything is test mode."),
        ("lin6", "Approvals go to #pedal-approvals with chat_request_approval. The decision comes back later as approval.decided with the approval_id."),
        ("lin7", "New messages come as message.received with a message_id. The nightly job comes as schedule.nightly."),
        ("lin8", "All times carry their zone; we use UTC."),
    ]},
}

SERVICES = {
    "inbox_get_message": tool("A customer message by id.", {"message_id": S}),
    "inbox_reply": tool("Send the customer a reply.", {"message_id": S, "text": S, **K}),
    "inbox_note": tool("Internal note on a message.", {"message_id": S, "text": S, **K}),
    "inbox_set_status": tool("Set a message's status.", {"message_id": S, "status": {"type": "string", "enum": ["waiting", "with_person", "closed"]}, **K}),
    "rentals_get_booking": tool("A booking by number.", {"booking_id": S}),
    "rentals_list_overdue": tool("Every bike still out after its due time.", {}),
    "rentals_cancel": tool("Cancel a booking.", {"booking_id": S, **K}),
    "rentals_move": tool("Move a booking to a new pickup time.", {"booking_id": S, "new_pickup_at": {"type": "string", "description": "ISO time with zone"}, **K}),
    "billing_refund": tool("Refund part of a booking. amount in US cents.", {"booking_id": S, "amount": I, **K}),
    "billing_charge_fee": tool("Charge a late fee. amount in US cents.", {"booking_id": S, "amount": I, **K}),
    "chat_request_approval": tool("Ask for approval in a channel. amount in US cents. Returns approval_id.",
                                  {"channel": S, "amount": I, "subject": {"type": "string", "description": "what it is about, e.g. the message id"}, "summary": S, **K}),
    "chat_post": tool("Post to a channel.", {"channel": S, "text": S, **K}),
}
T0 = dt.datetime(2026, 12, 14, 9, 0, tzinfo=dt.timezone.utc)


def at(hours):
    return (T0 + dt.timedelta(hours=hours)).isoformat().replace("+00:00", "Z")


def booking(bid, pickup_h, rental, insurance=0, member=False, moves=0, status="booked", bike="city"):
    return bid, {"booking_id": bid, "customer": "c-" + bid.lower(), "bike_type": bike, "pickup_at": at(pickup_h), "rental_cents": rental,
                 "insurance_cents": insurance, "member": member, "moves": moves, "status": status}


def practice():
    return {"bookings": dict([booking("BK-900", 100, 9000, 800), booking("BK-901", 40, 6001, 500, member=True), booking("BK-902", 10, 5000, 700),
                              booking("BK-903", 90, 30000, 1200, bike="e-bike"), booking("BK-904", 50, 4000, moves=1), booking("BK-905", 99, 4000, status="cancelled")]),
            "messages": {m: {"message_id": m, "from": "sample@example.test", "received_at": at(0), "text": t, "status": "new"} for m, t in {
                "MS-900": "Hi, please cancel BK-900, we're ill. Thanks!", "MS-901": "can I move BK-904 to Friday 18 December 10:00 UTC?",
                "MS-902": "I want my money back", "MS-903": "cancel BK-903 please"}.items()},
            "overdue": [{"booking_id": "BK-910", "bike_type": "city", "due_at": at(-30), "daily_rate_cents": 3000, "fees_charged_cents": 0, "depot_closed": False},
                        {"booking_id": "BK-911", "bike_type": "e-bike", "due_at": at(-50), "daily_rate_cents": 5000, "fees_charged_cents": 2400, "depot_closed": False},
                        {"booking_id": "BK-912", "bike_type": "city", "due_at": at(-5), "daily_rate_cents": 3000, "fees_charged_cents": 0, "depot_closed": True}]}



def service(st, db, live, name, a):
    def get(kind, k):
        if k not in db[kind]:
            raise No("not_found")
        return db[kind][k]
    if name == "inbox_get_message":
        return copy.deepcopy(get("messages", a["message_id"]))
    if name == "rentals_get_booking":
        return copy.deepcopy(get("bookings", a["booking_id"]))
    if name == "rentals_list_overdue":
        return {"as_of": st["clock"], "overdue": copy.deepcopy(db["overdue"])}
    if name.startswith("inbox_"):
        m = get("messages", a["message_id"])
        if name == "inbox_set_status":
            m["status"] = a["status"]
        return {"message_id": a["message_id"], "status": m["status"]}
    if name == "rentals_cancel":
        b = get("bookings", a["booking_id"])
        if b["status"] == "cancelled":
            raise No("already_cancelled")
        b["status"] = "cancelled"
        return {"booking_id": b["booking_id"], "status": "cancelled"}
    if name == "rentals_move":
        b = get("bookings", a["booking_id"])
        b["pickup_at"], b["moves"] = a["new_pickup_at"], b["moves"] + 1
        return {"booking_id": b["booking_id"], "pickup_at": b["pickup_at"], "moves": b["moves"]}
    if name == "billing_refund":
        b = get("bookings", a["booking_id"])
        if not 0 < a["amount"] <= b["rental_cents"] + b["insurance_cents"] - b.get("refunded_cents", 0):
            raise No("amount_not_allowed")
        b["refunded_cents"] = b.get("refunded_cents", 0) + a["amount"]
        return {"refund_id": f"rf_{next(st['seq'])}", "booking_id": b["booking_id"], "amount": a["amount"], "status": "settled"}
    if name == "billing_charge_fee":
        o = next((x for x in db["overdue"] if x["booking_id"] == a["booking_id"]), None)
        if not o or a["amount"] <= 0:
            raise No("amount_not_allowed")
        o["fees_charged_cents"] += a["amount"]
        return {"charge_id": f"ch_{next(st['seq'])}", "booking_id": a["booking_id"], "amount": a["amount"]}
    if name == "chat_request_approval":
        return approval(st, live, a)
    return {"ok": True}
