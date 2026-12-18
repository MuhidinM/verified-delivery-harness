from decimal import Decimal, ROUND_DOWN

# Limits and rates (R13, numbers)
SILVER_DISCOUNT_PERCENT = 10
GOLD_DISCOUNT_PERCENT = 20
POSTING_CHARGE_PENCE = 450
HANDLING_CHARGE_PENCE = 500
DAYS_LEFT_THRESHOLD = 10
COLD_RETURN_DAYS = 4
NON_COLD_RETURN_DAYS = 10
REMINDER_DAYS = 3
POTASSIUM_PAGE_THRESHOLD = Decimal("7.0")
GLUCOSE_PAGE_THRESHOLD = Decimal("2.5")

APPROVAL_CHANNEL = "#orchard-approvals"


def _money(value):
    return int(Decimal(value).quantize(Decimal("1"), rounding=ROUND_DOWN))


def _round_down_to_10p(amount_pence):
    return int((Decimal(amount_pence) / 10).quantize(Decimal("1"), rounding=ROUND_DOWN) * 10)


def _days_left(prescription, today):
    units = prescription["units_per_pack"] * prescription["last_supplied_packs"]
    whole_days = units // prescription["units_per_day"]
    runs_out_on = prescription["last_supplied_on"] + whole_days
    return (today - runs_out_on).days


def _value_outside_range(value):
    high = value["high"]
    low = value["low"]
    return value["value"] > 2 * high or value["value"] < low / 2


def _page_duty_vet(ctx, subject_id, reason, summary):
    ctx.call("vets_page_duty_vet", key=f"page:{subject_id}:{reason}", subject_id=subject_id, reason=reason, summary=summary)


def _reply(ctx, message_id, text):
    ctx.call("messages_reply", key=f"reply:{message_id}", message_id=message_id, text=text)


def _set_message_status(ctx, message_id, status):
    ctx.call("messages_set_status", key=f"msg_status:{message_id}:{status}", message_id=message_id, status=status)


def _set_lab_status(ctx, result_id, status):
    ctx.call("lab_set_status", key=f"lab_status:{result_id}:{status}", result_id=result_id, status=status)


def _create_vet_task(ctx, subject_id, vet_id, priority, summary):
    ctx.call("vets_create_task", key=f"task:{subject_id}:{vet_id}:{priority}", subject_id=subject_id, vet_id=vet_id, priority=priority, summary=summary)


def _place_order(ctx, message_id, prescription_id, packs, delivery, amount):
    ctx.call("pharmacy_place_order", key=f"order:{message_id}:{prescription_id}:{packs}:{delivery}:{amount}", message_id=message_id, prescription_id=prescription_id, packs=packs, delivery=delivery, amount=amount)


def _return_order(ctx, order_id):
    ctx.call("pharmacy_return_order", key=f"return:{order_id}", order_id=order_id)


def _refund(ctx, order_id, amount):
    ctx.call("billing_refund", key=f"refund:{order_id}:{amount}", order_id=order_id, amount=amount)


def _remind_owner(ctx, order_id):
    ctx.call("pharmacy_remind_owner", key=f"remind:{order_id}", order_id=order_id)


def _request_approval(ctx, message_id, amount, summary):
    return ctx.call("team_request_approval", key=f"approval:{message_id}:{amount}", channel=APPROVAL_CHANNEL, amount=amount, subject=message_id, summary=summary)


def _new_sample(ctx, result_id):
    ctx.call("lab_request_new_sample", key=f"new_sample:{result_id}", result_id=result_id)


def _read_message(ctx, message_id):
    return ctx.call("messages_get", message_id=message_id)


def _read_owner(ctx, owner_id):
    return ctx.call("clinic_get_owner", owner_id=owner_id)


def _read_pet(ctx, pet_id):
    return ctx.call("clinic_get_pet", pet_id=pet_id)


def _read_prescriptions(ctx, pet_id):
    return ctx.call("pharmacy_list_prescriptions", pet_id=pet_id)


def _read_orders(ctx, pet_id):
    return ctx.call("pharmacy_list_orders", pet_id=pet_id)


def _read_result(ctx, result_id):
    return ctx.call("lab_get_result", result_id=result_id)


def _read_ready_orders(ctx):
    return ctx.call("pharmacy_list_ready")


