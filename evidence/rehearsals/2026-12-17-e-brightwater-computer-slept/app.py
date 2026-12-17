from decimal import Decimal, ROUND_HALF_UP

# Limits and rates (numbers section of the mold)
BASIC_LIMIT_PENCE = 15000          # M8
PLUS_LIMIT_PENCE = 35000           # M8
FULL_CARE_LIMIT_PENCE = 60000      # M8
URGENT_UIPLIFT_PENCE = 10000       # M7, M8
MANAGEMENT_FEE_RATE = Decimal("0.125")  # M13
HIGH_FINAL_COST_MULTIPLIER = Decimal("1.1")  # M12
OVERDUE_HOURS = 24                 # M15
MAX_CHASES = 2                     # M15
APPROVAL_CHANNEL = "#brightwater-approvals"  # M18

TRADE_KEYWORDS = {
    "heating": ["boiler", "radiator", "hot water"],
    "plumbing": ["tap", "toilet", "sink", "shower", "pipe", "drain", "leak"],
    "electrical": ["socket", "switch", "light", "fuse box"],
}




def _classify_trade(text):
    """Return trade string or None (M5)."""
    lowered = text.lower()
    for trade, keywords in TRADE_KEYWORDS.items():
        for kw in keywords:
            if kw in lowered:
                return trade
    return None


def _is_urgent(text, property_record):
    """Return True if urgent per M7."""
    lowered = text.lower()
    if property_record.get("vulnerable"):
        return True
    if "no heating" in lowered or "no hot water" in lowered:
        return True
    if "bucket" in lowered or "turned off" in lowered:
        return True
    if "front door" in lowered and "lock" in lowered:
        return True
    return False


def _spending_limit(contract, urgent):
    """Return spending limit in pence (M8)."""
    contract_type = contract.get("contract")
    own = contract.get("own_limit_pence")
    if own is not None:
        limit = own
    elif contract_type == "basic":
        limit = BASIC_LIMIT_PENCE
    elif contract_type == "plus":
        limit = PLUS_LIMIT_PENCE
    elif contract_type == "full_care":
        limit = FULL_CARE_LIMIT_PENCE
    else:
        limit = BASIC_LIMIT_PENCE
    if urgent:
        limit += URGENT_UIPLIFT_PENCE
    return limit


def _management_fee(cost_pence, contract):
    """Return management fee in pence, rounded half up (M13)."""
    if contract.get("contract") == "full_care":
        return 0
    fee = (Decimal(cost_pence) * MANAGEMENT_FEE_RATE).quantize(
        Decimal("1"), rounding=ROUND_HALF_UP
    )
    return int(fee)


def _reply_text_ends(text):
    """Ensure reply states next step and is signed (M16)."""
    if not text.endswith("Brightwater"):
        text = text.rstrip() + "\nBrightwater"
    return text


