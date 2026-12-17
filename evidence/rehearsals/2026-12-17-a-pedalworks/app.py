"""Pedalworks back office.

Handles customer messages (cancel or move a booking), refund approvals and the
nightly late-fee run. Money is integer US cents, times are timezone aware, and
every change carries a stable key built from the record it acts on.
"""

import datetime
import re

# --------------------------------------------------------------------------
# limits and rates (rule id in the comment)
# --------------------------------------------------------------------------
APPROVAL_THRESHOLD_CENTS = 15000            # P9  - a refund above this waits for approval
APPROVAL_CHANNEL = "#pedal-approvals"       # P9
FULL_REFUND_HOURS = 72                      # P1
MID_REFUND_HOURS = 24                       # P2, P4
PCT_FULL = 100                              # P1
PCT_MEMBER = 80                             # P4
PCT_NON_MEMBER = 50                         # P2
PCT_LATE = 0                                # P3
GRACE_PERIOD = datetime.timedelta(hours=1)  # P13
FEE_BLOCK = datetime.timedelta(hours=24)    # P11, P13
FEE_CITY_CENTS = 1200                       # P11
FEE_EBIKE_CENTS = 2400                      # P12
FEE_CAP_MULTIPLIER = 3                      # P11, P12
MOVE_LIMIT = 1                              # P7  - one free move per booking
MOVE_CUTOFF = datetime.timedelta(hours=24)  # P7
NIGHTLY_HOUR = 2                            # M9
POLICE_DAYS = 10                            # P27 - police work, fees still run to the cap

BOOKING_RE = re.compile(r"BK-[A-Za-z0-9]+")
ISO_RE = re.compile(
    r"\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2})?(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?"
)
INCIDENT_WORDS = ("accident", "injur", "hurt", "crash", "collision",
                  "stolen", "theft", "police")
CANCEL_WORDS = ("cancel",)
MOVE_WORDS = ("move", "change", "reschedule", "rebook")

# One read per message text: facts only, never decisions or amounts.
FACT_FIELDS = {
    "booking_id": "The booking reference written in the message, in the form BK- "
                  "followed by letters or digits. null if the message contains no "
                  "booking reference.",
    "mentions_incident": "true if the message mentions an accident, an injury, being "
                         "hurt, a crash, a collision, a stolen bike, a theft or the "
                         "police; false otherwise.",
    "asks_cancel": "true if the message asks to cancel the booking; false otherwise.",
    "asks_move": "true if the message asks to move, change, reschedule or rebook the "
                 "booking; false otherwise.",
    "new_pickup_at": "The new pickup date and time the customer asks for, copied "
                     "exactly as it is written in the message; null if the message "
                     "gives no new pickup time.",
}


# --------------------------------------------------------------------------
# entry point
# --------------------------------------------------------------------------
def handle(event, ctx) -> dict:
    kind = (event or {}).get("kind")
    if kind == "message.received":
        return _on_message(event, ctx)
    if kind == "approval.decided":
        return _on_approval(event, ctx)
    if kind == "schedule.nightly":
        return _on_nightly(event, ctx)
    return {"status": "rejected", "summary": f"Unknown event kind {kind!r}."}


# --------------------------------------------------------------------------
# small helpers
# --------------------------------------------------------------------------
def _int(value, default=0):
    if isinstance(value, bool):
        return default
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        try:
            return int(value.strip())
        except ValueError:
            return default
    return default