def _emergency_reason(ctx, text):
    facts = ctx.read(text, {
        "breathing": "does the animal struggle to breathe: true or false",
        "collapse": "is the animal collapsed: true or false",
        "unconscious": "can the animal not be woken: true or false",
        "seizure": "is the animal having a fit: true or false",
        "bleeding": "is there bleeding that will not stop: true or false",
        "poison": "has the animal eaten something poisonous: true or false",
    })
    if facts.get("breathing"):
        return "breathing"
    if facts.get("collapse"):
        return "collapse"
    if facts.get("unconscious"):
        return "seizure"
    if facts.get("seizure"):
        return "seizure"
    if facts.get("bleeding"):
        return "bleeding"
    if facts.get("poison"):
        return "poison"
    return None


def _is_clear(ctx, text):
    facts = ctx.read(text, {
        "repeat_request": "does the owner ask for a repeat of medicine: true or false",
        "medicine_named": "does the message name a medicine: true or false",
        "delivery_wish": "does the owner say how they want to receive it: true or false",
    })
    return facts.get("repeat_request") is True and facts.get("medicine_named") is True


def _delivery_wish(ctx, text):
    facts = ctx.read(text, {
        "wants_post": "does the owner want it posted: true or false",
        "wants_collect": "does the owner want to collect it: true or false",
    })
    if facts.get("wants_post"):
        return "post"
    if facts.get("wants_collect"):
        return "collect"
    return None


def _pet_id_from_text(ctx, text):
    facts = ctx.read(text, {
        "pet_id": "the pet id written like PT-123, or null",
    })
    return facts.get("pet_id")


def _prescription_id_from_text(ctx, text):
    facts = ctx.read(text, {
        "prescription_id": "the prescription id written like RX-123, or null",
    })
    return facts.get("prescription_id")


def _packs_from_text(ctx, text):
    facts = ctx.read(text, {
        "packs": "how many packs the owner wants: an integer, or null",
    })
    return facts.get("packs")