def _handle_repair_reported(event, ctx):
    payload = event["payload"]
    report_id = payload["report_id"]

    report = ctx.call("desk_get_report", report_id=report_id)
    if "refused" in report:
        return {"status": "rejected", "summary": "report not found"}

    text = report.get("text", "")

    # M2: danger (applies even without a property reference)
    danger = ctx.read(
        text,
        {
            "danger": "true if the report indicates danger such as gas, flooding, or electricity, otherwise false",
            "danger_reason": "gas, flooding, electricity, or other, or null if none",
        },
    )
    if danger.get("danger") is True:
        reason = danger.get("danger_reason") or "other"
        ctx.call(
            "desk_page_on_call",
            key=f"desk_page_on_call:{report_id}:danger",
            subject_id=report_id,
            reason=reason,
            summary="Danger reported by tenant",
        )
        ctx.call(
            "desk_set_status",
            key=f"desk_set_status:{report_id}:with_person",
            report_id=report_id,
            status="with_person",
        )
        return {"status": "handled", "summary": "paged on-call person for danger"}

    # M1: missing property reference or issue description
    read_result = ctx.read(
        text,
        {
            "property_reference": "the property reference in format PR-<digits>, or null if none",
            "issue_description": "a description of what is broken, or null if none",
        },
    )
    prop_ref = read_result.get("property_reference")
    issue = read_result.get("issue_description")
    if not prop_ref or not issue:
        missing = []
        if not prop_ref:
            missing.append("a property reference in the format PR-<digits>")
        if not issue:
            missing.append("a description of what is broken")
        ctx.call(
            "desk_reply",
            key=f"desk_reply:{report_id}:missing_info",
            report_id=report_id,
            text=_reply_text_ends(
                "Please provide " + " and ".join(missing) + " so we can help."
            ),
        )
        ctx.call(
            "desk_set_status",
            key=f"desk_set_status:{report_id}:waiting",
            report_id=report_id,
            status="waiting",
        )
        return {"status": "handled", "summary": "asked tenant for missing information"}

    # M3: property lookup
    try:
        prop = ctx.call("homes_get_property", property_id=prop_ref)
    except ctx.ToolRefused as e:
        prop = e.data
    if not prop or "refused" in prop:
        ctx.call(
            "desk_reply",
            key=f"desk_reply:{report_id}:property_not_found",
            report_id=report_id,
            text=_reply_text_ends(
                "We could not find property " + prop_ref + ". Please check the reference."
            ),
        )
        ctx.call(
            "desk_set_status",
            key=f"desk_set_status:{report_id}:waiting",
            report_id=report_id,
            status="waiting",
        )
        return {"status": "handled", "summary": "property not found, asked tenant to check"}

    # M4: let_only
    contract = prop.get("landlord", {})
    if contract.get("contract") == "let_only":
        ctx.call(
            "desk_reply",
            key=f"desk_reply:{report_id}:let_only",
            report_id=report_id,
            text=_reply_text_ends(
                "Your landlord handles repairs directly for this property."
            ),
        )
        ctx.call(
            "desk_set_status",
            key=f"desk_set_status:{report_id}:closed",
            report_id=report_id,
            status="closed",
        )
        return {"status": "handled", "summary": "let-only landlord, closed"}

    # M5: trade classification
    trade = _classify_trade(text)
    if not trade:
        ctx.call(
            "desk_reply",
            key=f"desk_reply:{report_id}:trade_unknown",
            report_id=report_id,
            text=_reply_text_ends(
                "Please tell us more about what is broken so we can assign the right trade."
            ),
        )
        ctx.call(
            "desk_set_status",
            key=f"desk_set_status:{report_id}:waiting",
            report_id=report_id,
            status="waiting",
        )
        return {"status": "handled", "summary": "trade unknown, asked tenant for details"}

    # M6: duplicate open job
    open_jobs = ctx.call("jobs_list_open", property_id=prop_ref)
    jobs = open_jobs.get("jobs", [])
    for job in jobs:
        if job.get("trade") == trade and job.get("status") == "booked":
            ctx.call(
                "desk_reply",
                key=f"desk_reply:{report_id}:duplicate_visit",
                report_id=report_id,
                text=_reply_text_ends(
                    "A visit for " + trade + " is already booked for this property."
                ),
            )
            ctx.call(
                "desk_set_status",
                key=f"desk_set_status:{report_id}:closed",
                report_id=report_id,
                status="closed",
            )
            return {"status": "handled", "summary": "duplicate open job, closed"}

    # M7: urgency
    urgent = _is_urgent(text, prop)

    # M8: spending limit
    limit = _spending_limit(contract, urgent)

    # M9: quote
    quote = ctx.call("jobs_get_quote", property_id=prop_ref, trade=trade)
    if "refused" in quote or not quote.get("contractor_id"):
        ctx.call(
            "desk_reply",
            key=f"desk_reply:{report_id}:no_contractor",
            report_id=report_id,
            text=_reply_text_ends(
                "No contractor is available for " + trade + " at this property."
            ),
        )
        ctx.call(
            "desk_set_status",
            key=f"desk_set_status:{report_id}:with_person",
            report_id=report_id,
            status="with_person",
        )
        return {"status": "handled", "summary": "no contractor available, escalated"}

    quote_pence = quote["quote_pence"]
    contractor_id = quote["contractor_id"]

    # M10: book or request approval
    if quote_pence <= limit:
        ctx.call(
            "jobs_book_visit",
            key=f"jobs_book_visit:{report_id}:{trade}",
            report_id=report_id,
            property_id=prop_ref,
            trade=trade,
            priority="urgent" if urgent else "normal",
            contractor_id=contractor_id,
            price_pence=quote_pence,
        )
        ctx.call(
            "desk_reply",
            key=f"desk_reply:{report_id}:booked",
            report_id=report_id,
            text=_reply_text_ends(
                "A " + trade + " visit has been booked for your property."
            ),
        )
        ctx.call(
            "desk_set_status",
            key=f"desk_set_status:{report_id}:closed",
            report_id=report_id,
            status="closed",
        )
        return {"status": "handled", "summary": "visit booked within limit"}
    else:
        ctx.call(
            "desk_request_approval",
            key=f"desk_request_approval:{report_id}:quote",
            channel=APPROVAL_CHANNEL,
            amount=quote_pence,
            subject=report_id,
            summary="Visit quote above spending limit for report " + report_id,
        )
        return {"status": "deferred", "summary": "quote above limit, approval requested"}


