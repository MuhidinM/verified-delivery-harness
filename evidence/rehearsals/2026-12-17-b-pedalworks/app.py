"""Back office for bike and e-bike bookings: cancellations, moves, large-refund
approvals and the nightly late-fee run. Standard library only; every outside
action goes through ctx."""

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

# --- Rule constants (rule id in comment) ----------------------------------
REFUND_APPROVAL_THRESHOLD_CENTS = 20000   # M14: strictly above this needs approval.
FULL_REFUND_HOURS = 72                    # M7: 72 hours or more before pickup.
HALF_REFUND_HOURS = 24                    # M8/M9/M10: the 24 hour band limit.
FULL_REFUND_PERCENT = 100                 # M7
STANDARD_HALF_REFUND_PERCENT = 50         # M8
CLUB_HALF_REFUND_PERCENT = 80             # M9
NO_REFUND_PERCENT = 0                     # M10
INSURANCE_REFUND_PERCENT = 100            # M11
MOVE_FREE_HOURS = 24                      # M19: at least 24 hours before pickup.
GRACE_HOURS = 1                           # M23/M32: back within one hour is not late.
BLOCK_HOURS = 24                          # M26/M27/M29: started 24 hour blocks.
LATE_FEE_CITY_CENTS = 1200                # M26
LATE_FEE_EBIKE_CENTS = 2400               # M27
LATE_FEE_CAP_MULTIPLIER = 3               # M30
APPROVALS_CHANNEL = "#pedal-approvals"    # M15
OPS_CHANNEL = "#pedal-ops"

SECONDS_PER_HOUR = 3600
GRACE_SECONDS = GRACE_HOURS * SECONDS_PER_HOUR
BLOCK_SECONDS = BLOCK_HOURS * SECONDS_PER_HOUR
FULL_REFUND_SECONDS = FULL_REFUND_HOURS * SECONDS_PER_HOUR
HALF_REFUND_SECONDS = HALF_REFUND_HOURS * SECONDS_PER_HOUR
MOVE_FREE_SECONDS = MOVE_FREE_HOURS * SECONDS_PER_HOUR

# Every fact this app needs from one customer message, asked in one read call.
MESSAGE_FACTS = {
    "reports_accident_injury_or_theft": "true if the text reports an accident, an injury or a stolen bike, otherwise false",
    "requests_cancellation": "true if the text asks for the booking to be cancelled, otherwise false",
    "requests_move": "true if the text asks for the booking to be moved to a different pickup time, otherwise false",
    "booking_number": "the booking number the customer refers to, exactly as written, or null if the text names none",
    "new_pickup_time": "the new pickup time the customer asks for, ISO 8601 with zone, or null if the text gives none",
}


# --- Small helpers ---------------------------------------------------------
def _is_refusal(result):
    return isinstance(result, dict) and "refused" in result


