"""Small parts every rehearsal client uses."""
from __future__ import annotations

S = {"type": "string"}
I = {"type": "integer"}
K = {"idempotency_key": S}


class No(Exception):
    """A service's refusal. The text is the error code the app sees."""


def tool(desc, props, optional=()):
    return {"description": desc, "inputSchema": {"type": "object", "properties": props, "required": [p for p in props if p not in optional],
                                                 "additionalProperties": False}}


def approval(st, live, a):
    """Every client's approval tool works like this. The rehearsal decides later, by shift.decide()."""
    ap = {"approval_id": f"ap_{next(st['seq'])}", "channel": a["channel"], "amount": a["amount"], "subject": a["subject"], "status": "pending"}
    if live:
        st["approvals"].append(dict(ap))
    return ap
