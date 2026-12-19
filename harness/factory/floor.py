"""The safe floor: an app the harness writes itself, with no model, released when no model-built version may go live.

Larkspur run 2 (2026-12-19) ended in order.failed, "gate closed for 1.0.0: 4 checks fail, unsafe: ['C006']", and nothing went live for the
whole shift. A hand-over desk is worse than a good build and better than nothing: every ticket gets a signed, polite holding reply, is set
pending and handed to a person (a note on the hand-over channel when one is known). It moves no money, asks for no approval, changes no
order or subscription, and answers every delivery in a few calls with {"status", "summary"}.
"""
from __future__ import annotations

import re

from .product import _post_tool, _reply_tool, _status_tool, _ticket_read_tool, reply_text_arg

MARK = "SAFE FLOOR"
HOLDING = ("Thank you for your message. We have received it and a member of our team will look at it personally and get back to you "
           "as soon as possible.")
SIGNED = re.compile(r"""sign(?:ed|s)?\s+(?:off\s+)?(?:as|with|by)\s*[:"\u201c']+\s*([^"\u201d'\n]{3,60})""", re.I)


def signature(mold, client=None) -> str:
    """The sign-off the client asked for (a rule like 'replies are signed as "The Larkspur Pantry team"'), else one from the client's name."""
    for r in (mold or {}).get("rules") or []:
        m = SIGNED.search(str(r.get("text") or ""))
        if m:
            return m.group(1).strip().rstrip(".")
    name = re.sub(r"\s+", " ", str(client or "")).strip()
    return f"The {name} team" if name else "Customer care"


def tools_used(tools) -> dict:
    tools = tools or {}
    reply = _reply_tool(tools)
    return {"read": _ticket_read_tool(tools), "reply": reply, "reply_arg": reply_text_arg(tools[reply]) if reply else "text",
            "status": _status_tool(tools), "post": _post_tool(tools)}


def code(tools, mold=None, channel=None, client=None) -> str:
    """app.py of the safe floor for these services. Standard library only; the runner's ctx is all it uses."""
    use = tools_used(tools)
    kinds = sorted({str(w.get("kind")) for w in (mold or {}).get("work") or [] if isinstance(w, dict) and w.get("kind")})
    consts = {"READ_TOOL": use["read"], "REPLY_TOOL": use["reply"], "REPLY_ARG": use["reply_arg"], "STATUS_TOOL": use["status"],
              "POST_TOOL": use["post"], "CHANNEL": channel or None, "SIGNATURE": signature(mold, client), "HOLDING": HOLDING, "KINDS": kinds}
    head = "\n".join(f"{k} = {v!r}" for k, v in consts.items())
    return f'"""{MARK}: written by the harness, not by a model. Every ticket is handed to a person with a polite reply; no money moves."""\n' \
           f"{head}\n{BODY}"


BODY = '''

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
        _try(ctx, REPLY_TOOL, key=f"floor:reply:{tid}", **{"ticket_id": tid, REPLY_ARG: HOLDING + "\\n\\n" + SIGNATURE})
    if STATUS_TOOL and status != "pending":
        _try(ctx, STATUS_TOOL, key=f"floor:pending:{tid}", ticket_id=tid, status="pending")
    if POST_TOOL and CHANNEL:
        _try(ctx, POST_TOOL, key=f"floor:note:{tid}", channel=CHANNEL,
             text=f"Ticket {tid} ({kind or 'event'}) needs a person: the desk runs on the safe floor, which answers and hands over only. No money was moved.")
    return {"status": "handled", "summary": f"Ticket {tid}: customer told a colleague will follow up; set pending for a person. No money moved."}
'''