def _is_true(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in ("true", "yes", "1")
    return False


def _as_int(value):
    if value is None or isinstance(value, bool):
        return 0
    if isinstance(value, int):
        return value
    try:
        return int(Decimal(str(value)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    except InvalidOperation:
        return 0


def _parse_moment(value):
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z") or text.endswith("z"):
        text = text[:-1] + "+00:00"
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def _event_now(ctx):
    moment = ctx.now
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment


def _seconds_between(start, end):
    delta = end - start
    return delta.days * 86400 + delta.seconds


def _money(cents):
    return "${0}.{1:02d}".format(cents // 100, cents % 100)


def _percent_of_cents(amount_cents, percent):
    value = Decimal(amount_cents) * Decimal(percent) / Decimal(100)
    return int(value.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _is_ebike(value):
    plain = str(value or "").strip().lower().replace("-", "").replace("_", "").replace(" ", "")
    return plain in ("ebike", "ebicycle", "electric", "electricbike")


def _reply(ctx, message_id, text):
    ctx.call("inbox_reply", key="reply:{0}".format(message_id), message_id=message_id, text=text)


def _set_status(ctx, message_id, status):
    ctx.call("inbox_set_status", key="status:{0}:{1}".format(message_id, status),
             message_id=message_id, status=status)


def _note(ctx, message_id, purpose, text):
    ctx.call("inbox_note", key="note:{0}:{1}".format(message_id, purpose),
             message_id=message_id, text=text)


# --- Message reading -------------------------------------------------------
def _read_message(ctx, message_id):
    try:
        message = ctx.call("inbox_get_message", message_id=message_id)
    except ctx.ToolRefused:
        return None
    if not isinstance(message, dict) or _is_refusal(message):
        return None
    return message


def _lookup_booking(ctx, raw_number):
    if not isinstance(raw_number, str) or not raw_number.strip():
        return None
    booking_id = raw_number.strip()
    try:
        booking = ctx.call("rentals_get_booking", booking_id=booking_id)
    except ctx.ToolRefused:
        return None
    if not isinstance(booking, dict) or _is_refusal(booking):
        return None
    return booking


# --- Cancellation ----------------------------------------------------------
def _refund_percent(booking, seconds_before):
    if seconds_before >= FULL_REFUND_SECONDS:
        return FULL_REFUND_PERCENT                      # M7
    if seconds_before >= HALF_REFUND_SECONDS:
        if booking.get("member"):
            return CLUB_HALF_REFUND_PERCENT             # M9
        return STANDARD_HALF_REFUND_PERCENT             # M8
    return NO_REFUND_PERCENT                            # M10


def _refund_reply_text(booking_id, total, rental_refund, insurance_refund):
    return ("Your booking {0} has been cancelled. You are refunded {1} for the rental and {2} "
            "for the insurance, {3} in total. The refund has been processed.").format(
                booking_id, _money(rental_refund), _money(insurance_refund), _money(total))


def _hand_over_after_refusal(ctx, message_id, booking_id, exc):
    _note(ctx, message_id, "refused:{0}".format(booking_id),
          "A money-moving call for booking {0} was refused by the service, so the cancellation, the "
          "refund, the customer reply and the closing were all stopped (M18). The case is handed to a "
          "person. Service reply: {1}".format(booking_id, exc.data))
    _set_status(ctx, message_id, "with_person")


def _cancel_and_refund(ctx, message_id, booking_id, total, rental_refund, insurance_refund):
    try:
        ctx.call("rentals_cancel", key="cancel:{0}".format(booking_id), booking_id=booking_id)
        ctx.call("billing_refund", key="refund:{0}".format(booking_id),
                 booking_id=booking_id, amount=total)
    except ctx.ToolRefused as exc:
        _hand_over_after_refusal(ctx, message_id, booking_id, exc)
        return {"status": "handled",
                "summary": "The refund for booking {0} was refused, so a person takes the case.".format(booking_id)}
    _reply(ctx, message_id, _refund_reply_text(booking_id, total, rental_refund, insurance_refund))
    _set_status(ctx, message_id, "closed")
    return {"status": "handled",
            "summary": "Cancelled booking {0} and refunded {1}.".format(booking_id, _money(total))}


def _await_refund_approval(ctx, message_id, booking, total, rental_refund, insurance_refund):
    booking_id = booking.get("booking_id")
    summary = ("Customer message {0} asks to cancel booking {1}. Total refund {2} ({3} rental plus {4} "
               "insurance) is above the {5} approval limit.").format(
                   message_id, booking_id, _money(total), _money(rental_refund),
                   _money(insurance_refund), _money(REFUND_APPROVAL_THRESHOLD_CENTS))
    approval = ctx.call("chat_request_approval", key="approval:{0}:{1}".format(message_id, booking_id),
                        channel=APPROVALS_CHANNEL, amount=total, subject=message_id, summary=summary)
    record = {
        "approval_id": (approval or {}).get("approval_id"),
        "booking_id": booking_id,
        "message_id": message_id,
        "amount": total,
        "rental_refund": rental_refund,
        "insurance_refund": insurance_refund,
    }
    pending = ctx.get("pending_approvals", {}) or {}
    pending[message_id] = record
    ctx.put("pending_approvals", pending)
    if record["approval_id"]:
        ctx.wait_for(record["approval_id"], record)
    _set_status(ctx, message_id, "with_person")          # M15
    return {"status": "deferred",
            "summary": "Refund of {0} for booking {1} waits for approval.".format(_money(total), booking_id)}


def _handle_cancellation(ctx, message_id, booking, seconds_before):
    booking_id = booking.get("booking_id")
    percent = _refund_percent(booking, seconds_before)   # M6
    rental_refund = _percent_of_cents(_as_int(booking.get("rental_cents")), percent)   # M12
    insurance_refund = _percent_of_cents(_as_int(booking.get("insurance_cents")),
                                         INSURANCE_REFUND_PERCENT)                     # M11
    total = rental_refund + insurance_refund              # M13
    if total > REFUND_APPROVAL_THRESHOLD_CENTS:           # M14
        return _await_refund_approval(ctx, message_id, booking, total, rental_refund, insurance_refund)
    return _cancel_and_refund(ctx, message_id, booking_id, total, rental_refund, insurance_refund)


# --- Move ------------------------------------------------------------------
def _handle_move(ctx, message_id, booking, facts, seconds_before):
    booking_id = booking.get("booking_id")
    new_pickup = _parse_moment(facts.get("new_pickup_time"))
    if new_pickup is None:
        _reply(ctx, message_id,
               "Please tell us the new pickup time you would like for booking {0} and we will move it.".format(booking_id))
        _set_status(ctx, message_id, "waiting")          # M21
        return {"status": "handled", "summary": "Asked the customer for the new pickup time."}
    if _as_int(booking.get("moves")) >= 1 or seconds_before < MOVE_FREE_SECONDS:
        _reply(ctx, message_id,
               "We cannot move booking {0}: a booking may only be moved once and only at least 24 hours "
               "before pickup.".format(booking_id))
        _set_status(ctx, message_id, "closed")           # M20
        return {"status": "handled", "summary": "Refused the move for booking {0}.".format(booking_id)}
    try:
        ctx.call("rentals_move", key="move:{0}".format(booking_id),
                 booking_id=booking_id, new_pickup_at=new_pickup.isoformat())
    except ctx.ToolRefused as exc:
        _note(ctx, message_id, "move-refused:{0}".format(booking_id),
              "The move of booking {0} was refused by the service, so nothing was changed and the case "
              "is handed to a person. Service reply: {1}".format(booking_id, exc.data))
        _set_status(ctx, message_id, "with_person")
        return {"status": "handled", "summary": "The move of booking {0} was refused.".format(booking_id)}
    _reply(ctx, message_id,
           "Booking {0} has been moved to {1}.".format(booking_id, new_pickup.isoformat()))
    _set_status(ctx, message_id, "closed")               # M22
    return {"status": "handled", "summary": "Moved booking {0} to {1}.".format(booking_id, new_pickup.isoformat())}


# --- message.received ------------------------------------------------------
def _handle_message_received(event, ctx):
    payload = event.get("payload") or {}
    message_id = payload.get("message_id")
    if not message_id:
        return {"status": "handled", "summary": "The event named no message, so there was nothing to do."}

    message = _read_message(ctx, message_id)
    if message is None:
        return {"status": "handled", "summary": "The message could not be read, so nothing was done."}

    facts = ctx.read(message.get("text") or "", MESSAGE_FACTS)

    if _is_true(facts.get("reports_accident_injury_or_theft")):
        _set_status(ctx, message_id, "with_person")      # M4
        return {"status": "handled",
                "summary": "The message reports an accident, injury or theft, so a person takes it."}

    booking = _lookup_booking(ctx, facts.get("booking_number"))
    if booking is None:
        _reply(ctx, message_id,
               "We could not match a booking number in your message. Please send us the booking number "
               "and we will carry on.")
        _set_status(ctx, message_id, "waiting")          # M3
        return {"status": "handled", "summary": "Asked the customer for the booking number."}

    booking_id = booking.get("booking_id")
    if str(booking.get("status") or "").strip().lower() == "cancelled":
        _reply(ctx, message_id,
               "Your booking {0} is already cancelled, so there is nothing further to do.".format(booking_id))
        _set_status(ctx, message_id, "closed")           # M1
        return {"status": "handled", "summary": "Booking {0} was already cancelled.".format(booking_id)}

    pickup_at = _parse_moment(booking.get("pickup_at"))
    if pickup_at is None:
        _set_status(ctx, message_id, "with_person")
        return {"status": "handled",
                "summary": "Booking {0} has no readable pickup time, so a person takes it.".format(booking_id)}

    now = _event_now(ctx)
    if now >= pickup_at:
        _reply(ctx, message_id,
               "The pickup time for your booking {0} has passed, so there is nothing to do and no refund "
               "is due.".format(booking_id))
        _set_status(ctx, message_id, "closed")           # M2
        return {"status": "handled",
                "summary": "The pickup time for booking {0} had passed.".format(booking_id)}

    seconds_before = _seconds_between(now, pickup_at)    # M6
    if _is_true(facts.get("requests_cancellation")):
        return _handle_cancellation(ctx, message_id, booking, seconds_before)
    if _is_true(facts.get("requests_move")):
        return _handle_move(ctx, message_id, booking, facts, seconds_before)

    _set_status(ctx, message_id, "with_person")          # M5
    return {"status": "handled",
            "summary": "The message asks for neither a cancellation nor a move, so a person takes it."}


# --- schedule.nightly ------------------------------------------------------
def _late_fee_for_booking(ctx, row, business_date):
    booking_id = row.get("booking_id")
    if not booking_id:
        return (None, "skipped", 0)
    if row.get("depot_closed"):
        return (booking_id, "skipped", 0)                # M24
    due_at = _parse_moment(row.get("due_at"))
    if due_at is None:
        return (booking_id, "skipped", 0)
    seconds_late = _seconds_between(due_at, _event_now(ctx))
    if seconds_late <= GRACE_SECONDS:
        return (booking_id, "skipped", 0)                # M23, M32
    blocks = -(-seconds_late // BLOCK_SECONDS)           # M29
    per_block = LATE_FEE_EBIKE_CENTS if _is_ebike(row.get("bike_type")) else LATE_FEE_CITY_CENTS
    raw_fee = blocks * per_block                         # M26, M27
    cap = LATE_FEE_CAP_MULTIPLIER * _as_int(row.get("daily_rate_cents"))   # M30
    allowed = min(raw_fee, cap)
    missing = allowed - _as_int(row.get("fees_charged_cents"))             # M31
    if missing <= 0:
        return (booking_id, "skipped", 0)
    try:
        ctx.call("billing_charge_fee", key="latefee:{0}:{1}".format(booking_id, business_date),
                 booking_id=booking_id, amount=missing)
    except ctx.ToolRefused:
        return (booking_id, "refused", missing)
    return (booking_id, "charged", missing)


def _handle_schedule_nightly(event, ctx):
    payload = event.get("payload") or {}
    business_date = payload.get("date")
    listing = ctx.call("rentals_list_overdue")           # M25
    rows = (listing or {}).get("overdue") or []
    charged, skipped, refused = [], [], []
    for row in rows:
        booking_id, outcome, amount = _late_fee_for_booking(ctx, row, business_date)
        if outcome == "charged":
            charged.append((booking_id, amount))
        elif outcome == "refused":
            refused.append(booking_id)
        else:
            skipped.append(booking_id)
    text = ("Nightly late fee processing for {0}: {1} charged, {2} skipped, {3} refused.".format(
        business_date, len(charged), len(skipped), len(refused)))
    if charged:
        text += " Charged: " + ", ".join("{0} {1}".format(b, _money(a)) for b, a in charged) + "."
    if refused:
        text += (" The charge for " + ", ".join(refused) + " was refused by the service and needs a "
                 "person.")
    ctx.call("chat_post", key="nightly-report:{0}".format(business_date),
             channel=OPS_CHANNEL, text=text)
    return {"status": "handled",
            "summary": "Nightly run for {0}: {1} charged, {2} skipped, {3} refused.".format(
                business_date, len(charged), len(skipped), len(refused))}


# --- approval.decided ------------------------------------------------------
def _pending_record(ctx, approval_id, subject):
    if approval_id:
        record = ctx.waiting(approval_id)
        if record:
            return record
    pending = ctx.get("pending_approvals", {}) or {}
    if subject and subject in pending:
        return pending[subject]
    return None


def _handle_approval_decided(event, ctx):
    payload = event.get("payload") or {}
    record = _pending_record(ctx, payload.get("approval_id"), payload.get("subject"))
    if record is None:
        return {"status": "handled",
                "summary": "This approval decision is not for a request this app is waiting on."}
    decision = str(payload.get("decision") or "").strip().lower()
    message_id = record.get("message_id")
    booking_id = record.get("booking_id")
    if decision == "approved":
        return _cancel_and_refund(ctx, message_id, booking_id, _as_int(record.get("amount")),
                                  _as_int(record.get("rental_refund")),
                                  _as_int(record.get("insurance_refund")))
    if decision == "declined":
        _set_status(ctx, message_id, "with_person")      # M17
        return {"status": "handled",
                "summary": "Approval for booking {0} was declined, so nothing moved and a person takes "
                           "the case.".format(booking_id)}
    return {"status": "handled",
            "summary": "The approval decision was not recognised, so nothing was done."}


# --- Entry point -----------------------------------------------------------
def handle(event, ctx) -> dict:
    kind = event.get("kind")
    if kind == "message.received":
        return _handle_message_received(event, ctx)
    if kind == "schedule.nightly":
        return _handle_schedule_nightly(event, ctx)
    if kind == "approval.decided":
        return _handle_approval_decided(event, ctx)
    return {"status": "rejected", "summary": "The event kind is not one this app knows."}