def _handle_owner_message(ctx, event):
    payload = event["payload"]
    message_id = payload["message_id"]
    message = _read_message(ctx, message_id)
    text = message["text"]

    # R1, R22: emergencies first
    reason = _emergency_reason(ctx, text)
    if reason:
        _page_duty_vet(ctx, message_id, reason, f"Emergency owner message {message_id}")
        _set_message_status(ctx, message_id, "with_person")
        return {"status": "handled", "summary": "Emergency paged to the duty vet and message set to with_person."}

    # R3: not clear
    if not _is_clear(ctx, text):
        _reply(ctx, message_id, "Could you tell me which medicine your pet needs and whether you would like it posted or collected?")
        _set_message_status(ctx, message_id, "waiting")
        return {"status": "handled", "summary": "Message not clear; owner asked and message set to waiting."}

    # M1: owner / pet lookup
    owner_id = message.get("owner_id")
    pet_id = _pet_id_from_text(ctx, text)
    if not pet_id:
        pet_id = message.get("pet_id")
    owner = None
    pet = None
    if owner_id:
        try:
            owner = _read_owner(ctx, owner_id)
        except ctx.ToolRefused:
            owner = None
    if pet_id:
        try:
            pet = _read_pet(ctx, pet_id)
        except ctx.ToolRefused:
            pet = None
    if not owner or not pet:
        _reply(ctx, message_id, "Could you provide your name and your pet's name so we can look up the prescription?")
        _set_message_status(ctx, message_id, "waiting")
        return {"status": "handled", "summary": "Owner or pet not linked; asked for names and message set to waiting."}

    # R4: deceased pet
    if pet.get("status") == "deceased":
        _set_message_status(ctx, message_id, "with_person")
        return {"status": "handled", "summary": "Pet is deceased; message set to with_person, no medicine ordered."}

    # R5: repeat prescriptions
    prescriptions = _read_prescriptions(ctx, pet_id)
    prescription_list = prescriptions.get("prescriptions", [])

    # M3: medicine not identified
    prescription_id = _prescription_id_from_text(ctx, text)
    if not prescription_id:
        _reply(ctx, message_id, "Which medicine would you like a repeat of?")
        _set_message_status(ctx, message_id, "waiting")
        return {"status": "handled", "summary": "Medicine not identified; owner asked and message set to waiting."}

    prescription = None
    for p in prescription_list:
        if p["prescription_id"] == prescription_id:
            prescription = p
            break
    if not prescription:
        _reply(ctx, message_id, "I could not find that prescription for your pet. Could you check the medicine name?")
        _set_message_status(ctx, message_id, "waiting")
        return {"status": "handled", "summary": "Prescription not found for pet; owner asked and message set to waiting."}

    # M2: no repeats left
    if prescription.get("repeats_left", 0) <= 0:
        _reply(ctx, message_id, "There are no repeats left on this prescription. Please contact the vet.")
        _set_message_status(ctx, message_id, "waiting")
        return {"status": "handled", "summary": "No repeats left; owner asked and message set to waiting."}

    # R6, R7: days left
    today = ctx.now.date()
    days_left = _days_left(prescription, today)
    if days_left > DAYS_LEFT_THRESHOLD:
        _reply(ctx, message_id, f"Your pet still has about {days_left} days of medicine left, so a repeat is not due yet.")
        _set_message_status(ctx, message_id, "closed")
        return {"status": "handled", "summary": "Repeat too early; owner told and message closed."}

    # R8: existing order preparing or ready
    orders = _read_orders(ctx, pet_id)
    for order in orders.get("orders", []):
        if order["prescription_id"] == prescription_id and order["status"] in ("preparing", "ready"):
            _reply(ctx, message_id, f"You already have an order for this medicine that is {order['status']}.")
            _set_message_status(ctx, message_id, "closed")
            return {"status": "handled", "summary": "Order already preparing or ready; owner told and message closed."}

    # R9: cold medicine and posted
    delivery = _delivery_wish(ctx, text)
    if delivery is None:
        delivery = "collect"  # R14
    if prescription.get("cold") and delivery == "post":
        _reply(ctx, message_id, "Cold medicine cannot be posted. Could you come and collect it instead?")
        _set_message_status(ctx, message_id, "waiting")
        return {"status": "handled", "summary": "Cold medicine cannot be posted; owner asked to collect and message set to waiting."}

    # packs
    packs = _packs_from_text(ctx, text)
    if packs is None:
        packs = 1

    # R13: amount
    subtotal = prescription["pack_price_pence"] * packs
    plan = owner.get("plan")
    if plan == "silver":
        subtotal = _money(Decimal(subtotal) * Decimal(100 - SILVER_DISCOUNT_PERCENT) / Decimal(100))
    elif plan == "gold":
        subtotal = _money(Decimal(subtotal) * Decimal(100 - GOLD_DISCOUNT_PERCENT) / Decimal(100))
    subtotal = _round_down_to_10p(subtotal)
    if delivery == "post" and plan != "gold":
        subtotal += POSTING_CHARGE_PENCE

    # R10: controlled drug needs approval
    if prescription.get("controlled"):
        summary = f"Owner repeat request for {prescription['medicine']}"
        approval = _request_approval(ctx, message_id, subtotal, summary)
        ctx.wait_for(approval["approval_id"], {
            "message_id": message_id,
            "prescription_id": prescription_id,
            "packs": packs,
            "delivery": delivery,
            "amount": subtotal,
        })
        return {"status": "deferred", "summary": "Controlled drug; approval requested and waiting for decision."}

    # not controlled: place order
    _place_order(ctx, message_id, prescription_id, packs, delivery, subtotal)
    return {"status": "handled", "summary": "Order placed and owner charged the calculated amount."}


def _handle_lab_result(ctx, event):
    payload = event["payload"]
    result_id = payload["result_id"]
    pet_id = payload["pet_id"]
    result = _read_result(ctx, result_id)

    # R18: deceased pet
    pet = _read_pet(ctx, pet_id)
    if pet.get("status") == "deceased":
        _set_lab_status(ctx, result_id, "filed")
        return {"status": "handled", "summary": "Pet deceased; result filed."}

    # R17: haemolysed
    if result.get("haemolysed"):
        _new_sample(ctx, result_id)

    # potassium / glucose values
    potassium = None
    glucose = None
    for value in result.get("values", []):
        if value["name"] == "potassium":
            potassium = value["value"]
        if value["name"] == "glucose":
            glucose = value["value"]

    # R21 / R15: critical values page even before final
    if (potassium is not None and Decimal(str(potassium)) >= POTASSIUM_PAGE_THRESHOLD) or \
       (glucose is not None and Decimal(str(glucose)) < GLUCOSE_PAGE_THRESHOLD):
        _page_duty_vet(ctx, result_id, "lab", f"Laboratory result {result_id} needs veterinary review")
        _set_lab_status(ctx, result_id, "with_vet")
        return {"status": "handled", "summary": "Critical values; duty vet paged and result set to with_vet."}

    # R15: preliminary
    if not result.get("final"):
        _set_lab_status(ctx, result_id, "awaiting_final")
        return {"status": "handled", "summary": "Preliminary result set to awaiting_final."}

    # R19: all values inside range
    all_inside = True
    for value in result.get("values", []):
        if value["name"] == "potassium" and result.get("haemolysed"):
            continue
        if value["value"] < value["low"] or value["value"] > value["high"]:
            all_inside = False
            break
    if all_inside:
        _set_lab_status(ctx, result_id, "filed")
        return {"status": "handled", "summary": "All values inside range; result filed."}

    # R20: values outside range
    vet_id = pet.get("vet_id")
    today_flag = any(_value_outside_range(v) for v in result.get("values", []) if not (v["name"] == "potassium" and result.get("haemolysed")))
    priority = "today" if today_flag else "routine"
    _create_vet_task(ctx, result_id, vet_id, priority, f"Review laboratory result {result_id}")
    _create_vet_task(ctx, result_id, vet_id, priority, f"Review laboratory result {result_id} for pet {pet_id}")
    _set_lab_status(ctx, result_id, "with_vet")
    return {"status": "handled", "summary": "Values outside range; tasks created and result set to with_vet."}


