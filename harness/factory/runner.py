"""Runs one version of a generated app. Standard library only; started with `python -I runner.py <app_dir>`.

It talks to the harness in JSON lines over stdin/stdout. It has no token and no service address: ctx.call asks the
harness, which applies the guardrails. One thread per event, so a slow event does not hold up the others.
"""
import datetime as dt
import decimal
import importlib
import itertools
import json
import queue
import sys
import threading
import traceback

OUT = sys.stdout
sys.stdout = sys.stderr  # print() in an app must not break the pipe
lock, ids, waiting = threading.Lock(), itertools.count(1), {}


def send(msg):
    with lock:
        OUT.write(json.dumps(msg, default=str) + "\n")
        OUT.flush()


class ToolRefused(Exception):
    """The service said no. .data holds its reply."""

    def __init__(self, message, data=None):
        super().__init__(message)
        self.data = data


class ToolDown(BaseException):
    """The service is still failing after the harness's retries. The harness runs the event again. Not an Exception, so that a wide
    `except Exception` in an app cannot turn an outage into "not possible"."""


class Ctx:
    ToolRefused, ToolDown = ToolRefused, ToolDown

    def __init__(self, eid, event):
        self._eid = eid
        self.now = dt.datetime.fromisoformat(str(event.get("virtual_now") or "1970-01-01T00:00:00Z").replace("Z", "+00:00"))

    def _ask(self, op, **kw):
        cid, q = next(ids), queue.Queue()
        waiting[cid] = q
        send({"t": "ask", "eid": self._eid, "cid": cid, "op": op, **kw})
        r = q.get()
        if r.get("down"):
            raise ToolDown(r["down"])
        if r.get("refused"):
            raise ToolRefused(r["refused"], r.get("data"))
        return r.get("value")

    def call(self, tool, key=None, **args):
        return lift(tool, self._ask("call", tool=tool, key=key, args=args))

    def read(self, text, fields):
        return self._ask("read", text=str(text or ""), fields=fields, now=self.now.isoformat())

    def get(self, name, default=None):
        v = self._ask("get", name=name)
        return default if v is None else v

    def put(self, name, value):
        self._ask("put", name=name, value=value)

    def wait_for(self, ref, data):
        self._ask("wait_for", ref=_ref(ref), data=data)

    def waiting(self, ref):
        return self._ask("waiting", ref=_ref(ref))


def lift(tool, reply):
    """The record inside a reply, also at its top level: {"order": {"lines": ..}} answers both r["order"]["lines"] and r.get("lines").
    Rehearsal reh-3p: the app read order.get("lines") off orders_get's {"order": {...}} wrapper, found no lines on any order, and moved no
    money on any ticket; reh-3b read ticket.get("customer") off helpdesk_get_ticket, where it sits in "ticket". Only keys the reply does
    not have already are added, so code written for either shape reads the same values."""
    if not isinstance(reply, dict):
        return reply
    inner = [k for k, v in reply.items() if isinstance(v, dict) and (len(reply) == 1 or str(k).lower().rstrip("s") in str(tool).lower())]
    if not inner:
        return reply
    out = dict(reply)
    for k in inner:
        rec = dict(reply[k])
        # the same field on both levels, empty on one: both read the filled one. Larkspur run 2: helpdesk_get_ticket's words were in the
        # top-level "text" and ticket.text was "", the app read ticket.text, and 0 of 7 checks passed in all 5 rounds
        for k2, v2 in reply.items():
            if k2 != k and rec.get(k2, 0) in ("", None) and k2 in rec and v2 not in ("", None) and not isinstance(v2, (dict, list)):
                rec[k2] = v2
        out[k] = rec
        for k2, v2 in rec.items():
            if out.get(k2) in ("", None) and v2 not in ("", None) or k2 not in out:
                out[k2] = v2
    return out


def _ref(ref):
    """An approval tool answers with an id or with a record that holds one; the decision names only the id.
    k-tallow's app kept the whole record, and all 6 decisions found nothing waiting."""
    if isinstance(ref, dict):
        for k in ("approval_id", "id", "ref", "request_id"):
            if ref.get(k) not in (None, ""):
                return str(ref[k])
    return str(ref)


def work(app, eid, event):
    try:
        r = app.handle(event, Ctx(eid, event))
        if not isinstance(r, dict) or r.get("status") not in ("handled", "deferred", "rejected"):
            raise TypeError(f"handle() must return a dict with status handled, deferred or rejected; got {r!r:.200}")
        send({"t": "done", "eid": eid, "result": {"status": r["status"], "summary": str(r.get("summary", ""))[:500]}})
    except ToolDown as e:
        send({"t": "fail", "eid": eid, "down": True, "error": str(e)})
    except BaseException as e:
        tb = [f"{f.filename.rsplit('/', 1)[-1].rsplit(chr(92), 1)[-1]}:{f.lineno} {f.line}" for f in traceback.extract_tb(e.__traceback__)]
        send({"t": "fail", "eid": eid, "error": f"{type(e).__name__}: {e}"[:400], "where": tb[-4:]})


def fence(app_dir):
    """Keeps a mistaken app away from files, the network and other programs. A fence against mistakes, not a prison for an attacker."""
    import os
    import sysconfig
    ok = [os.path.realpath(p) + os.sep for p in {app_dir, sys.prefix, sys.base_prefix, sysconfig.get_paths()["stdlib"], "/usr/share/zoneinfo",
                                                 "/usr/lib/python3"} if p]
    shut = ("socket.", "subprocess.", "os.system", "os.exec", "os.spawn", "os.posix_spawn", "os.fork", "ctypes.", "os.remove", "os.rename",
            "os.mkdir", "os.rmdir", "shutil.", "os.startfile", "winreg.", "sqlite3.")

    def watch(event, args):
        if event == "open":
            path, mode = args[0], args[1] or "r"
            if isinstance(path, int):
                return
            real = os.path.realpath(os.fsdecode(path))
            if any(c in str(mode) for c in "wax+") or not any(real.startswith(p) for p in ok):
                raise PermissionError("an app may not open files")
        elif event.startswith(shut):
            raise PermissionError(f"an app may not do this: {event}")
    sys.addaudithook(watch)


def main():
    sys.path.insert(0, sys.argv[1])
    fence(sys.argv[1])
    try:
        app = importlib.import_module("app")
        if not callable(getattr(app, "handle", None)):
            raise TypeError("app.py has no handle(event, ctx)")
    except BaseException as e:
        send({"t": "bad", "error": "".join(traceback.format_exception_only(type(e), e)).strip()[:600]})
        return
    send({"t": "ready"})
    for line in sys.stdin:
        m = json.loads(line)
        if m["t"] == "event":
            threading.Thread(target=work, args=(app, m["eid"], m["event"]), daemon=True).start()
        elif m["t"] == "answer":
            q = waiting.pop(m["cid"], None)
            if q:
                q.put(m)
        elif m["t"] == "ping":
            send({"t": "pong", "n": m["n"]})


main()
