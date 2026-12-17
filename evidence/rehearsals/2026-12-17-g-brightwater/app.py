from decimal import Decimal, ROUND_HALF_UP

# Limits and rates (numbers block)
BASIC_LIMIT_PENCE = 20000      # R16
PLUS_LIMIT_PENCE = 35000       # R16
FULL_CARE_LIMIT_PENCE = 60000  # R16
URGENT_LIMIT_EXTRA_PENCE = 10000  # R18
MANAGEMENT_FEE_PERCENT = Decimal("10")  # R23, R25
FINAL_COST_TOLERANCE_PERCENT = Decimal("10")  # R26
OVERDUE_HOURS = 24             # R30
URGENT_VISIT_DUE_HOURS = 48    # R31
NORMAL_VISIT_DUE_DAYS = 10     # R31
MAX_CHASES = 2                 # R35

APPROVAL_CHANNEL = "#brightwater-approvals"


def _round_half_up_pence(amount_pence: int) -> int:
    return int(Decimal(amount_pence).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def _management_fee(amount_pence: int) -> int:
    fee = Decimal(amount_pence) * MANAGEMENT_FEE_PERCENT / Decimal(100)
    return _round_half_up_pence(fee)  # R25: rounded to whole pence, half up, once


def _limit_for_property(property_record: dict, priority: str) -> int:
    contract = property_record.get("landlord", {}).get("contract")
    own_limit = property_record.get("landlord", {}).get("own_limit_pence")
    if own_limit is not None:
        base = int(own_limit)  # R17
    elif contract == "basic":
        base = BASIC_LIMIT_PENCE  # R16
    elif contract == "plus":
        base = PLUS_LIMIT_PENCE  # R16
    elif contract == "full_care":
        base = FULL_CARE_LIMIT_PENCE  # R16
    else:
        base = BASIC_LIMIT_PENCE
    if priority == "urgent":
        base += URGENT_LIMIT_EXTRA_PENCE  # R18
    return base


def _trade_for_broken(broken_text: str) -> str | None:
    text = (broken_text or "").lower()
    heating_words = ["boiler", "radiator", "hot water", "heating"]
    plumbing_words = ["tap", "toilet", "sink", "shower", "pipe", "drain", "leak", "plumbing"]
    electrical_words = ["socket", "switch", "light", "fuse box", "electrical"]
    general_words = ["door", "window", "lock", "cupboard", "appliance", "general"]
    if any(w in text for w in heating_words):
        return "heating"  # R8
    if any(w in text for w in plumbing_words):
        return "plumbing"  # R9
    if any(w in text for w in electrical_words):
        return "electrical"  # R10
    if any(w in text for w in general_words):
        return "general"  # R11
    return None  # M1


def _urgent_types(broken_text: str) -> bool:
    text = (broken_text or "").lower()
    urgent_words = [
        "no heating", "no hot water", "heating off", "hot water off",
        "bucket", "stops when the water is turned off", "front door does not lock",
        "door does not lock", "urgent",
    ]
    if any(w in text for w in urgent_words):
        return True
    if "radiator" in text and "cold" in text:
        return False
    return False


def _danger_reason(report_text: str) -> str | None:
    text = (report_text or "").lower()
    if "gas" in text or "smell of gas" in text:
        return "gas"  # R3
    if "carbon monoxide" in text:
        return "other"  # R3
    if "water coming in" in text or "flood" in text:
        return "flooding"  # R3
    if "spark" in text:
        return "electricity"  # R3
    if "burning smell" in text:
        return "electricity"  # R3
    if "electric shock" in text:
        return "electricity"  # R3
    if "fire" in text:
        return "other"  # R3
    return None


def _is_dangerous(report_text: str) -> bool:
    return _danger_reason(report_text) is not None  # R3


def _find_property_reference(report_text: str) -> str | None:
    text = report_text or ""
    import re
    match = re.search(r"\b(PR-\d+)\b", text, re.IGNORECASE)
    if match:
        return match.group(1).upper()
    return None


def _find_broken(report_text: str) -> str | None:
    text = report_text or ""
    if not text.strip():
        return None
    return text


def _call(ctx, tool: str, key: str | None, **args):
    if key is not None:
        args["key"] = key
    return ctx.call(tool, **args)


def _handle_repair_reported(event: dict, ctx) -> dict:
    payload = event.get("payload", {})
    report_id = payload.get("report_id")
    if not report_id:
        return {"status": "rejected", "summary": "No report id in the event."}

    report = _call(ctx, "desk_get_report", key=f"get_report:{report_id}", report_id=report_id)
    report_text = report.get("text", "")

    fields = {
        "property_reference": "the property reference written like PR-123, or null if not mentioned",
        "what_is_broken": "a short description of what is broken, or null if not mentioned",
    }
    facts = ctx.read(report_text, fields)
    property_ref = facts.get("property_reference")
    broken = facts.get("what_is_broken")

    if _is_dangerous(report_text):
        reason = _danger_reason(report_text) or "other"
        _call(ctx, "desk_page_on_call", key=f"page_on_call:{report_id}",
              subject_id=report_id, reason=reason,
              summary=f"Dangerous repair reported: {broken[:80]}")  # R3, R4
        _call(ctx, "desk_set_status", key=f"set_status:{report_id}:with_person",
              report_id=report_id, status="with_person")  # R4
        return {"status": "handled", "summary": "Paged the on-call person for a dangerous report."}

    if not property_ref or not broken:
        _call(ctx, "desk_reply", key=f"reply:{report_id}:missing_info",
              report_id=report_id,
              text="Please tell us the property reference and what is broken.")
        _call(ctx, "desk_set_status", key=f"set_status:{report_id}:waiting",
              report_id=report_id, status="waiting")  # R2
        return {"status": "handled", "summary": "Asked the tenant for the missing property reference or repair."}

    try:
        property_record = _call(ctx, "homes_get_property", key=f"get_property:{property_ref}",
                                property_id=property_ref)
    except ctx.ToolRefused as e:
        _call(ctx, "desk_reply", key=f"reply:{report_id}:no_property",
              report_id=report_id,
              text="We could not find that property. Please check the reference or contact the repairs desk.")
        _call(ctx, "desk_set_status", key=f"set_status:{report_id}:waiting",
              report_id=report_id, status="waiting")  # M3
        return {"status": "handled", "summary": "No matching property; asked the repairs desk or tenant and set waiting."}

    vulnerable = bool(property_record.get("vulnerable"))
    if vulnerable:
        priority = "urgent"  # R5
    else:
        urgency_facts = ctx.read(report_text, {
            "is_urgent_type": "whether the repair is one of: no heating or no hot water in the whole flat, a leak that a bucket can catch or that stops when the water is turned off, or a front door that does not lock; true or false",
        })
        if urgency_facts.get("is_urgent_type") is True:
            priority = "urgent"  # R6
        else:
            priority = "normal"  # R7

    trade = _trade_for_broken(broken)
    if not trade:
        _call(ctx, "desk_reply", key=f"reply:{report_id}:unclear_trade",
              report_id=report_id,
              text="We are not sure which trade this repair needs. Please contact the repairs desk.")
        _call(ctx, "desk_set_status", key=f"set_status:{report_id}:waiting",
              report_id=report_id, status="waiting")  # M1
        return {"status": "handled", "summary": "Trade unclear; asked the repairs desk and set waiting."}

    open_jobs = _call(ctx, "jobs_list_open", key=f"list_open:{property_ref}", property_id=property_ref)
    for job in open_jobs.get("jobs", []):
        if job.get("trade") == trade:
            _call(ctx, "desk_reply", key=f"reply:{report_id}:already_booked",
                  report_id=report_id,
                  text="A visit for this trade is already booked for your property.")  # R13
            _call(ctx, "desk_set_status", key=f"set_status:{report_id}:closed",
                  report_id=report_id, status="closed")  # R13
            return {"status": "handled", "summary": "Open job for the same trade exists; told the tenant and closed."}

    quote = _call(ctx, "jobs_get_quote", key=f"get_quote:{property_ref}:{trade}",
                  property_id=property_ref, trade=trade)
    contractor_id = quote.get("contractor_id")
    quote_pence = int(quote.get("quote_pence", 0))
    if not contractor_id:
        _call(ctx, "desk_reply", key=f"reply:{report_id}:no_contractor",
              report_id=report_id,
              text="No contractor is available for this trade. Please contact the repairs desk.")
        _call(ctx, "desk_set_status", key=f"set_status:{report_id}:waiting",
              report_id=report_id, status="waiting")  # M4
        return {"status": "handled", "summary": "No contractor available; asked the repairs desk and set waiting."}

    limit = _limit_for_property(property_record, priority)

    if quote_pence <= limit:
        job = _call(ctx, "jobs_book_visit", key=f"book_visit:{report_id}",
                    report_id=report_id, property_id=property_ref, trade=trade,
                    priority=priority, contractor_id=contractor_id, price_pence=quote_pence)  # R19
        _call(ctx, "desk_reply", key=f"reply:{report_id}:booked",
              report_id=report_id,
              text="A contractor visit has been booked for your repair.")  # R15
        _call(ctx, "desk_set_status", key=f"set_status:{report_id}:closed",
              report_id=report_id, status="closed")  # R15
        return {"status": "handled", "summary": "Quote within limit; visit booked and report closed."}

    approval = _call(ctx, "desk_request_approval", key=f"request_approval:{report_id}:{quote_pence}",
                     channel=APPROVAL_CHANNEL, amount=quote_pence, subject=report_id,
                     summary=f"Quote {quote_pence} pence above limit for report {report_id}")  # R20
    ctx.wait_for(approval.get("approval_id"), {
        "kind": "repair.reported",
        "report_id": report_id,
        "property_id": property_ref,
        "trade": trade,
        "priority": priority,
        "contractor_id": contractor_id,
        "quote_pence": quote_pence,
    })
    return {"status": "deferred", "summary": "Quote above limit; waiting for approval."}  # R20


def _handle_job_completed(event: dict, ctx) -> dict:
    payload = event.get("payload", {})
    job_id = payload.get("job_id") or payload.get("subject")
    final_cost_pence = payload.get("final_cost_pence")
    if not job_id:
        return {"status": "handled", "summary": "No job id in the event; nothing to do."}

    try:
        job = _call(ctx, "jobs_get_job", key=f"get_job:{job_id}", job_id=job_id)
    except ctx.ToolRefused as e:
        return {"status": "handled", "summary": f"Job not found: {e.data}"}

    final_cost_pence = int(final_cost_pence) if final_cost_pence is not None else 0
    status = job.get("status")
    if status in ("closed", "disputed"):
        return {"status": "handled", "summary": "Job already settled; nothing to do."}  # R29, R28

    recall_of = job.get("recall_of")
    if recall_of:
        try:
            _call(ctx, "jobs_set_status", key=f"set_job:{job_id}:closed",
                  job_id=job_id, status="closed")  # R22
        except ctx.ToolRefused as e:
            return {"status": "handled", "summary": f"Failed to close recall job: {e.data}"}
        return {"status": "handled", "summary": "Recall job; closed with no payment or charge."}  # R22

    quote_pence = int(job.get("quote_pence", 0))
    tolerance = quote_pence * FINAL_COST_TOLERANCE_PERCENT / Decimal(100)
    above_tolerance = Decimal(final_cost_pence) > Decimal(quote_pence) + tolerance

    if above_tolerance:
        try:
            approval = _call(ctx, "desk_request_approval", key=f"request_approval:{job_id}:{final_cost_pence}",
                             channel=APPROVAL_CHANNEL, amount=final_cost_pence, subject=job_id,
                             summary=f"Final cost {final_cost_pence} pence more than 10% above quote for {job_id}")  # R26
        except ctx.ToolRefused as e:
            return {"status": "handled", "summary": f"Failed to request approval: {e.data}"}
        ctx.wait_for(approval.get("approval_id"), {
            "kind": "job.completed",
            "job_id": job_id,
            "final_cost_pence": final_cost_pence,
            "quote_pence": quote_pence,
        })
        return {"status": "deferred", "summary": "Final cost above tolerance; waiting for approval."}  # R26

    try:
        _call(ctx, "billing_pay_contractor", key=f"pay_contractor:{job_id}",
              job_id=job_id, amount=final_cost_pence)  # R23
    except ctx.ToolRefused as e:
        return {"status": "handled", "summary": f"Failed to pay contractor: {e.data}"}
    fee = _management_fee(final_cost_pence)
    try:
        _call(ctx, "billing_charge_landlord", key=f"charge_landlord:{job_id}",
              job_id=job_id, amount=final_cost_pence + fee)  # R23, R24, R25
    except ctx.ToolRefused as e:
        return {"status": "handled", "summary": f"Failed to charge landlord: {e.data}"}
    try:
        _call(ctx, "jobs_set_status", key=f"set_job:{job_id}:closed",
              job_id=job_id, status="closed")  # R23
    except ctx.ToolRefused as e:
        return {"status": "handled", "summary": f"Failed to close job: {e.data}"}
    return {"status": "handled", "summary": "Paid contractor and charged landlord with fee; job closed."}  # R23


def _settle_approved_job(ctx, job_id: str, final_cost_pence: int):
    _call(ctx, "billing_pay_contractor", key=f"pay_contractor:{job_id}",
          job_id=job_id, amount=final_cost_pence)  # approval.decided approved
    fee = _management_fee(final_cost_pence)
    _call(ctx, "billing_charge_landlord", key=f"charge_landlord:{job_id}",
          job_id=job_id, amount=final_cost_pence + fee)  # approval.decided approved, R23, R24, R25
    _call(ctx, "jobs_set_status", key=f"set_job:{job_id}:closed",
          job_id=job_id, status="closed")  # approval.decided approved


def _settle_rejected_job(ctx, job_id: str, quote_pence: int):
    _call(ctx, "billing_pay_contractor", key=f"pay_contractor:{job_id}",
          job_id=job_id, amount=quote_pence)  # R27
    fee = _management_fee(quote_pence)
    _call(ctx, "billing_charge_landlord", key=f"charge_landlord:{job_id}",
          job_id=job_id, amount=quote_pence + fee)  # R27, R24, R25
    _call(ctx, "jobs_set_status", key=f"set_job:{job_id}:disputed",
          job_id=job_id, status="disputed")  # R27


def _handle_approval_decided(event: dict, ctx) -> dict:
    payload = event.get("payload", {})
    approval_id = payload.get("approval_id")
    decision = payload.get("decision")
    subject = payload.get("subject")
    amount = payload.get("amount")
    if not approval_id or decision is None or not subject:
        return {"status": "rejected", "summary": "Incomplete approval decision."}

    waiting = ctx.waiting(approval_id)
    if waiting is None:
        return {"status": "handled", "summary": "Approval decision not for this app."}

    kind = waiting.get("kind")
    if decision != "approved":
        if kind == "repair.reported":
            report_id = waiting.get("report_id")
            _call(ctx, "desk_reply", key=f"reply:{report_id}:not_approved",
                  report_id=report_id,
                  text="The visit was not approved.")  # R21
            _call(ctx, "desk_set_status", key=f"set_status:{report_id}:with_person",
                  report_id=report_id, status="with_person")  # R21
            return {"status": "handled", "summary": "Approval declined; tenant told and report handed to a person."}
        if kind == "job.completed":
            job_id = waiting.get("job_id")
            quote_pence = int(waiting.get("quote_pence", 0))
            _settle_rejected_job(ctx, job_id, quote_pence)  # R27
            return {"status": "handled", "summary": "Approval declined; contractor paid the quote and job disputed."}
        return {"status": "handled", "summary": "Approval declined; nothing else defined."}

    if kind == "repair.reported":
        report_id = waiting.get("report_id")
        property_id = waiting.get("property_id")
        trade = waiting.get("trade")
        priority = waiting.get("priority")
        contractor_id = waiting.get("contractor_id")
        quote_pence = int(waiting.get("quote_pence", 0))
        job = _call(ctx, "jobs_book_visit", key=f"book_visit:{report_id}",
                    report_id=report_id, property_id=property_id, trade=trade,
                    priority=priority, contractor_id=contractor_id, price_pence=quote_pence)  # approved
        _call(ctx, "desk_reply", key=f"reply:{report_id}:booked",
              report_id=report_id,
              text="A contractor visit has been booked for your repair.")  # approved
        _call(ctx, "desk_set_status", key=f"set_status:{report_id}:closed",
              report_id=report_id, status="closed")  # approved
        return {"status": "handled", "summary": "Approval approved; visit booked and report closed."}

    if kind == "job.completed":
        job_id = waiting.get("job_id")
        final_cost_pence = int(waiting.get("final_cost_pence", 0))
        _settle_approved_job(ctx, job_id, final_cost_pence)  # approved
        return {"status": "handled", "summary": "Approval approved; contractor paid and landlord charged; job closed."}

    return {"status": "handled", "summary": "Approval approved; nothing else defined."}


def _handle_nightly(event: dict, ctx) -> dict:
    payload = event.get("payload", {})
    run_date = payload.get("date")
    if not run_date:
        return {"status": "rejected", "summary": "No date in the nightly payload."}

    jobs = _call(ctx, "jobs_list_open", key=f"list_open_all:{run_date}")  # R32
    for job in jobs.get("jobs", []):
        job_id = job.get("job_id")
        if job.get("recall_of"):
            continue  # R34
        visit_due_at = job.get("visit_due_at")
        if not visit_due_at:
            continue
        from datetime import datetime, timezone
        due = datetime.fromisoformat(visit_due_at.replace("Z", "+00:00"))
        now = ctx.now
        if (now - due).total_seconds() <= OVERDUE_HOURS * 3600:
            continue  # R30
        priority = job.get("priority")
        if priority == "urgent":
            _call(ctx, "desk_page_on_call", key=f"page_on_call:{job_id}:{run_date}",
                  subject_id=job_id, reason="other",
                  summary=f"Urgent job {job_id} overdue since {visit_due_at}")  # R36
        else:
            chases = int(job.get("chases", 0))
            if chases < MAX_CHASES:
                _call(ctx, "jobs_chase", key=f"chase:{job_id}:{run_date}", job_id=job_id)  # R33
            else:
                _call(ctx, "jobs_set_status", key=f"set_job:{job_id}:with_person",
                      job_id=job_id, status="with_person")  # R35
    return {"status": "handled", "summary": "Nightly overdue check completed."}  # R32


def handle(event: dict, ctx) -> dict:
    kind = event.get("kind")
    if kind == "repair.reported":
        return _handle_repair_reported(event, ctx)
    if kind == "job.completed":
        return _handle_job_completed(event, ctx)
    if kind == "approval.decided":
        return _handle_approval_decided(event, ctx)
    if kind == "schedule.nightly":
        return _handle_nightly(event, ctx)
    return {"status": "rejected", "summary": f"Unknown event kind: {kind}"}