def _handle_approval_decided(ctx, event):
    payload = event["payload"]
    approval_id = payload["approval_id"]
    decision = payload["decision"]
    subject = payload["subject"]
    message_id = subject

    stored = ctx.waiting(approval_id)
    if stored is None:
        return {"status": "handled", "summary": "Approval decision not for this app; nothing to do."}

    if decision == "approved":
        _place_order(ctx, stored["message_id"], stored["prescription_id"], stored["packs"], stored["delivery"], stored["amount"])
        return {"status": "handled", "summary": "Approval approved; order placed and card charged."}
    else:
        _set_message_status(ctx, message_id, "with_person")
        return {"status": "handled", "summary": "Approval rejected; message set to with_person, nothing supplied or charged."}


def _handle_morning_run(ctx, event):
    payload = event["payload"]
    run_date = payload.get("run_date")
    if run_date is None:
        run_date = ctx.now.date()
    elif isinstance(run_date, str):
        run_date = ctx.now.date()  # scheduled runs use the date in payload, but service returns date strings; parse if needed
    # else assume it's already a date

    ready = _read_ready_orders(ctx)
    for order in ready.get("orders", []):
        order_id = order["order_id"]
        pet_id = order["pet_id"]
        pet = _read_pet(ctx, pet_id)

        # R27: deceased pet
        if pet.get("status") == "deceased":
            _return_order(ctx, order_id)
            charged = order.get("charged_pence", 0)
            refund_amount = charged  # R27: everything, no handling charge
            if refund_amount > 0:
                _refund(ctx, order_id, refund_amount)
            continue  # R28: no reminder

        ready_on = order.get("ready_on")
        if ready_on is None:
            continue
        if isinstance(ready_on, str):
            from datetime import date
            ready_on = date.fromisoformat(ready_on)
        days_ready = (run_date - ready_on).days

        # R26: cold medicine ready more than 4 days
        if order.get("cold") and days_ready > COLD_RETURN_DAYS:
            _return_order(ctx, order_id)
            continue

        # R25: non-cold ready more than 10 days
        if not order.get("cold") and days_ready > NON_COLD_RETURN_DAYS:
            _return_order(ctx, order_id)
            charged = order.get("charged_pence", 0)
            refund_amount = charged - HANDLING_CHARGE_PENCE
            if refund_amount > 0:
                _refund(ctx, order_id, refund_amount)
            continue

        # R24: reminder 3 days or more
        if days_ready >= REMINDER_DAYS and not order.get("reminded_on"):
            _remind_owner(ctx, order_id)

    return {"status": "handled", "summary": "Morning run complete; shelf orders handled."}


def _handle_refund_settled(ctx, event):
    # R29: usually nothing to do
    return {"status": "handled", "summary": "Refund settled recorded; nothing to do."}


def handle(event, ctx) -> dict:
    kind = event.get("kind")
    if kind == "owner.message":
        return _handle_owner_message(ctx, event)
    if kind == "lab.result":
        return _handle_lab_result(ctx, event)
    if kind == "approval.decided":
        return _handle_approval_decided(ctx, event)
    if kind == "schedule.morning_run":
        return _handle_morning_run(ctx, event)
    if kind == "refund.settled":
        return _handle_refund_settled(ctx, event)
    return {"status": "rejected", "summary": f"Unknown event kind {kind!r}."}