def _as_bool(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        low = value.strip().lower()
        if low in ("true", "yes"):
            return True
        if low in ("false", "no"):
            return False
    return None


def _money(cents):
    value = int(cents)
    sign = "-" if value < 0 else ""
    value = abs(value)
    return f"{sign}${value // 100}.{value % 100:02d}"


def _parse_dt(value):
    """Parse an ISO timestamp with its zone; a naive value is read as UTC."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text[-1] in ("Z", "z"):
        text = text[:-1] + "+00:00"
    try:
        moment = datetime.datetime.fromisoformat(text)
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=datetime.timezone.utc)
    return moment


def _event_now(ctx, event):
    now = getattr(ctx, "now", None)
    if not isinstance(now, datetime.datetime):
        now = _parse_dt((event or {}).get("virtual_now"))
    if isinstance(now, datetime.datetime) and now.tzinfo is None:
        now = now.replace(tzinfo=datetime.timezone.utc)
    return now


def _rental_refund(rental_cents, pct):
    """M7 / P34: rental_cents * pct / 100, half a cent rounded up, once."""
    whole, rest = divmod(int(rental_cents) * int(pct), 100)
    if rest * 2 >= 100:
        whole += 1
    return whole


def _blocks_due(late):
    """P13: started 24h blocks, counted from the due time."""
    if late <= datetime.timedelta(0):
        return 0
    whole, rest = divmod(late, FEE_BLOCK)
    return whole + (1 if rest else 0)


def _best_effort(ctx, tool, key=None, **args):
    """Messages, notes and status changes: best effort, never fatal."""
    try:
        return ctx.call(tool, key=key, **args)
    except ctx.ToolRefused:
        return None


def _reply(ctx, message_id, slug, text):
    _best_effort(ctx, "inbox_reply",
                 key=f"inbox_reply:{message_id}:{slug}",
                 message_id=message_id, text=text)


def _note(ctx, message_id, slug, text):
    _best_effort(ctx, "inbox_note",
                 key=f"inbox_note:{message_id}:{slug}",
                 message_id=message_id, text=text)


def _set_status(ctx, message_id, status):
    _best_effort(ctx, "inbox_set_status",
                 key=f"inbox_set_status:{message_id}:{status}",
                 message_id=message_id, status=status)


def _get_message(ctx, message_id):
    try:
        message = ctx.call("inbox_get_message", message_id=message_id)
    except ctx.ToolRefused:
        return None
    return message if isinstance(message, dict) else None


def _get_booking(ctx, booking_id):
    try:
        booking = ctx.call("rentals_get_booking", booking_id=booking_id)
    except ctx.ToolRefused:
        return None
    return booking if isinstance(booking, dict) else None


def _read_facts(text):
    if not text.strip():
        return {}
    facts = ctx_read(text)
    return facts if isinstance(facts, dict) else {}


def ctx_read(text):
    # kept as a seam so the read is made once per text
    return _READER(text)


_READER = None  # replaced by the module level reader below


# --------------------------------------------------------------------------
# reading the message text
# --------------------------------------------------------------------------
def _mentions_incident(text, facts):
    flag = _as_bool(facts.get("mentions_incident"))
    low = text.lower()
    keyword = any(word in low for word in INCIDENT_WORDS)  # M1
    return bool(flag) or keyword


def _booking_id(text, facts):
    upper = text.upper()
    value = facts.get("booking_id")
    if isinstance(value, str) and value.strip():
        candidate = value.strip().upper()
        if BOOKING_RE.fullmatch(candidate) and candidate in upper:
            return candidate
    match = BOOKING_RE.search(text)
    if match:
        return match.group(0).upper()
    return None


def _intent(text, facts):
    cancels = _as_bool(facts.get("asks_cancel"))
    moves = _as_bool(facts.get("asks_move"))
    low = text.lower()
    if cancels is None:
        cancels = any(word in low for word in CANCEL_WORDS)      # M2
    if moves is None:
        moves = any(word in low for word in MOVE_WORDS)          # M2
    if cancels and moves:
        return "ambiguous"
    if cancels:
        return "cancel"
    if moves:
        return "move"
    return "ambiguous"


def _new_pickup(text, facts):
    value = facts.get("new_pickup_at")
    if isinstance(value, str) and value.strip():
        moment = _parse_dt(value.strip())
        if moment is None:
            found = ISO_RE.search(value)
            moment = _parse_dt(found.group(0)) if found else None
        if moment is not None:
            return moment
    found = ISO_RE.search(text)
    if found:
        return _parse_dt(found.group(0))
    return None


# --------------------------------------------------------------------------
# message.received
# --------------------------------------------------------------------------
def _on_message(event, ctx):
    payload = event.get("payload") or {}
    message_id = payload.get("message_id")
    if not message_id:
        return {"status": "handled", "summary": "The event carries no message id."}

    message = _get_message(ctx, message_id)
    if message is None:
        return {"status": "handled", "summary": "That message is not in the inbox."}
    if message.get("status") != "new":
        return {"status": "handled", "summary": "The message is already handled."}

    text = message.get("text") or ""
    facts = _read_facts(text)
    now = _event_now(ctx, event)
    if now is None:
        return {"status": "handled", "summary": "The event has no usable time."}

    # P6 first: an incident always goes to a person, nothing is moved.
    if _mentions_incident(text, facts):
        _hand_to_person(ctx, message_id,
                        "P6/M1: the message mentions an accident, an injury or a stolen bike.")
        return {"status": "handled", "summary": "An incident is mentioned, so a person took over (P6)."}

    booking_id = _booking_id(text, facts)
    if booking_id is None:
        _reply(ctx, message_id, "ask_booking",
               "Hi! We could not see a booking number in your message. Could you send it "
               "to us? It looks like BK-123. Thanks, Pedalworks")
        _set_status(ctx, message_id, "waiting")
        return {"status": "handled", "summary": "No booking number, so the customer was asked (P8)."}

    booking = _get_booking(ctx, booking_id)
    if booking is None:
        _reply(ctx, message_id, "unknown_booking",
               "Hi! We could not find that booking number. Please send the correct one "
               "and we will help. Thanks, Pedalworks")
        _set_status(ctx, message_id, "waiting")
        return {"status": "handled", "summary": f"Booking {booking_id} was not found (P8)."}

    pickup = _parse_dt(booking.get("pickup_at"))
    if _is_closed(booking, now):
        _reply(ctx, message_id, "past",
               f"Hi! Booking {booking_id} is already cancelled or its pickup time has "
               "passed, so there is nothing to refund or change. Thanks, Pedalworks")
        _set_status(ctx, message_id, "closed")
        return {"status": "handled", "summary": f"Booking {booking_id} needs nothing (P10)."}

    if pickup is None:
        _hand_to_person(ctx, message_id,
                        f"Booking {booking_id} has no readable pickup time, so a person must check it.")
        return {"status": "handled", "summary": "The booking has no pickup time, so a person took over."}

    intent = _intent(text, facts)
    if intent == "cancel":
        return _cancellation(ctx, message_id, booking, pickup, now)
    if intent == "move":
        return _move(ctx, message_id, booking, pickup, now, text, facts)

    _hand_to_person(ctx, message_id,
                    "M2/M5: the request is ambiguous or not about cancelling or moving.")
    return {"status": "handled", "summary": "The request is ambiguous, so a person took over (M2)."}


def _is_closed(booking, now):
    if str(booking.get("status") or "").lower() == "cancelled":
        return True
    pickup = _parse_dt(booking.get("pickup_at"))
    return pickup is not None and pickup < now


def _hand_to_person(ctx, message_id, reason):
    _note(ctx, message_id, "handover", reason)
    _reply(ctx, message_id, "team",
           "Hi! We have passed this to our team and someone will follow up with you. "
           "Thanks, Pedalworks")
    _set_status(ctx, message_id, "with_person")


def _refusal_handover(ctx, message_id, booking_id, what):
    _note(ctx, message_id, f"refused_{what}",
         f"The {what} for {booking_id} was refused by the service, so we stopped there "
         "and did not tell the customer it was done. Handing the case to a person.")
    _set_status(ctx, message_id, "with_person")


# --------------------------------------------------------------------------
# cancellation flow
# --------------------------------------------------------------------------
def _rental_pct(pickup, now, member):
    ahead = pickup - now
    if ahead >= datetime.timedelta(hours=FULL_REFUND_HOURS):
        return PCT_FULL                                        # P1
    if ahead >= datetime.timedelta(hours=MID_REFUND_HOURS):
        return PCT_MEMBER if member else PCT_NON_MEMBER        # P4 / P2
    return PCT_LATE                                            # P3


def _cancel_reply(booking_id, total, pct):
    if pct >= PCT_FULL:
        rule = "you cancelled at least 72 hours before pickup, so the rental comes back in full"
    elif pct > 0:
        rule = "you cancelled between 24 and 72 hours before pickup, so part of the rental comes back"
    else:
        rule = "a cancellation inside 24 hours of pickup does not refund the rental"
    money = (f"We are sending back {_money(total)}." if total > 0
             else "There is no refund due on this booking.")
    return (f"Hi! Booking {booking_id} is cancelled. {rule.title()}, and insurance is "
            f"always refunded in full before pickup. {money} Thanks, Pedalworks")


def _cancellation(ctx, message_id, booking, pickup, now):
    booking_id = booking.get("booking_id")
    pct = _rental_pct(pickup, now, bool(booking.get("member")))
    rental_refund = _rental_refund(_int(booking.get("rental_cents")), pct)
    insurance_refund = _int(booking.get("insurance_cents"))     # P5: always in full
    total = rental_refund + insurance_refund

    if total > APPROVAL_THRESHOLD_CENTS:                        # P9
        return _await_approval(ctx, message_id, booking_id, total)

    if total > 0:
        try:
            ctx.call("billing_refund", key=f"refund:{booking_id}:cancel",
                     booking_id=booking_id, amount=total)
        except ctx.ToolRefused:
            _refusal_handover(ctx, message_id, booking_id, "refund")
            return {"status": "handled", "summary": "The refund was refused, so a person took over."}

    try:
        ctx.call("rentals_cancel", key=f"cancel:{booking_id}", booking_id=booking_id)
    except ctx.ToolRefused:
        _refusal_handover(ctx, message_id, booking_id, "cancellation")
        return {"status": "handled", "summary": "The cancellation was refused, so a person took over."}

    _reply(ctx, message_id, "cancelled", _cancel_reply(booking_id, total, pct))
    _set_status(ctx, message_id, "closed")
    return {"status": "handled",
            "summary": f"Booking {booking_id} cancelled and {_money(total)} refunded."}


def _await_approval(ctx, message_id, booking_id, total):
    approval = ctx.call(
        "chat_request_approval",
        key=f"approval:{message_id}:{booking_id}",
        channel=APPROVAL_CHANNEL,
        amount=total,
        subject=message_id,
        summary=f"Refund request for {booking_id} cancellation, total {_money(total)}",
    )
    approval_id = (approval or {}).get("approval_id")
    if approval_id:
        ctx.wait_for(approval_id, {
            "kind": "refund_approval",
            "message_id": message_id,
            "booking_id": booking_id,
            "amount": total,
        })
    _note(ctx, message_id, "awaiting_approval",
          f"Refund of {_money(total)} for {booking_id} is above the "
          f"{_money(APPROVAL_THRESHOLD_CENTS)} limit (P9); waiting for approval in "
          f"{APPROVAL_CHANNEL}. Nothing has been refunded or cancelled yet.")
    return {"status": "deferred",
            "summary": f"The refund for {booking_id} waits for approval (P9)."}


# --------------------------------------------------------------------------
# move flow
# --------------------------------------------------------------------------
def _move(ctx, message_id, booking, pickup, now, text, facts):
    booking_id = booking.get("booking_id")

    if _int(booking.get("moves")) >= MOVE_LIMIT:                # P7
        _reply(ctx, message_id, "move_again",
               "Hi! We cannot move this booking again: each booking gets one free move. "
               "Thanks, Pedalworks")
        _set_status(ctx, message_id, "closed")
        return {"status": "handled", "summary": "The booking was already moved (P7)."}

    if pickup - now < MOVE_CUTOFF:                              # P7
        _reply(ctx, message_id, "move_late",
               "Hi! It is now less than 24 hours before pickup, so we cannot move this "
               "booking. Thanks, Pedalworks")
        _set_status(ctx, message_id, "closed")
        return {"status": "handled", "summary": "The move is too close to pickup (P7)."}

    new_pickup = _new_pickup(text, facts)
    if new_pickup is None:                                      # M3
        _reply(ctx, message_id, "move_time",
               "Hi! Which date and time would you like for the new pickup? "
               "Thanks, Pedalworks")
        _set_status(ctx, message_id, "waiting")
        return {"status": "handled", "summary": "The customer was asked for the new time (M3)."}

    iso = new_pickup.isoformat()
    try:
        ctx.call("rentals_move", key=f"move:{booking_id}:{iso}",
                 booking_id=booking_id, new_pickup_at=iso)
    except ctx.ToolRefused:                                     # M4
        _reply(ctx, message_id, "move_unavailable",
               "Hi! That time is not available, so we have left the booking as it is. "
               "Thanks, Pedalworks")
        _set_status(ctx, message_id, "closed")
        return {"status": "handled", "summary": "That time was not available (M4)."}

    _reply(ctx, message_id, "moved",
           f"Hi! Booking {booking_id} is now set for {iso}. You get one free move as "
           "long as it is more than 24 hours before pickup. Thanks, Pedalworks")
    _set_status(ctx, message_id, "closed")
    return {"status": "handled", "summary": f"Booking {booking_id} moved to {iso}."}


# --------------------------------------------------------------------------
# approval.decided
# --------------------------------------------------------------------------
def _on_approval(event, ctx):
    payload = event.get("payload") or {}
    approval_id = payload.get("approval_id")
    decision = str(payload.get("decision") or "").strip().lower()
    subject = payload.get("subject")

    record = ctx.waiting(approval_id) if approval_id else None
    if isinstance(record, dict) and record.get("kind") == "refund_approval":
        message_id = record.get("message_id")
        booking_id = record.get("booking_id")
        amount = _int(record.get("amount"))
    else:
        message_id = subject
        amount = _int(payload.get("amount"))
        booking_id = None
        if message_id:
            message = _get_message(ctx, message_id)
            if message is not None:
                text = message.get("text") or ""
                booking_id = _booking_id(text, _read_facts(text))

    if not message_id:
        return {"status": "handled", "summary": "The decision names no message."}

    if decision == "approved":
        return _approved(ctx, message_id, booking_id, amount)

    if decision == "declined":                                  # M8
        _reply(ctx, message_id, "declined",
               "Hi! Your refund request was declined, so no refund will be issued. "
               "Thanks, Pedalworks")
        _set_status(ctx, message_id, "closed")
        return {"status": "handled", "summary": "The refund was declined (M8)."}

    return {"status": "handled", "summary": f"The decision {decision or 'empty'} is not recognised."}


def _approved(ctx, message_id, booking_id, amount):
    if not booking_id or amount <= 0:
        _hand_to_person(ctx, message_id,
                        "The approval was granted but the booking or the amount is missing, "
                        "so a person must finish this.")
        return {"status": "handled", "summary": "The approved refund could not be matched."}

    try:
        ctx.call("billing_refund", key=f"refund:{booking_id}:cancel",
                 booking_id=booking_id, amount=amount)
    except ctx.ToolRefused:
        _refusal_handover(ctx, message_id, booking_id, "refund")
        return {"status": "handled", "summary": "The approved refund was refused."}

    try:
        ctx.call("rentals_cancel", key=f"cancel:{booking_id}", booking_id=booking_id)
    except ctx.ToolRefused:
        _refusal_handover(ctx, message_id, booking_id, "cancellation")
        return {"status": "handled", "summary": "The cancellation after the refund was refused."}

    _reply(ctx, message_id, "approved",
           f"Hi! Your refund of {_money(amount)} has been approved and processed, and "
           f"booking {booking_id} is cancelled. Thanks, Pedalworks")
    _set_status(ctx, message_id, "closed")
    return {"status": "handled",
            "summary": f"Approved refund of {_money(amount)} paid for {booking_id}."}


# --------------------------------------------------------------------------
# schedule.nightly
# --------------------------------------------------------------------------
def _on_nightly(event, ctx):
    payload = event.get("payload") or {}
    try:
        listing = ctx.call("rentals_list_overdue")
    except ctx.ToolRefused:
        return {"status": "handled", "summary": "The overdue list was not available."}
    if not isinstance(listing, dict):
        return {"status": "handled", "summary": "There were no overdue bikes."}

    now = _event_now(ctx, event)
    as_of = _parse_dt(listing.get("as_of")) or now
    run_date = as_of.date().isoformat() if isinstance(as_of, datetime.datetime) else \
        str(payload.get("date") or "unknown")

    charged_count = 0
    charged_total = 0
    for row in listing.get("overdue") or []:
        booking_id = (row or {}).get("booking_id")
        fee = _late_fee(row, as_of)
        if fee <= 0 or not booking_id:
            continue
        try:
            ctx.call("billing_charge_fee", key=f"late_fee:{booking_id}:{run_date}",
                     booking_id=booking_id, amount=fee)
            charged_count += 1
            charged_total += fee
        except ctx.ToolRefused:
            continue

    return {"status": "handled",
            "summary": f"Nightly run {run_date}: charged {charged_count} bike(s) "
                       f"{_money(charged_total)} in late fees."}


def _late_fee(row, as_of):
    """M6 with P11-P14 and P27: grace, blocks from the due time, cap, no fee if closed."""
    if not isinstance(row, dict):
        return 0
    if row.get("depot_closed"):                                  # P14
        return 0
    fee_per_block = FEE_EBIKE_CENTS if row.get("bike_type") == "e-bike" else FEE_CITY_CENTS
    cap = FEE_CAP_MULTIPLIER * _int(row.get("daily_rate_cents"))  # P11 / P12
    charged = _int(row.get("fees_charged_cents"))
    if charged >= cap:
        return 0
    due = _parse_dt(row.get("due_at"))
    if due is None:
        return 0
    late = as_of - due
    if late <= GRACE_PERIOD:                                     # P13
        return 0
    blocks_due = _blocks_due(late)                               # P13
    blocks_charged = charged // fee_per_block
    additional = max(0, blocks_due - blocks_charged)
    charge = min(additional * fee_per_block, cap - charged)
    return charge if charge > 0 else 0


# the single text reader, bound at import time so _read_facts stays small
def _bind_reader(reader):
    global _READER
    _READER = reader


_READER = lambda text: None  # replaced below by the real ctx.read


def _install_reader(ctx):
    """Bind ctx.read once; the model reads each message text in one call."""
    global _READER
    try:
        _READER = lambda text: ctx.read(text, FACT_FIELDS)
    except Exception:  # pragma: no cover - defensive, never hides ToolDown
        _READER = lambda text: None


# Re-bind on every event so the reader always uses the current ctx.
_original_handle = handle


def handle(event, ctx) -> dict:  # noqa: F811
    _install_reader(ctx)
    return _original_handle(event, ctx)