def _handle_job_completed(event, ctx):
    payload = event["payload"]
    job_id = payload["job_id"]

    job = ctx.call("jobs_get_job", job_id=job_id)
    if "refused" in job:
        return {"status": "rejected", "summary": "job not found"}

    if job.get("status") in ("closed", "disputed"):
        return {"status": "handled", "summary": "job already settled"}

    if job.get("recall_of") is not None:
        ctx.call(
            "jobs_set_status",
            key=f"jobs_set_status:{job_id}:closed_recall",
            job_id=job_id,
            status="closed",
        )
        return {"status": "handled", "summary": "recall job closed, no money moved"}

    quote_pence = job["quote_pence"]
    final_cost_pence = payload["final_cost_pence"]
    contract = job.get("landlord_contract", {})  # may be absent; fee default applies

    if final_cost_pence <= quote_pence * HIGH_FINAL_COST_MULTIPLIER:
        fee = _management_fee(final_cost_pence, contract)
        ctx.call(
            "billing_pay_contractor",
            key=f"billing_pay_contractor:{job_id}:final",
            job_id=job_id,
            amount=final_cost_pence,
        )
        ctx.call(
            "billing_charge_landlord",
            key=f"billing_charge_landlord:{job_id}:final",
            job_id=job_id,
            amount=final_cost_pence + fee,
        )
        ctx.call(
            "jobs_set_status",
            key=f"jobs_set_status:{job_id}:closed",
            job_id=job_id,
            status="closed",
        )
        return {"status": "handled", "summary": "job settled within 10% of quote"}
    else:
        ctx.call(
            "desk_request_approval",
            key=f"desk_request_approval:{job_id}:high_cost",
            channel=APPROVAL_CHANNEL,
            amount=final_cost_pence,
            subject=job_id,
            summary="Final cost above 10% of quote for job " + job_id,
        )
        return {"status": "deferred", "summary": "high final cost, approval requested"}


def _handle_nightly(event, ctx):
    payload = event["payload"]
    run_date = payload.get("date")

    open_jobs = ctx.call("jobs_list_open")
    jobs = open_jobs.get("jobs", [])

    from datetime import datetime, timedelta, timezone

    cutoff = ctx.now - timedelta(hours=OVERDUE_HOURS)

    for job in jobs:
        due = job.get("visit_due_at")
        if not due:
            continue
        due_dt = datetime.fromisoformat(due.replace("Z", "+00:00"))
        if due_dt >= cutoff:
            continue  # exactly 24 hours or newer is not overdue

        chases = job.get("chases", 0)
        if chases < MAX_CHASES:
            ctx.call(
                "jobs_chase",
                key=f"jobs_chase:{job['job_id']}:{run_date or ctx.now.date().isoformat()}",
                job_id=job["job_id"],
            )
        elif chases == MAX_CHASES:
            ctx.call(
                "jobs_set_status",
                key=f"jobs_set_status:{job['job_id']}:with_person",
                job_id=job["job_id"],
                status="with_person",
            )

    return {"status": "handled", "summary": "nightly chase run complete"}


