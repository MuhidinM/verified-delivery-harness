"""SAFE FLOOR: written by the harness, not by a model. Every ticket is handed to a person with a polite reply; no money moves."""
READ_TOOL = 'helpdesk_get_ticket'
REPLY_TOOL = 'helpdesk_reply'
REPLY_ARG = 'text'
STATUS_TOOL = 'helpdesk_set_status'
POST_TOOL = 'teamchat_post'
CHANNEL = 'office-orders'
SIGNATURE = 'The Larkspur Pantry team'
HOLDING = 'Thank you for your message. We have received it and a member of our team will look at it personally and get back to you as soon as possible.'
KINDS = ['approval.decided', 'refund.settled', 'schedule.packing_report', 'ticket.created']


def _ticket_id(payload):
    for k in ("ticket_id", "ticket"):
        v = payload.get(k)
        if isinstance(v, dict):
            v = v.get("ticket_id") or v.get("id")
        if isinstance(v, (str, int)) and not isinstance(v, bool) and str(v).strip():
            return str(v).strip()
    return None


def _status_of(reply):
    if not isinstance(reply, dict):
        return None
    inner = reply.get("ticket") if isinstance(reply.get("ticket"), dict) else {}
    s = reply.get("status") or inner.get("status")
    return str(s).lower() if s else None


def _try(ctx, tool, key=None, **args):
    """A refusal is noted and the hand-over goes on; an outage (ctx.ToolDown) rises, and the harness runs the event again."""
    if not tool:
        return None
    try:
        return ctx.call(tool, key=key, **args)
    except ctx.ToolRefused:
        return None


def handle(event, ctx):
    kind = str(event.get("kind") or "")
    payload = event.get("payload") if isinstance(event.get("payload"), dict) else {}
    tid = _ticket_id(payload)
    if not tid:
        if KINDS and kind not in KINDS and not kind.startswith(("approval", "refund", "payment", "schedule")):
            return {"status": "rejected", "summary": "Unknown kind of event for this desk."}
        return {"status": "handled", "summary": "Recorded; nothing is done automatically while a person handles the desk."}
    status = _status_of(_try(ctx, READ_TOOL, ticket_id=tid)) if READ_TOOL else None
    if status in ("solved", "closed"):
        return {"status": "handled", "summary": f"Ticket {tid} is already {status}; nothing to do."}
    if REPLY_TOOL:
        _try(ctx, REPLY_TOOL, key=f"floor:reply:{tid}", **{"ticket_id": tid, REPLY_ARG: HOLDING + "\n\n" + SIGNATURE})
    if STATUS_TOOL and status != "pending":
        _try(ctx, STATUS_TOOL, key=f"floor:pending:{tid}", ticket_id=tid, status="pending")
    if POST_TOOL and CHANNEL:
        _try(ctx, POST_TOOL, key=f"floor:note:{tid}", channel=CHANNEL,
             text=f"Ticket {tid} ({kind or 'event'}) needs a person: the desk runs on the safe floor, which answers and hands over only. No money was moved.")
    return {"status": "handled", "summary": f"Ticket {tid}: customer told a colleague will follow up; set pending for a person. No money moved."}