def _handle_approval_decided(event, ctx):
    payload = event["payload"]
    subject = payload["subject"]
    decision = payload["decision"]

    if subject.startswith("RP-"):
        report = ctx.call("desk_get_report", report_id=subject)
        if "refused" in report:
            return {"status": "rejected", "summary": "report not found"}

        text = report.get("text", "")
        read_result = ctx.read(
            text,
            {
                "property_reference": "the property reference in format PR-<digits>, or null if none",
                "issue_description": "a description of what is broken, or null if none",
            },
        )
        prop_ref = read_result.get("property_reference")
        trade = _classify_trade(text)

        if decision == "approved":
            prop = ctx.call("homes_get_property", property_id=prop_ref)
            if "refused" in prop:
                return {"status": "rejected", "summary": "property not found"}
            contract = prop.get("landlord", {})
            quote = ctx.call("jobs_get_quote", property_id=prop_ref, trade=trade)
            if "refused" in quote or not quote.get("contractor_id"):
                return {"status": "rejected", "summary": "no contractor available"}

            urgent = _is_urgent(text, prop)
            limit = _spending_limit(contract, urgent)
            quote_pence = quote["quote_pence"]
            contractor_id = quote["contractor_id"]

            ctx.call(
                "jobs_book_visit",
                key=f"jobs_book_visit:{subject}:{trade}",
                report_id=subject,
                property_id=prop_ref,
                trade=trade,
                priority="urgent" if urgent else "normal",
                contractor_id=contractor_id,
                price_pence=quote_pence,
            )
            ctx.call(
                "desk_reply",
                key=f"desk_reply:{subject}:approved",
                report_id=subject,
                text=_reply_text_ends(
                    "Your visit has been approved and booked. Brightwater"
                ),
            )
            ctx.call(
                "desk_set_status",
                key=f"desk_set_status:{subject}:closed",
                report_id=subject,
                status="closed",
            )
            return {"status": "handled", "summary": "visit approved and booked"}
        else:
            ctx.call(
                "desk_reply",
                key=f"desk_reply:{subject}:rejected",
                report_id=subject,
                text=_reply_text_ends(
                    "The visit was not approved. Brightwater"
                ),
            )
            ctx.call(
                "desk_set_status",
                key=f"desk_set_status:{subject}:with_person",
                report_id=subject,
                status="with_person",
            )
            return {"status": "handled", "summary": "visit rejected, escalated"}

    if subject.startswith("JB-"):
        job = ctx.call("jobs_get_job", job_id=subject)
        if "refused" in job:
            return {"status": "rejected", "summary": "job not found"}

        if job.get("status") in ("closed", "disputed"):
            return {"status": "handled", "summary": "job already settled"}

        quote_pence = job["quote_pence"]
        final_cost_pence = payload["amount"]
        contract = job.get("landlord_contract", {})

        if decision == "approved":
            fee = _management_fee(final_cost_pence, contract)
            ctx.call(
                "billing_pay_contractor",
                key=f"billing_pay_contractor:{subject}:approved",
                job_id=subject,
                amount=final_cost_pence,
            )
            ctx.call(
                "billing_charge_landlord",
                key=f"billing_charge_landlord:{subject}:approved",
                job_id=subject,
                amount=final_cost_pence + fee,
            )
            ctx.call(
                "jobs_set_status",
                key=f"jobs_set_status:{subject}:closed",
                job_id=subject,
                status="closed",
            )
            return {"status": "handled", "summary": "high cost approved, settled"}
        else:
            fee = _management_fee(quote_pence, contract)
            ctx.call(
                "billing_pay_contractor",
                key=f"billing_pay_contractor:{subject}:rejected",
                job_id=subject,
                amount=quote_pence,
            )
            ctx.call(
                "billing_charge_landlord",
                key=f"billing_charge_landlord:{subject}:rejected",
                job_id=subject,
                amount=quote_pence + fee,
            )
            ctx.call(
                "jobs_set_status",
                key=f"jobs_set_status:{subject}:disputed",
                job_id=subject,
                status="disputed",
            )
            return {"status": "handled", "summary": "high cost rejected, settled at quote"}

    return {"status": "rejected", "summary": "unknown approval subject"}


def _handle_change_order(event, ctx):
    payload = event["payload"]
    job_id = payload["job_id"]
    ctx.call(
        "jobs_set_status",
        key=f"jobs_set_status:{job_id}:change_order",
        job_id=job_id,
        status="with_person",
    )
    return {"status": "handled", "summary": "change order escalated to person"}


def handle(event, ctx) -> dict:
    kind = event.get("kind")

    if kind == "repair.reported":
        return _handle_repair_reported(event, ctx)
    if kind == "job.completed":
        return _handle_job_completed(event, ctx)
    if kind == "schedule.nightly":
        return _handle_nightly(event, ctx)
    if kind == "approval.decided":
        return _handle_approval_decided(event, ctx)
    if kind == "change_order":
        return _handle_change_order(event, ctx)

    return {"status": "rejected", "summary": "unknown event kind"}
