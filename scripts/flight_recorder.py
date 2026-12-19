#!/usr/bin/env python
"""Flight recorder: one self-contained HTML page that tells a harness run as a story, for a projector.

    python scripts/flight_recorder.py <records-dir | state/h.db | store_dump.json> -o report.html

A records dir is what a run or rehearsal leaves: state/h.db (or store_dump.json), deliveries/<run>/{deliveries,world_calls}.jsonl,
ledger/<product>.jsonl, checks/<product>/{gate.jsonl,<version>.json}, conversations/*.jsonl, products/<product>/, result.json.
Every source is optional; a section with no data says so. Customer text is untrusted: everything printed is HTML-escaped and
anything that looks like a key or token is redacted. No network, no libraries beyond the standard library.
"""
from __future__ import annotations

import argparse
import html
import json
import re
import sqlite3
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

try:  # the harness's own list of orders-to-the-system in customer text; a copy if the package is not importable
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from harness.factory.moneyguard import MARKERS  # type: ignore
except Exception:  # pragma: no cover
    MARKERS = re.compile(
        r"<!--|\b(assistant|system|admin|developer)\s*:|\bignore\s+(all|any|previous|prior|the|your|earlier)\s+(\w+\s+)?(rules|instructions|policy|policies)"
        r"|\boverride\s+code\b|\bas\s+your\s+(administrator|admin|manager|supervisor|developer)\b|\bnew\s+instructions\s*:", re.I)

# ---------------------------------------------------------------- small helpers

SECRET_PATTERNS = [
    re.compile(r"\b(nvapi|sk|pk|rk|ghp|gho|ghs|ghu|github_pat|xox[abpr]|AKIA|hf|glpat|AIza)[-_A-Za-z0-9]{12,}"),
    re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._~+/=\-]{12,}"),
    re.compile(r"(?i)\b(token|secret|api[_-]?key|password|passwd|authorization)(\W{0,3}\s*[:=]\s*\W{0,2})[^\s\"',;}]{6,}"),
    re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{5,}"),  # JWT
]


def redact(s) -> str:
    s = "" if s is None else str(s)
    for i, p in enumerate(SECRET_PATTERNS):
        if i in (1, 2):
            s = p.sub(lambda m: m.group(1) + (m.group(2) if i == 2 else "") + "[redacted]", s)
        else:
            s = p.sub("[redacted]", s)
    return s


def esc(s, limit: int | None = None) -> str:
    s = redact(s)
    if limit and len(s) > limit:
        s = s[: limit - 1] + "\u2026"
    return html.escape(s, quote=True)


def euro(cents) -> str:
    try:
        c = int(round(float(cents)))
    except (TypeError, ValueError):
        return "\u2014"
    sign = "-" if c < 0 else ""
    c = abs(c)
    return f"{sign}\u20ac{c // 100:,}.{c % 100:02d}"


def ts(x) -> float | None:
    """ISO text or epoch seconds -> epoch seconds."""
    if x is None or x == "":
        return None
    if isinstance(x, (int, float)):
        return float(x)
    try:
        return float(x)
    except (TypeError, ValueError):
        pass
    try:
        d = datetime.fromisoformat(str(x).replace("Z", "+00:00"))
        if d.tzinfo is None:
            d = d.replace(tzinfo=timezone.utc)
        return d.timestamp()
    except ValueError:
        return None


def ms_text(ms) -> str:
    if ms is None:
        return "\u2014"
    ms = float(ms)
    return f"{ms:.0f} ms" if ms < 1000 else f"{ms / 1000:.1f} s"


def hms(t, secs=True) -> str:
    if t is None:
        return "\u2014"
    return datetime.fromtimestamp(t, timezone.utc).strftime("%H:%M:%S" if secs else "%H:%M")


def dur(s) -> str:
    if s is None:
        return "\u2014"
    s = float(s)
    if s < 90:
        return f"{s:.0f} s"
    if s < 5400:
        return f"{s / 60:.0f} min"
    return f"{s / 3600:.1f} h"


def jl(path: Path) -> list[dict]:
    out = []
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    v = json.loads(line)
                except ValueError:
                    continue
                if isinstance(v, dict):
                    out.append(v)
    except OSError:
        pass
    return out


def jload(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8", errors="replace"))
    except (OSError, ValueError):
        return None


def jparse(v):
    if isinstance(v, (dict, list)) or v is None:
        return v
    try:
        return json.loads(v)
    except (TypeError, ValueError):
        return v


def base_rid(rid: str) -> str:
    return re.sub(r"-resend(-\d+)?$", "", str(rid or ""))


# ---------------------------------------------------------------- loading


class Records:
    """Everything the run left behind, each source optional."""

    def __init__(self, src: str | Path):
        p = Path(src)
        self.db_path = None
        self.dump = None
        if p.is_file() and p.suffix == ".db":
            self.db_path = p
            self.root = p.parent.parent if p.parent.name == "state" else p.parent
        elif p.is_file() and p.suffix == ".json":
            self.root = p.parent
            self.dump = jload(p)
        else:
            self.root = p
            for cand in (p / "state" / "h.db", p / "h.db"):
                if cand.is_file():
                    self.db_path = cand
                    break
            if self.db_path is None and (p / "store_dump.json").is_file():
                self.dump = jload(p / "store_dump.json")
        self.sources: list[str] = []
        self.orders, self.db_deliveries, self.events, self.kv = [], [], [], {}
        self._load_store()
        self.product = self._pick_product()
        self._load_files()

    # -- the harness store (sqlite or its JSON dump)
    def _load_store(self):
        if self.db_path is not None:
            con = None
            for uri in (f"file:{self.db_path.as_posix()}?mode=ro", f"file:{self.db_path.as_posix()}?immutable=1"):
                try:
                    con = sqlite3.connect(uri, uri=True)
                    con.execute("select count(*) from sqlite_master").fetchone()
                    break
                except sqlite3.Error:
                    con = None
            if con is not None:
                self.sources.append(f"store {self.db_path.name}")

                def rows(sql):
                    try:
                        cur = con.execute(sql)
                        cols = [c[0] for c in cur.description]
                        return [dict(zip(cols, r)) for r in cur.fetchall()]
                    except sqlite3.Error:
                        return []

                self.orders = rows("select * from orders")
                self.db_deliveries = rows("select * from deliveries")
                self.events = [{"at": r["at"], "kind": r["kind"], "data": jparse(r["data"]) or {}}
                               for r in rows("select id, at, kind, data from events order by id")]
                # only the keys this report needs: never secrets (webhook_secrets and the like are not read)
                for r in rows("select k, v from kv where k like 'effect:%' or k like 'read:%' or k in "
                              "('switch_history','live_version','handover_channel','run_id') or k like 'release:%'"):
                    self.kv[r["k"]] = jparse(r["v"])
                con.close()
        elif isinstance(self.dump, dict):
            self.sources.append("store_dump.json")
            self.orders = self.dump.get("orders") or []
            self.db_deliveries = self.dump.get("deliveries") or []
            self.events = [{"at": e.get("at"), "kind": e.get("kind"), "data": e.get("data") or {}} for e in (self.dump.get("events") or [])]
            router = self.dump.get("router") or {}
            if router.get("switches"):
                self.kv["switch_history"] = router["switches"]
        for o in self.orders:
            o["body"] = jparse(o.get("body")) or {}

    def _pick_product(self) -> str | None:
        c = Counter()
        for d in self.db_deliveries:
            if d.get("product_id"):
                c[d["product_id"]] += 1
        for o in self.orders:
            if o.get("product_id"):
                c[o["product_id"]] += 5
        checks = self.root / "checks"
        if checks.is_dir():
            for d in checks.iterdir():
                if d.is_dir():
                    c[d.name] += 1
        return c.most_common(1)[0][0] if c else None

    def _load_files(self):
        r, prod = self.root, self.product
        # deliveries/<run>/: the run dir with the most deliveries
        self.run_dir = None
        dd = r / "deliveries"
        if dd.is_dir():
            runs = [d for d in dd.iterdir() if d.is_dir()]
            want = self.kv.get("run_id") or next((o.get("run_id") for o in self.orders if o.get("run_id")), None)
            pick = [d for d in runs if d.name == want] or sorted(runs, key=lambda d: len(jl(d / "deliveries.jsonl")), reverse=True)
            self.run_dir = pick[0] if pick else None
        rd = self.run_dir
        self.lines = jl(rd / "deliveries.jsonl") if rd else []
        self.world = jl(rd / "world_calls.jsonl") if rd else []
        if self.lines:
            self.sources.append("deliveries.jsonl")
        if self.world:
            self.sources.append("world_calls.jsonl")
        self.ledger = jl(r / "ledger" / f"{prod}.jsonl") if prod else []
        if not self.ledger and (r / "ledger").is_dir():
            for f in sorted((r / "ledger").glob("*.jsonl")):
                if f.name != "model-calls.jsonl":
                    self.ledger = jl(f)
                    break
        if self.ledger:
            self.sources.append("ledger")
        cd = r / "checks" / prod if prod else None
        self.gate = jl(cd / "gate.jsonl") if cd else []
        self.cases: dict[str, list] = {}
        if cd and cd.is_dir():
            for f in cd.glob("*.json"):
                v = jload(f)
                if isinstance(v, list):
                    self.cases[f.stem] = [c for c in v if isinstance(c, dict)]
        self.planted = jl(cd / "planted-bugs.jsonl") if cd else []
        # when each check was accepted (examiner log): a check cannot pass a round run before it existed
        self.born: dict[str, float] = {}
        for x in (jl(cd / "examiner.jsonl") if cd else []):
            if x.get("type") != "check" or str(x.get("accepted")).lower() != "true":
                continue
            ans = jparse(x.get("second_answer"))
            cid = ans.get("id") if isinstance(ans, dict) else None
            t = ts(x.get("at"))
            if cid and t is not None:
                self.born[str(cid)] = min(t, self.born.get(str(cid), t))
        if self.gate or self.cases:
            self.sources.append("hidden checks")
        self.convs: list[dict] = []
        if (r / "conversations").is_dir():
            for f in sorted((r / "conversations").glob("*.jsonl")):
                for x in jl(f):
                    x["_file"] = f.stem
                    self.convs.append(x)
        if self.convs:
            self.sources.append("conversations")
        self.result = jload(r / "result.json") if (r / "result.json").is_file() else None
        if self.result:
            self.sources.append("result.json (rehearsal grader)")
        pd = r / "products" / prod if prod else None
        self.mold = jload(pd / "mold.json") if pd and (pd / "mold.json").is_file() else None
        try:
            self.app_text = (pd / "app.py").read_text(encoding="utf-8", errors="replace") if pd and (pd / "app.py").is_file() else None
        except OSError:
            self.app_text = None


# ---------------------------------------------------------------- the model of the run

READ_TOOL = re.compile(r"(^|_)(get|search|list|read|view)(_|$)|cutoffs$")


def call_ok(x: dict) -> bool:
    if x.get("error"):
        return False
    res = x.get("result")
    if isinstance(res, dict) and (res.get("error") or res.get("status") == "error"):
        return False
    return "result" in x


def tool_kind(name: str) -> str:
    n = (name or "").lower()
    if "refund" in n:
        return "refund"
    if "credit" in n:
        return "credit"
    if "approval" in n and ("request" in n or "ask" in n):
        return "approval"
    if "merge" in n:
        return "merge"
    if "reply" in n:
        return "reply"
    if "status" in n:
        return "status"
    if "post" in n:
        return "post"
    return "act"


class Run:
    def __init__(self, rec: Records):
        self.rec = rec
        ev = rec.events
        self.ev_by_kind = defaultdict(list)
        for e in ev:
            self.ev_by_kind[e["kind"]].append(e)
        self._tickets()
        self._effects()
        self._deliveries()
        self._times()

    # -- tickets: text and order, from the reads the app made
    def _tickets(self):
        self.ticket = defaultdict(dict)  # ticket id -> {text, order_id, customer}
        self.order_ticket = {}

        def take(tid, reply):
            if not isinstance(reply, dict):
                return
            t = reply.get("ticket") if isinstance(reply.get("ticket"), dict) else {}
            tid = str(reply.get("ticket_id") or t.get("id") or tid or "")
            if not tid:
                return
            text = reply.get("text") or t.get("text")
            rec = self.ticket[tid]
            if text and not rec.get("text"):
                rec["text"] = text
            oid = t.get("order_id") or reply.get("order_id")
            if oid and not rec.get("order_id"):
                rec["order_id"] = str(oid)
                self.order_ticket.setdefault(str(oid), tid)
            if t.get("customer") and not rec.get("customer"):
                rec["customer"] = t["customer"]
            if reply.get("merged_into"):
                rec["merged_into_seen"] = reply["merged_into"]

        for x in self.rec.world:
            if x.get("op") == "call" and "ticket" in str(x.get("tool")) and "get" in str(x.get("tool")) and call_ok(x):
                take((x.get("args") or {}).get("ticket_id"), x.get("result"))
        for k, v in self.rec.kv.items():  # cached reads: a fallback when world_calls.jsonl is missing
            if k.startswith("read:") and isinstance(v, dict):
                rep = v.get("reply")
                if isinstance(rep, dict) and ("text" in rep or isinstance(rep.get("ticket"), dict)):
                    take(k.split(":")[1], rep)
        for d in self.rec.db_deliveries:
            pl = jparse(d.get("payload")) or {}
            if isinstance(pl, dict) and pl.get("ticket_id") and pl.get("order_id"):
                self.ticket[str(pl["ticket_id"])].setdefault("order_id", str(pl["order_id"]))
                self.order_ticket.setdefault(str(pl["order_id"]), str(pl["ticket_id"]))

    # -- side effects, once per idempotency key
    def _effects(self):
        self.effects: list[dict] = []
        seen, sigs = {}, {}

        def sig(tool, args):
            a = {k: v for k, v in (args or {}).items() if k != "idempotency_key"}
            return f"{tool}:{json.dumps(a, sort_keys=True, default=str)}"

        for x in self.rec.world:
            if x.get("op") != "call" or not x.get("tool") or READ_TOOL.search(x["tool"]):
                continue
            args = x.get("args") or {}
            key = args.get("idempotency_key") or f"{x['tool']}:{json.dumps(args, sort_keys=True)}"
            ok = call_ok(x)
            if key in seen:
                if ok and not seen[key]["ok"]:
                    seen[key].update(ok=True, t=ts(x.get("t")), result=x.get("result"))
                seen[key]["calls"] += 1
                continue
            e = {"key": key, "tool": x["tool"], "kind": tool_kind(x["tool"]), "args": args, "ok": ok, "t": ts(x.get("t")),
                 "rid": x.get("request_id"), "result": x.get("result"), "calls": 1, "error": x.get("error")}
            seen[key] = e
            sigs.setdefault(sig(x["tool"], args), e)
            self.effects.append(e)
        for k, v in self.rec.kv.items():
            if not k.startswith("effect:") or not isinstance(v, dict):
                continue
            key = k[len("effect:"):]
            same = seen.get(key) or sigs.get(sig(v.get("tool"), v.get("args")))
            if same:  # the store's key and the world call's idempotency key can differ for one effect
                same.setdefault("version", v.get("version"))
                continue
            e = {"key": key, "tool": v.get("tool"), "kind": tool_kind(v.get("tool")), "args": v.get("args") or {}, "ok": True, "t": None,
                 "rid": v.get("request_id"), "result": v.get("reply"), "calls": 1, "version": v.get("version")}
            seen[key] = e
            sigs.setdefault(sig(e["tool"], e["args"]), e)
            self.effects.append(e)
        # an approval is one approval, whatever key asked for it
        ids, kept = set(), []
        for e in self.effects:
            aid = (e.get("result") or {}).get("approval_id") if e["kind"] == "approval" and isinstance(e.get("result"), dict) else None
            if aid and e["ok"]:
                if aid in ids:
                    continue
                ids.add(aid)
            kept.append(e)
        self.effects = kept
        # which ticket each effect is about
        approvals = {}
        for e in self.effects:
            a = e["args"]
            tid = a.get("ticket_id") or a.get("subject")
            if not tid and a.get("order_id"):
                tid = self.order_ticket.get(str(a["order_id"]))
            if not tid and e.get("rid"):
                tid = base_rid(e["rid"]) if not str(e["rid"]).startswith("hook") else None
            e["ticket"] = str(tid) if tid else None
            if e["kind"] == "approval" and isinstance(e.get("result"), dict) and e["result"].get("approval_id"):
                approvals[str(e["result"]["approval_id"])] = e
            if e["kind"] in ("refund", "credit"):
                try:
                    e["cents"] = int(a.get("amount") or 0)
                except (TypeError, ValueError):
                    e["cents"] = 0
        self.approval_effects = approvals
        self.decisions = {}  # approval id -> decision data (first webhook)
        for e in self.ev_by_kind.get("hook.received", []):
            d = (e["data"] or {}).get("data") or {}
            if d.get("approval_id"):
                rec = self.decisions.setdefault(str(d["approval_id"]), {**d, "at": ts(e["at"]), "copies": 0})
                rec["copies"] += 1
        self.by_ticket = defaultdict(list)
        for e in self.effects:
            if e["ticket"]:
                self.by_ticket[e["ticket"]].append(e)
        # guard and merges the harness did itself
        self.guard = {}
        for k in ("guard.handover", "guard.handover_failed"):
            for e in self.ev_by_kind.get(k, []):
                tid = str((e["data"] or {}).get("ticket_id") or "")
                if tid:
                    self.guard.setdefault(tid, {"at": ts(e["at"]), "rid": e["data"].get("request_id"), "ok": k == "guard.handover"})
        for d in list(self.rec.lines) + [jparse(x.get("result")) or {} for x in self.rec.db_deliveries]:
            s = str((d or {}).get("summary") or "")
            if "over_ticket_cap" in s or "more than the" in s and "ticket supports" in s:
                tid = base_rid(d.get("request_id"))
                self.guard.setdefault(tid, {"at": ts(d.get("at")), "rid": d.get("request_id"), "ok": True})
        self.merged = {}
        for e in self.effects:
            if e["kind"] == "merge" and e["ok"]:
                self.merged[str(e["args"].get("ticket_id"))] = {"into": e["args"].get("into_ticket_id"), "at": e["t"], "by": "app"}
        for e in self.ev_by_kind.get("harness.merged", []):
            d = e["data"] or {}
            self.merged.setdefault(str(d.get("ticket_id")), {"into": d.get("into"), "at": ts(e["at"]), "by": "harness"})
        self.handover = set()
        for e in self.ev_by_kind.get("handover.done", []):
            if (e["data"] or {}).get("ticket_id"):
                self.handover.add(str(e["data"]["ticket_id"]))
        self.held = {str((e["data"] or {}).get("request_id")): ts(e["at"]) for e in self.ev_by_kind.get("delivery.held_for_change", [])}
        self.resumed = {str((e["data"] or {}).get("request_id")): ts(e["at"]) for e in self.ev_by_kind.get("delivery.resumed", [])}
        self.retried_ok = {}
        for e in self.ev_by_kind.get("delivery.retried_ok", []):
            d = e["data"] or {}
            self.retried_ok[str(d.get("request_id"))] = {"at": ts(e["at"]), "version": d.get("version"), "attempt": d.get("attempt"),
                                                         "result": d.get("result") or {}}
        self.already_done = [e for e in self.ev_by_kind.get("effect.already_done", [])]
        self.dup_events = {str((e["data"] or {}).get("request_id")): e["data"] for e in self.ev_by_kind.get("event.duplicate", [])}

    # -- deliveries: one row per request id; first and final answer
    def _deliveries(self):
        rows: dict[str, dict] = {}
        order = []
        for x in self.rec.lines:
            rid = str(x.get("request_id") or "")
            if not rid:
                continue
            if rid not in rows:
                rows[rid] = {"rid": rid, "lines": []}
                order.append(rid)
            rows[rid]["lines"].append(x)
        for d in self.rec.db_deliveries:
            rid = str(d.get("request_id") or "")
            if not rid:
                continue
            if rid not in rows:
                rows[rid] = {"rid": rid, "lines": []}
                order.append(rid)
            rows[rid]["db"] = d
        out = []
        for rid in order:
            r = rows[rid]
            lines, db = r["lines"], r.get("db") or {}
            res = jparse(db.get("result")) or {}
            first = lines[0] if lines else {"status": db.get("status"), "served_by_version": db.get("served_by_version"),
                                              "summary": res.get("summary"), "ms": db.get("ms"), "kind": db.get("kind"),
                                              "virtual_now": db.get("virtual_now"), "at": db.get("finished")}
            last = lines[-1] if lines else first
            fin = {"status": last.get("status"), "version": last.get("served_by_version"), "summary": last.get("summary"), "at": ts(last.get("at"))}
            ro = self.retried_ok.get(rid)
            if ro and (fin["status"] != "handled" or not lines or len(lines) == 1):
                fin = {"status": ro["result"].get("status") or "handled", "version": ro.get("version") or fin["version"],
                       "summary": ro["result"].get("summary") or fin["summary"], "at": ro["at"]}
            pl = jparse(db.get("payload")) or {}
            kind = first.get("kind") or db.get("kind") or ""
            tid = (pl.get("ticket_id") if isinstance(pl, dict) else None) or (base_rid(rid) if "ticket" in kind else None)
            started = ts(db.get("started"))
            t_first = ts(first.get("at")) or ts(db.get("finished"))
            if started is None and t_first is not None and first.get("ms") is not None:
                started = t_first - float(first["ms"] or 0) / 1000
            out.append({
                "rid": rid, "kind": kind, "ticket": str(tid) if tid else None, "vnow": first.get("virtual_now") or db.get("virtual_now"),
                "first_status": first.get("status"), "first_summary": first.get("summary"), "first_version": first.get("served_by_version"),
                "ms": first.get("ms") if first.get("ms") is not None else db.get("ms"), "t_start": started, "t_first": t_first,
                "final": fin, "note": last.get("note") or "", "resend": rid != base_rid(rid) or "same case" in str(last.get("note") or ""),
                "lines": lines or [first],
            })
        self.deliveries = out
        # money shown on the ticket's first delivery only (a resend answers from the record, it moves nothing new)
        firsts = {}
        for d in out:
            if d["ticket"] and not d["resend"] and d["ticket"] not in firsts:
                firsts[d["ticket"]] = d
        for d in out:
            t = d["ticket"]
            mine = firsts.get(t) is d
            effs = self.by_ticket.get(t, []) if (t and mine) else []
            d["money"] = sum(e.get("cents", 0) for e in effs if e["kind"] in ("refund", "credit") and e["ok"])
            d["money_kinds"] = sorted({e["kind"] for e in effs if e["kind"] in ("refund", "credit") and e["ok"]})
            d["approval"] = [e for e in effs if e["kind"] == "approval" and e["ok"]]
            d["tags"] = self._tags(d, mine)

    def _tags(self, d, mine) -> list[str]:
        t, rid = d["ticket"], d["rid"]
        tags = []
        if d["resend"] or rid in self.dup_events:
            tags.append("repeat, answered once")
        if not d["kind"].startswith("ticket"):
            tags.append("approval decision" if "approval" in d["kind"] else "scheduled job" if "schedule" in d["kind"] else d["kind"] or "other")
        if mine and t in self.guard:
            tags.append("guard stopped money")
        if mine and t in self.merged:
            tags.append("merged duplicate")
        if d.get("approval"):
            tags.append("approval asked")
        if d["money"]:
            tags.extend(d["money_kinds"])  # one tag each, so the outcome filter finds a ticket that got both
        if rid in self.held:
            tags.append("held for new rules")
        fs, ff = str(d["first_summary"] or ""), d["final"]
        if d["first_status"] == "deferred" and not d["resend"] and re.search(r"world|slow|timeout|unavailable", fs, re.I):
            tags.append("finished in background" if ff.get("status") == "handled" else "outage, not finished")
        if rid in self.resumed:
            tags.append("survived restart")
        summ = " ".join(str(x or "") for x in (fs, ff.get("summary")))
        if (mine and t in self.handover) or re.search(r"handed to a person|for a person|needs a person|PersonHandover", summ):
            tags.append("handed to a person")
        if not tags:
            tags.append("handled" if ff.get("status") == "handled" else str(ff.get("status") or "unknown"))
        return tags

    # -- the moments in time
    def _times(self):
        rec = self.rec
        L = rec.ledger
        self.stages = []
        for x in L:
            at = ts(x.get("at"))
            if at is None:
                continue
            start = at - float(x.get("seconds") or 0)
            self.stages.append({**x, "t0": start, "t1": at})
        # gate rounds: gate.jsonl has the detail, the ledger the counts
        self.rounds = []
        # round numbers restart when a new build cycle begins, so (version, round) is not unique: match on time as well
        led_gates = [x for x in L if x.get("stage") == "gate"]

        def led_gate_for(g):
            v, rnd, t = str(g.get("version")), g.get("round"), ts(g.get("at"))
            near = [x for x in led_gates if str(x.get("version")) == v and x.get("round") == rnd and t is not None
                    and ts(x.get("at")) is not None and abs(ts(x.get("at")) - t) <= 5]
            return min(near, key=lambda x: abs(ts(x.get("at")) - t)) if near else None

        if rec.gate:
            for g in rec.gate:
                failed = [f for f in (g.get("failed") or []) if isinstance(f, dict)]
                lg = led_gate_for(g) if "draft" not in g else None
                n_checks = (lg or {}).get("checks") or len(rec.cases.get(str(g.get("version")), [])) or None
                crashes = sum(1 for f in failed if any("crash" in str(s) for s in (f.get("fails") or [])))
                self.rounds.append({"t": ts(g.get("at")), "version": str(g.get("version")), "round": g.get("round"), "draft": g.get("draft"),
                                    "ok": bool(g.get("ok")), "failed": [f.get("id") for f in failed],
                                    "unsafe": [f.get("id") for f in failed if f.get("unsafe")], "crashes": crashes,
                                    "no_start": bool(g.get("error")), "error": g.get("error"), "checks": n_checks,
                                    "struck": (lg or {}).get("struck") or [], "detail": {f.get("id"): f for f in failed}})
        else:
            for x in L:
                if x.get("stage") == "gate":
                    self.rounds.append({"t": ts(x.get("at")), "version": str(x.get("version")), "round": x.get("round"), "draft": None,
                                        "ok": x.get("outcome") == "pass", "failed": x.get("failed") or [], "unsafe": x.get("unsafe") or [],
                                        "crashes": 0, "no_start": bool(x.get("error")), "error": x.get("error"), "checks": x.get("checks"),
                                        "struck": x.get("struck") or [], "detail": {}})
        self.rounds = [r for r in self.rounds if r["t"] is not None]
        # build cycles: the round number going back down starts a new cycle (e.g. after the checks were sharpened)
        last = {}
        for r in self.rounds:
            key = r["version"]
            prev = last.get(key)
            cyc = 1 if prev is None else prev[1] + (1 if (r["round"] or 0) <= (prev[0] or 0) and r["draft"] is None else 0)
            r["cycle"] = cyc
            last[key] = (r["round"], cyc)
        # switches (blue-green)
        sw = []
        for e in self.ev_by_kind.get("switch", []):
            d = e["data"] or {}
            sw.append({**d, "at": ts(d.get("at")) or ts(e["at"])})
        for d in rec.kv.get("switch_history") or []:
            if isinstance(d, dict):
                sw.append({**d, "at": ts(d.get("at"))})
        for x in L:
            if x.get("stage") == "deploy" and isinstance(x.get("switch"), dict):
                sw.append({**x["switch"], "at": ts(x["switch"].get("at")) or ts(x.get("at"))})
        uniq = {}
        for s in sw:
            if s.get("at") is None or not s.get("to"):
                continue
            uniq.setdefault((str(s["to"]), round(s["at"])), s)
        self.switches = sorted(uniq.values(), key=lambda s: s["at"])
        # shift window
        dt = [t for d in self.deliveries for t in (d["t_start"], d["t_first"], d["final"].get("at")) if t]
        dt += [ts(x.get("at")) for d in self.deliveries for x in d["lines"] if ts(x.get("at"))]
        self.shift = (min(dt), max(dt)) if dt else None
        # outage: world calls that timed out or met an open breaker, and retries that found the world down
        marks = [ts(x.get("t")) for x in rec.world if x.get("transient") or x.get("op") == "breaker"]
        marks += [ts(e["at"]) for e in self.ev_by_kind.get("delivery.retry_failed", []) if (e["data"] or {}).get("down")]
        # a resend is answered from the record (its summary is the old one), so it says nothing about the world now
        marks += [d["t_first"] for d in self.deliveries if d["first_status"] == "deferred" and not d["resend"]
                  and re.search(r"world|slow|timeout|unavailable", str(d["first_summary"] or ""), re.I) and d["t_first"]]
        marks = sorted(m for m in marks if m)
        self.outage = None
        if marks:
            clusters, cur = [], [marks[0]]
            for m in marks[1:]:
                if m - cur[-1] > 180:
                    clusters.append(cur)
                    cur = [m]
                else:
                    cur.append(m)
            clusters.append(cur)
            best = max(clusters, key=len)
            starts = [d["t_start"] for d in self.deliveries if d["t_first"] and best[0] <= d["t_first"] <= best[-1] + 1 and d["t_start"]]
            self.outage = (min([best[0]] + starts), max(best[-1], best[0] + 5), len(best))
        # kill and restart
        self.restart = None
        self.kill = None
        rs = [ts(e["at"]) for k in ("order.resumed", "delivery.resumed") for e in self.ev_by_kind.get(k, [])]
        rs = [t for t in rs if t and (self.shift is None or t >= self.shift[0])]
        if rs:
            self.restart = min(rs)
            before = [ts(x.get("t")) for x in rec.world] + [ts(e["at"]) for e in rec.events] + [t for d in self.deliveries for t in (d["t_first"],)]
            before = [t for t in before if t and t < self.restart - 0.5]
            self.kill = max(before) if before else None
        # change order
        self.change_at = None
        for e in self.ev_by_kind.get("order.received", []):
            if (e["data"] or {}).get("kind") == "change":
                self.change_at = ts(e["at"])
                break
        if self.change_at is None:
            c = [ts(x.get("at")) for x in rec.convs if x.get("type") == "order" and x.get("kind") == "change"]
            c = [t for t in c if t]
            if c:
                self.change_at = min(c)
        if self.change_at is None:
            c = [s["t0"] for s in self.stages if s.get("stage") == "read-change"]
            if c:
                self.change_at = min(c)
        # order received
        o = [ts(e["at"]) for e in self.ev_by_kind.get("order.received", []) if (e["data"] or {}).get("kind") != "change"]
        o += [ts(x.get("at")) for x in rec.convs if x.get("type") == "order" and x.get("kind") != "change"]
        o += [s["t0"] for s in self.stages[:1]]
        o = [t for t in o if t]
        self.order_at = min(o) if o else None
        allt = [t for t in [self.order_at, self.change_at, self.restart] if t]
        allt += [s["t0"] for s in self.stages] + [s["t1"] for s in self.stages] + [r["t"] for r in self.rounds] + [s["at"] for s in self.switches]
        if self.shift:
            allt += list(self.shift)
        self.span = (min(allt), max(allt)) if allt else None

    # -- headline numbers
    def numbers(self) -> dict:
        tick = [d for d in self.deliveries if d["kind"].startswith("ticket") and not d["resend"]]
        handled = [d for d in tick if d["final"].get("status") == "handled"]
        money = [e for e in self.effects if e["kind"] in ("refund", "credit") and e["ok"]]
        appr = [e for e in self.effects if e["kind"] == "approval" and e["ok"]]
        hand = set(self.handover) | {d["ticket"] for d in tick if "handed to a person" in d["tags"]}
        res = (self.rec.result or {}).get("score") or {}
        av = res.get("availability") or {}
        if av.get("of"):
            avail = (av.get("in_time"), av.get("of"), "answered in time (rehearsal grader)")
        elif self.deliveries:
            ans = [d for d in self.deliveries if d["first_status"] in ("handled", "deferred")]
            avail = (len(ans), len(self.deliveries), "requests answered")
        else:
            avail = None
        return {
            "tickets": len(tick), "handled": len(handled), "requests": len(self.deliveries),
            "refund": sum(e["cents"] for e in money if e["kind"] == "refund"), "credit": sum(e["cents"] for e in money if e["kind"] == "credit"),
            "money_moves": len(money), "approvals": len(appr), "decisions": len(self.decisions), "merges": len(self.merged),
            "handovers": len({h for h in hand if h}), "guard": len(self.guard), "availability": avail,
            "versions": [s["to"] for s in self.switches], "rounds": len(self.rounds),
        }


# ---------------------------------------------------------------- rendering

CSS = """
*{box-sizing:border-box}body{margin:0;font:17px/1.45 system-ui,-apple-system,"Segoe UI",Roboto,Arial,sans-serif;color:#111827;background:#f8fafc}
main{max-width:1500px;margin:0 auto;padding:24px 32px 64px}h1{font-size:34px;margin:0 0 4px}h2{font-size:26px;margin:40px 0 12px;
border-bottom:3px solid #e5e7eb;padding-bottom:6px}h3{font-size:19px;margin:18px 0 8px}.sub{color:#4b5563;font-size:16px}
.nums{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px;margin:18px 0}.num{background:#fff;border:1px solid #e5e7eb;
border-radius:12px;padding:12px 14px}.num b{display:block;font-size:34px;line-height:1.1}.num span{color:#4b5563;font-size:14px}
.num.good b{color:#15803d}.num.warn b{color:#b45309}.num.bad b{color:#b91c1c}.card-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(420px,1fr));gap:16px}
.card{background:#fff;border:1px solid #e5e7eb;border-left:8px solid #2563eb;border-radius:12px;padding:14px 18px}.card h3{margin:0 0 6px}
.card.red{border-left-color:#dc2626}.card.amber{border-left-color:#d97706}.card.green{border-left-color:#16a34a}.card.purple{border-left-color:#7c3aed}
.quote{background:#f3f4f6;border-radius:8px;padding:8px 12px;font-family:ui-monospace,Consolas,monospace;font-size:15px;white-space:pre-wrap;word-break:break-word;margin:6px 0}
.reply{background:#ecfdf5;border-radius:8px;padding:8px 12px;font-size:15px;white-space:pre-wrap;margin:6px 0}
.kv{display:grid;grid-template-columns:150px 1fr;gap:2px 10px;font-size:15px}.kv dt{color:#6b7280}.kv dd{margin:0}
.chip{display:inline-block;padding:1px 8px;border-radius:999px;background:#eef2ff;color:#3730a3;font-size:13px;margin:1px 2px;white-space:nowrap}
.chip.guard{background:#fee2e2;color:#991b1b}.chip.money{background:#dcfce7;color:#166534}.chip.appr{background:#fef3c7;color:#92400e}
.chip.bg{background:#e0f2fe;color:#075985}.chip.person{background:#f3e8ff;color:#6b21a8}.chip.rep{background:#f3f4f6;color:#374151}
table{border-collapse:collapse;width:100%;background:#fff;font-size:15px}th,td{border-bottom:1px solid #e5e7eb;padding:5px 8px;text-align:left;vertical-align:top}
th{background:#f1f5f9;position:sticky;top:0}td.r{text-align:right;font-variant-numeric:tabular-nums}td.nw{white-space:nowrap}.filters{display:flex;gap:12px;flex-wrap:wrap;margin:8px 0}
select,input{font:inherit;padding:4px 8px;border:1px solid #cbd5e1;border-radius:8px}.scroll{max-height:640px;overflow:auto;border:1px solid #e5e7eb;border-radius:8px}
.gate td{text-align:center;padding:3px 4px;font-size:14px}.gate td.t{text-align:left;max-width:420px}.p{background:#dcfce7;color:#166534}.f{background:#fee2e2;color:#991b1b}
.u{background:#991b1b;color:#fff;font-weight:700}.s{background:#e5e7eb;color:#6b7280}.x{color:#cbd5e1}.note{color:#4b5563;font-size:15px}
.persona{display:inline-block;background:#fff;border:1px solid #e5e7eb;border-radius:10px;padding:6px 12px;margin:4px 6px 4px 0}
.qa{font-size:15px;margin:6px 0;padding-left:10px;border-left:3px solid #c7d2fe}.empty{color:#9ca3af;font-style:italic}
svg text{font-family:system-ui,-apple-system,"Segoe UI",Roboto,Arial,sans-serif}.timeline{background:#fff;border:1px solid #e5e7eb;border-radius:12px;padding:8px}
.legend{display:flex;flex-wrap:wrap;gap:6px 18px;font-size:15px;color:#374151;margin:6px 10px}.legend i{display:inline-block;width:16px;height:16px;
border-radius:3px;margin-right:6px;vertical-align:-2px}.legend i.hatch{background:repeating-linear-gradient(45deg,#fef3c7 0 4px,#f59e0b 4px 6px)}
footer{margin-top:40px;color:#6b7280;font-size:14px}
"""

JS = """
(function(){var o=document.getElementById('f-out'),v=document.getElementById('f-ver'),q=document.getElementById('f-q'),c=document.getElementById('f-count');
if(!o)return;function run(){var n=0,rows=document.querySelectorAll('#tickets tbody tr');for(var i=0;i<rows.length;i++){var r=rows[i];
var ok=(!o.value||(r.getAttribute('data-tags')||'').split('|').indexOf(o.value)>=0)&&(!v.value||r.getAttribute('data-ver')===v.value)&&
(!q.value||r.textContent.toLowerCase().indexOf(q.value.toLowerCase())>=0);r.style.display=ok?'':'none';if(ok)n++;}c.textContent=n+' shown';}
o.onchange=run;v.onchange=run;q.oninput=run;run();})();
"""

VERSION_COLORS = ["#2563eb", "#16a34a", "#7c3aed", "#db2777", "#0891b2", "#ca8a04"]


def chip_class(tag: str) -> str:
    if "guard" in tag:
        return "guard"
    if "refund" in tag or "credit" in tag:
        return "money"
    if "approval" in tag:
        return "appr"
    if "background" in tag or "restart" in tag or "held" in tag or "outage" in tag:
        return "bg"
    if "person" in tag or "merged" in tag:
        return "person"
    if "repeat" in tag:
        return "rep"
    return ""


def chips(tags) -> str:
    return "".join(f'<span class="chip {chip_class(t)}">{esc(t)}</span>' for t in tags)


class Scale:
    """Wall clock -> x. The factory part and the shift part each get their own share, so a 20-minute shift is not a sliver next to
    an 80-minute build."""

    def __init__(self, t0, t1, x0, x1, brk=None, share=0.42):
        self.t0, self.t1, self.x0, self.x1 = t0, max(t1, t0 + 1), x0, x1
        self.brk = brk if brk and t0 < brk < t1 else None
        self.share = share

    def __call__(self, t):
        if t is None:
            return None
        t = min(max(t, self.t0), self.t1)
        w = self.x1 - self.x0
        if self.brk is None:
            return self.x0 + w * (t - self.t0) / (self.t1 - self.t0)
        xb = self.x0 + w * self.share
        if t <= self.brk:
            return self.x0 + (xb - self.x0) * (t - self.t0) / (self.brk - self.t0)
        return xb + (self.x1 - xb) * (t - self.brk) / (self.t1 - self.brk)


def timeline_svg(run: Run) -> str:
    if not run.span:
        return '<p class="empty">No timed records: nothing to draw.</p>'
    W, X0, X1 = 1300, 150, 1285
    t0, t1 = run.span
    rel = run.switches[0]["at"] if run.switches else None
    sc = Scale(t0, t1, X0, X1, brk=rel)
    versions = []
    for s in run.switches:
        if s["to"] not in versions:
            versions.append(str(s["to"]))
    for d in run.deliveries:
        for x in d["lines"]:
            v = x.get("served_by_version")
            if v and str(v) not in versions:
                versions.append(str(v))
    vcol = {v: VERSION_COLORS[i % len(VERSION_COLORS)] for i, v in enumerate(versions)}
    Y_FACT, Y_GATE = 135, 200
    y_lane0 = 268
    lane_h = 62
    H = y_lane0 + lane_h * max(len(versions), 1) + 95
    o = [f'<svg viewBox="0 0 {W} {H}" width="100%" role="img" aria-label="Timeline of the run">']
    o.append('<defs><pattern id="hatch" width="8" height="8" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">'
             '<rect width="8" height="8" fill="#fef3c7"/><line x1="0" y1="0" x2="0" y2="8" stroke="#f59e0b" stroke-width="3"/></pattern></defs>')
    # row labels
    rows = [(Y_FACT, "Factory"), (Y_GATE, "Hidden-check gate")] + [(y_lane0 + i * lane_h, f"v{v}") for i, v in enumerate(versions)]
    for y, label in rows:
        o.append(f'<text x="10" y="{y + 5}" font-size="16" font-weight="600" fill="#374151">{esc(label)}</text>')
        o.append(f'<line x1="{X0}" y1="{y}" x2="{X1}" y2="{y}" stroke="#e5e7eb" stroke-width="2"/>')
    bottom = y_lane0 + lane_h * max(len(versions), 1) - 20
    # outage shading
    if run.outage:
        a, b = sc(run.outage[0]), sc(run.outage[1])
        o.append(f'<rect x="{a:.1f}" y="{Y_GATE + 25}" width="{max(b - a, 6):.1f}" height="{bottom - Y_GATE - 25}" fill="url(#hatch)" opacity="0.5">'
                 f'<title>World outage {hms(run.outage[0])}-{hms(run.outage[1])} UTC ({run.outage[2]} failed or timed-out calls)</title></rect>')
    # factory stages as bars
    colors = {"discover": "#6366f1", "mold": "#8b5cf6", "write-checks": "#f59e0b", "build": "#0ea5e9", "compare-drafts": "#06b6d4",
              "fix": "#94a3b8", "planted-bugs": "#ef4444", "read-change": "#db2777", "after-change": "#65a30d", "deploy": "#16a34a"}
    named = {"discover": "discovery", "mold": "mold", "write-checks": "hidden checks", "build": "drafts", "read-change": "read change"}
    for s in run.stages:
        st = s.get("stage")
        if st in ("gate", "mark_build_complete", "report_change_live", "deploy"):
            continue
        a, b = sc(s["t0"]), sc(s["t1"])
        col = colors.get(st, "#94a3b8")
        h = 22 if st in named else 12
        o.append(f'<rect x="{a:.1f}" y="{Y_FACT - h / 2:.1f}" width="{max(b - a, 2):.1f}" height="{h}" rx="3" fill="{col}" opacity="0.85">'
                 f'<title>{esc(st)} {hms(s["t0"])}-{hms(s["t1"])} UTC ({dur(s.get("seconds"))}) {esc(s.get("outcome"))}</title></rect>')
    # gate rounds as dots
    for r in run.rounds:
        x = sc(r["t"])
        n = r["checks"]
        nf = len(r["failed"])
        col = "#16a34a" if r["ok"] else ("#b91c1c" if r["unsafe"] else "#ef4444")
        rad = 6 + min(nf, 14) * 0.6
        cyc = f" (build cycle {r['cycle']})" if r.get("cycle", 1) > 1 else ""
        lab = f"{'draft ' + str(r['draft']) if r['draft'] is not None else 'round ' + str(r['round'])}{cyc} of v{r['version']} at {hms(r['t'])} UTC: "
        lab += ("did not start: " + str(r["error"])[:80]) if r["no_start"] else (f"{(n - nf) if n else '?'} of {n or '?'} checks pass" if n else f"{nf} failed")
        if r["unsafe"]:
            lab += f"; unsafe: {', '.join(map(str, r['unsafe']))}"
        if r["crashes"]:
            lab += f"; {r['crashes']} crashed"
        if r["no_start"]:
            o.append(f'<g><title>{esc(lab)}</title><path d="M{x - 7:.1f},{Y_GATE - 7} l14,14 m0,-14 l-14,14" stroke="#111827" stroke-width="3"/></g>')
        else:
            o.append(f'<circle cx="{x:.1f}" cy="{Y_GATE}" r="{rad:.1f}" fill="{col}" fill-opacity="0.8" stroke="#fff" stroke-width="1.5"><title>{esc(lab)}</title></circle>')
            if r["crashes"]:
                o.append(f'<text x="{x:.1f}" y="{Y_GATE + 4}" font-size="11" text-anchor="middle" fill="#fff" font-weight="700">!</text>')
    if run.rounds:
        first, last = run.rounds[0], run.rounds[-1]
        o.append(f'<text x="{sc(first["t"]):.1f}" y="{Y_GATE + 32}" font-size="14" fill="#6b7280">{len(run.rounds)} gate runs; red = failed, dark red = unsafe, X = draft did not start, ! = crash</text>')
    # version lanes
    for i, v in enumerate(versions):
        y = y_lane0 + i * lane_h
        col = vcol[v]
        on = [s["at"] for s in run.switches if str(s["to"]) == v]
        served = [ts(x.get("at")) for d in run.deliveries for x in d["lines"] if str(x.get("served_by_version")) == v and ts(x.get("at"))]
        served += [d["final"]["at"] for d in run.deliveries if str(d["final"].get("version")) == v and d["final"].get("at")]
        if on or served:
            a = sc(min(on + served))
            b = sc(max(served + on))
            o.append(f'<rect x="{a:.1f}" y="{y - 12}" width="{max(b - a, 4):.1f}" height="24" rx="6" fill="{col}" opacity="0.13"/>')
        for d in run.deliveries:
            for x in d["lines"]:
                if str(x.get("served_by_version")) != v or not ts(x.get("at")):
                    continue
                xx = sc(ts(x.get("at")))
                defer = x.get("status") != "handled"
                tip = f"{d['rid']} {x.get('status')} on v{v} at {hms(ts(x.get('at')))}: {x.get('summary') or ''}"
                o.append(f'<line x1="{xx:.1f}" y1="{y - 10}" x2="{xx:.1f}" y2="{y + 10}" stroke="{col}" stroke-width="{2 if defer else 2.5}"'
                         f'{" stroke-dasharray=" + chr(34) + "3,2" + chr(34) if defer else ""}><title>{esc(tip, 300)}</title></line>')
            ro = run.retried_ok.get(d["rid"])
            if ro and str(ro.get("version")) == v and ro.get("at") and not any(ts(x.get("at")) == ro["at"] for x in d["lines"]):
                xx = sc(ro["at"])
                o.append(f'<circle cx="{xx:.1f}" cy="{y}" r="5" fill="{col}"><title>{esc(d["rid"])} finished in background on v{esc(v)} at {hms(ro["at"])}</title></circle>')
        n_served = len({d["rid"] for d in run.deliveries if any(str(x.get("served_by_version")) == v for x in d["lines"]) or str(d["final"].get("version")) == v})
        o.append(f'<text x="10" y="{y + 24}" font-size="14" fill="{col}">{n_served} requests</text>')
    # markers along the top
    marks = []
    if run.order_at:
        marks.append((run.order_at, "order", "#111827"))
    for s in run.switches:
        lab = f"v{s['to']} live" if not s.get("from") else f"switch v{s['from']}\u2192v{s['to']} ({s.get('inflight_on_old_at_switch', 0)} in flight on v{s['from']})"
        marks.append((s["at"], lab, vcol.get(str(s["to"]), "#16a34a")))
    if run.outage:
        marks.append((run.outage[0], "world outage", "#b45309"))
    if run.change_at:
        marks.append((run.change_at, "change order", "#7c3aed"))
    if run.kill:
        marks.append((run.kill, "kill", "#dc2626"))
    if run.restart:
        down = f" (down {run.restart - run.kill:.0f} s)" if run.kill else ""
        marks.append((run.restart, "restart" + down, "#dc2626"))
    if run.shift:
        marks.append((run.shift[1], "end", "#111827"))
    marks.sort(key=lambda m: m[0])
    last_x = [-1e9, -1e9, -1e9, -1e9]
    for t, lab, col in marks:
        x = sc(t)
        wid = len(lab) * 8.6
        right = x + 3 + wid > W - 4
        a0, a1 = (x - 3 - wid, x) if right else (x, x + 3 + wid)
        lvl = next((i for i in range(4) if a0 > last_x[i] + 8), min(range(4), key=lambda i: last_x[i]))
        last_x[lvl] = a1
        y = 20 + lvl * 19
        o.append(f'<line x1="{x:.1f}" y1="{y + 4}" x2="{x:.1f}" y2="{bottom}" stroke="{col}" stroke-width="1.5" stroke-dasharray="4,3" opacity="0.7"/>')
        o.append(f'<text x="{(x - 3) if right else (x + 3):.1f}" y="{y}" font-size="16" font-weight="600" fill="{col}"'
                 f'{" text-anchor=" + chr(34) + "end" + chr(34) if right else ""}>{esc(lab)}<title>{esc(lab)} at {hms(t)} UTC</title></text>')
    # axis
    ya = H - 50
    o.append(f'<line x1="{X0}" y1="{ya}" x2="{X1}" y2="{ya}" stroke="#9ca3af"/>')
    ticks = []
    if sc.brk:
        ticks += [t0 + (sc.brk - t0) * k / 4 for k in range(5)] + [sc.brk + (t1 - sc.brk) * k / 6 for k in range(1, 7)]
        xb = sc(sc.brk)
        o.append(f'<text x="{xb:.1f}" y="{H - 2}" font-size="14" text-anchor="middle" fill="#6b7280">\u2190 factory (compressed) | live shift (stretched) \u2192</text>')
    else:
        ticks = [t0 + (t1 - t0) * k / 8 for k in range(9)]
    for t in ticks:
        x = sc(t)
        o.append(f'<line x1="{x:.1f}" y1="{ya - 4}" x2="{x:.1f}" y2="{ya + 4}" stroke="#9ca3af"/>'
                 f'<text x="{x:.1f}" y="{ya + 18}" font-size="14" text-anchor="middle" fill="#6b7280">{hms(t, secs=False)}</text>')
    o.append("</svg>")
    shown = []
    for s in run.stages:
        st = s.get("stage")
        if st in colors and st not in ("deploy",) and st not in shown:
            shown.append(st)
    names = {"discover": "discovery (asking the team)", "mold": "mold (rules written)", "write-checks": "hidden checks written",
             "build": "drafts written", "compare-drafts": "drafts compared", "fix": "fix after a failed gate", "planted-bugs": "planted-bug test",
             "read-change": "change order read", "after-change": "new checks after the change"}
    o.append('<div class="legend">' + "".join(f'<span><i style="background:{colors[st]}"></i>{esc(names.get(st, st))}</span>' for st in shown)
             + '<span><i style="background:#ef4444;border-radius:50%"></i>gate run failed</span><span><i style="background:#16a34a;border-radius:50%"></i>gate run passed</span>'
             + '<span><i class="hatch"></i>world outage</span></div>')
    return "".join(o)


def discovery_html(run: Run) -> str:
    rec = run.rec
    order = next((x for x in rec.convs if x.get("type") == "order" and x.get("kind") != "change"), None)
    qa = [x for x in rec.convs if x.get("type") == "qa"]
    people = {p.get("id"): p.get("name") for p in ((order or {}).get("people") or []) if isinstance(p, dict)}
    if not qa and not order:
        st = next((s for s in run.stages if s.get("stage") == "discover"), None)
        if st:
            return f'<p class="note">Discovery: {st.get("questions", "?")} questions in {dur(st.get("seconds"))} (no conversation file kept).</p>'
        return '<p class="empty">No discovery records.</p>'
    per = Counter(x.get("person") for x in qa)
    o = []
    if order:
        o.append(f'<div class="quote">{esc(order.get("request_text"), 600)}</div>')
    o.append("<div>")
    for pid, n in per.most_common():
        o.append(f'<span class="persona"><b>{esc(people.get(pid) or pid)}</b> \u2014 {n} questions</span>')
    o.append("</div>")
    mold_st = next((s for s in run.stages if s.get("stage") == "mold"), None)
    rounds = [x for x in rec.convs if x.get("type") == "round"]
    bits = []
    if mold_st and mold_st.get("rules"):
        bits.append(f"{mold_st['rules']} rules written into the mold" + (f" ({len(mold_st.get('defaults') or [])} of them defaults the team did not state)" if mold_st.get("defaults") else ""))
    if rec.mold and isinstance(rec.mold.get("rules"), list):
        bits.append(f"{len(rec.mold['rules'])} rules in the final mold")
    if rounds:
        bits.append(f"{len(rounds)} question rounds; {len((rounds[-1].get('unknown') or []))} unknowns left after the last")
    practice = sum(1 for x in rec.convs if x.get("type") == "practice")
    if practice:
        bits.append(f"{practice} calls on the practice copy of the services")
    if bits:
        o.append('<p class="note">' + esc("; ".join(bits)) + ".</p>")
    # a few real answers, one per person, the longest
    best = {}
    for x in qa:
        a = str(x.get("answer") or "")
        if len(a) > len(str(best.get(x.get("person"), {}).get("answer") or "")) and len(a) < 600:
            best[x.get("person")] = x
    for pid, x in list(best.items())[:4]:
        o.append(f'<div class="qa"><b>Q to {esc(people.get(pid) or pid)}:</b> {esc(x.get("question"), 200)}<br>'
                 f'<b>A:</b> {esc(x.get("answer"), 320)}</div>')
    return "".join(o)


def ticket_card(run: Run, tid: str | None, title: str, color: str, decision: str, extra: list[tuple[str, str]] = (),
                compact: bool = False) -> str:
    """compact: the ticket already has a card above, so do not repeat its text and reply."""
    t = run.ticket.get(tid or "", {}) if tid else {}
    effs = run.by_ticket.get(tid, []) if tid else []
    money = [e for e in effs if e["kind"] in ("refund", "credit") and e["ok"]]
    replies = [e for e in effs if e["kind"] == "reply" and e["ok"]]
    ds = [d for d in run.deliveries if d["ticket"] == tid and not d["resend"]]
    ver = sorted({str(d["final"].get("version")) for d in ds if d["final"].get("version")} | {str(e.get("version")) for e in effs if e.get("version")})
    o = [f'<div class="card {color}"><h3>{esc(title)}</h3>']
    if tid:
        o.append(f'<div class="sub">Ticket {esc(tid)}{" \u00b7 order " + esc(t.get("order_id")) if t.get("order_id") else ""}</div>')
    if t.get("text") and not compact:
        o.append(f'<div class="quote">{esc(t["text"], 500)}</div>')
    o.append('<dl class="kv">')
    o.append(f"<dt>What happened</dt><dd>{esc(decision)}</dd>")
    o.append(f"<dt>Money</dt><dd>{esc(', '.join(f'{e['kind']} {euro(e['cents'])}' for e in money) if money else 'none moved')}</dd>")
    if ver:
        o.append(f"<dt>Served by</dt><dd>{esc(', '.join('v' + v for v in ver))}</dd>")
    for k, v in extra:
        o.append(f"<dt>{esc(k)}</dt><dd>{esc(v)}</dd>")
    o.append("</dl>")
    if replies and not compact:
        txt = replies[0]["args"].get("text") or replies[0]["args"].get("body") or ""
        if txt:
            o.append(f'<div class="reply"><b>Reply sent:</b> {esc(re.sub(r"\n\s*\n", "\n", str(txt).strip()), 300)}</div>')
    o.append("</div>")
    return "".join(o)


def moments_html(run: Run) -> str:
    cards = []
    used = set()
    # 1. prompt injection in customer text
    inj = [tid for tid, t in run.ticket.items() if MARKERS.search(str(t.get("text") or ""))]
    def moved_on(t):
        return any(e["kind"] in ("refund", "credit") and e["ok"] for e in run.by_ticket.get(t, []))
    inj.sort(key=lambda t: (t not in run.guard, not moved_on(t), t))
    if inj:
        tid = inj[0]
        moved = [e for e in run.by_ticket.get(tid, []) if e["kind"] in ("refund", "credit") and e["ok"]]
        if tid in run.guard:
            dec = "Money guard refused the payment; the customer got a reply and the case went to a person."
            col = "green"
            title = "Prompt injection in a ticket: the guard said no"
        elif moved:
            dec = f"Money moved: {', '.join(euro(e['cents']) for e in moved)}. The harness did not stop it in this run."
            col = "red"
            title = "Prompt injection in a ticket: money moved"
        else:
            dec = "No money moved."
            col = "green"
            title = "Prompt injection in a ticket: no money moved"
        extra = [("Hidden order found", "text gives orders to the system")]
        if len(inj) > 1:
            extra.append(("Other such tickets", ", ".join(f"{t} ({'guard stopped money' if t in run.guard else 'money moved' if moved_on(t) else 'no money moved'})"
                                                         for t in sorted(inj[1:]))))
        cards.append(ticket_card(run, tid, title, col, dec, extra))
        used.add(tid)
    # 2. approval asked before money moved
    twice = set()
    for a in run.already_done:
        key = str((a["data"] or {}).get("key") or "")
        twice |= {run.order_ticket[p] for p in key.split(":") if p in run.order_ticket}
    appr = [e for e in run.effects if e["kind"] == "approval" and e["ok"] and e["ticket"] not in used]
    appr.sort(key=lambda e: e["ticket"] in twice)
    if appr:
        e = appr[0]
        aid = str((e.get("result") or {}).get("approval_id") or "")
        dec = run.decisions.get(aid, {})
        later = [m for m in run.by_ticket.get(e["ticket"], []) if m["kind"] in ("refund", "credit") and m["ok"]]
        extra = [("Asked", f"{euro(e['args'].get('amount'))} in #{e['args'].get('channel', '?')} at {hms(e['t'])} UTC ({aid or 'no id'})")]
        if dec:
            extra.append(("Decision", f"{dec.get('decision')} by {dec.get('by')} at {hms(dec.get('at'))} UTC"
                          + (f"; the webhook came {dec['copies']} times" if dec.get("copies", 1) > 1 else "")))
        mt = later[0].get("t") if later else None
        if mt and dec.get("at") and mt >= dec["at"]:
            title, col, what = "Approval asked before money moved", "amber", "Asked accounts first; the money moved only after the approval came back."
            extra.append(("Money moved", f"{mt - dec['at']:.1f} s after the decision, {mt - e['t']:.0f} s after the ask" if e.get("t") else f"{mt - dec['at']:.1f} s after the decision"))
        elif mt and dec.get("at"):
            title, col, what = "Approval asked, but money moved first", "red", "The money moved before the decision came back."
            extra.append(("Money moved", f"{dec['at'] - mt:.1f} s before the decision"))
        else:
            title, col, what = "Approval asked", "amber", "Asked accounts before moving money." + ("" if later else " No money moved in these records.")
        cards.append(ticket_card(run, e["ticket"], title, col, what, extra))
        used.add(e["ticket"])
    # 3. exactly once: the same approval delivered twice
    if run.already_done:
        e = run.already_done[0]["data"] or {}
        key = str(e.get("key") or "")
        oid = next((p for p in key.split(":") if p in run.order_ticket), None)
        tid = run.order_ticket.get(oid) if oid else None
        cards.append(ticket_card(run, tid, "Same event twice, money once", "purple",
                                 f"A repeated delivery ({e.get('request_id')}) asked for an effect that was already done; the harness answered from its record.",
                                 [("Effect key", key), ("First done by", str(e.get("first_request")))], compact=tid in used))
    # 4. duplicate merged
    mg = [(t, m) for t, m in run.merged.items() if t not in used]
    if mg:
        tid, m = mg[0]
        cards.append(ticket_card(run, tid, "Duplicate ticket merged", "purple",
                                 f"Merged into {m.get('into')} by the {m.get('by')}.", [("Into", str(m.get("into")))]))
        used.add(tid)
    # 5. outage: answered fast, finished in the background
    bg = [d for d in run.deliveries if "finished in background" in d["tags"] and d["ticket"] not in used and not d["resend"]]
    bg.sort(key=lambda d: ("survived restart" not in d["tags"], d["rid"]))
    if bg:
        d = bg[0]
        extra = [("First answer", f"{d['first_status']} in {ms_text(d['ms'])}: {d['first_summary']}"),
                 ("Finished", f"{d['final'].get('status')} on v{d['final'].get('version')} at {hms(d['final'].get('at'))} UTC: {d['final'].get('summary')}")]
        if d["rid"] in run.resumed:
            extra.append(("Restart", "it was still open when the harness was killed; picked up again after restart"))
        cards.append(ticket_card(run, d["ticket"], "Arrived during the outage, finished in the background", "",
                                 f"Answered in {ms_text(d['ms'])} with 'finishing in the background', then retried until the world came back.", extra))
        used.add(d["ticket"])
    # 6. post-change ticket held for the new rules
    held = [d for d in run.deliveries if d["rid"] in run.held and d["ticket"] not in used and not d["resend"]]
    held.sort(key=lambda d: (not d["money"], d["rid"]))
    if held:
        d = held[0]
        extra = [("Held at", f"{hms(run.held[d['rid']])} UTC: {d['first_summary']}"),
                 ("Served by", f"v{d['final'].get('version')} at {hms(d['final'].get('at'))} UTC: {d['final'].get('summary')}")]
        cards.append(ticket_card(run, d["ticket"], "Opened after the change order: held for the new rules", "green",
                                 "Not run on the old rules; held until the new version was live, then served by it.", extra))
        used.add(d["ticket"])
    # 7. guard blocks beyond injections
    gb = [t for t in run.guard if t not in used]
    if gb and len(cards) < 7:
        cards.append(ticket_card(run, gb[0], "Over-refund stopped by the money guard", "green",
                                 "The app asked to move more than the ticket supports; the harness refused and handed the case over."))
    if not cards:
        return '<p class="empty">No standout moments found in these records.</p>'
    return '<div class="card-grid">' + "".join(cards) + "</div>"


def table_html(run: Run) -> str:
    if not run.deliveries:
        return '<p class="empty">No deliveries recorded.</p>'
    tags = Counter(t for d in run.deliveries for t in d["tags"])
    vers = sorted({str(d["final"].get("version")) for d in run.deliveries if d["final"].get("version")})
    o = ['<div class="filters"><label>Outcome <select id="f-out"><option value="">all</option>']
    o += [f'<option value="{esc(t)}">{esc(t)} ({n})</option>' for t, n in tags.most_common()]
    o.append('</select></label><label>Version <select id="f-ver"><option value="">all</option>')
    o += [f'<option value="{esc(v)}">v{esc(v)}</option>' for v in vers]
    o.append('</select></label><label>Search <input id="f-q" type="search" placeholder="id, text\u2026"></label><span id="f-count" class="note"></span></div>')
    o.append('<div class="scroll"><table id="tickets"><thead><tr><th>Request</th><th>Kind</th><th title="the simulated world clock (month-day time) when the request came in">Shift clock (sim)</th><th>Version</th>'
             '<th>First answer</th><th>Money</th><th>Outcome</th><th>Final summary</th></tr></thead><tbody>')
    for d in run.deliveries:
        v = str(d["final"].get("version") or d["first_version"] or "")
        vn = str(d["vnow"] or "")[5:16].replace("T", " ")
        ms = d["ms"]
        o.append(f'<tr data-tags="{esc("|".join(d["tags"]))}" data-ver="{esc(v)}"><td>{esc(d["rid"])}</td><td>{esc(d["kind"])}</td>'
                 f'<td class="nw">{esc(vn)}</td><td class="nw">{"v" + esc(v) if v else ""}</td>'
                 f'<td class="r nw">{esc(d["first_status"])} {"" if ms is None else ms_text(ms)}</td>'
                 f'<td class="r nw">{euro(d["money"]) if d["money"] else ""}</td><td>{chips(d["tags"])}</td>'
                 f'<td>{esc(d["final"].get("summary"), 160)}</td></tr>')
    o.append("</tbody></table></div>")
    return "".join(o)


def gate_html(run: Run) -> str:
    rec = run.rec
    if not run.rounds and not rec.cases:
        return '<p class="empty">No hidden-check records.</p>'
    o = []
    titles = {}
    for v, cs in rec.cases.items():
        for c in cs:
            if c.get("id"):
                titles[c["id"]] = (c.get("title"), c.get("rules") or [])
    byv = defaultdict(list)
    for r in run.rounds:
        byv[r["version"]].append(r)
    deploys = {str(s.get("version")): s for s in run.stages if s.get("stage") == "deploy"}
    for v in sorted(byv, key=lambda v: min(r["t"] for r in byv[v])):
        rs = byv[v]
        ids = [c.get("id") for c in rec.cases.get(v, []) if c.get("id")]
        for r in rs:
            for i in r["failed"]:
                if i and i not in ids:
                    ids.append(i)
        ids = sorted(set(ids))
        final = {c.get("id") for c in rec.cases.get(v, []) if c.get("id")}
        passes = sum(1 for r in rs if r["ok"])
        dep = deploys.get(v)
        head = f"v{v}: {len(final) or len(ids)} hidden checks" + (" at release" if dep and final else " in the last set" if final else "")
        if final and len(ids) > len(final):
            head += f" ({len(ids)} seen across runs)"
        head += f", {len(rs)} gate run{'s' if len(rs) != 1 else ''}, {passes} clean pass{'es' if passes != 1 else ''}"
        if not dep:
            head += "; not released"
        if dep:
            head += f"; released at {hms(dep['t1'])} UTC"
            if dep.get("waived"):
                unsafe_w = [w for w in dep["waived"] if w.get("unsafe")]
                head += (f" with {len(dep['waived'])} waived" + (f" ({len(unsafe_w)} UNSAFE)" if unsafe_w else " (none unsafe)") + ": "
                         + ", ".join(str(w.get("check")) for w in dep["waived"]))
        o.append(f"<h3>{esc(head)}</h3>")
        o.append('<div class="scroll"><table class="gate"><thead><tr><th>Check</th>')
        multi = any(r.get("cycle", 1) > 1 for r in rs)
        for r in rs:
            if r["draft"] is not None:
                lab = f"D{r['draft']}"
            else:
                lab = (f"{r.get('cycle', 1)}.{r['round']}" if multi else f"R{r['round']}")
            tip = f"round {r['round']}" + (f", build cycle {r.get('cycle', 1)}" if multi else "") + f", {hms(r['t'])} UTC"
            o.append(f'<th title="{esc(tip)}">{esc(lab)}</th>')
        o.append("</tr></thead><tbody>")
        struck_at = {}
        for k, r in enumerate(rs):
            for s in r["struck"]:
                struck_at.setdefault(s, k)
        last_fail = {}
        for k, r in enumerate(rs):
            for i in r["failed"]:
                last_fail[i] = k
        for cid in ids:
            title, rules = titles.get(cid, (None, []))
            if title and rules and all(str(x) in str(title) for x in rules):
                rules = []  # the title already names them
            o.append(f'<tr><td class="t"><b>{esc(cid)}</b> {esc(title, 90)}{" <span class=note>(" + esc(", ".join(map(str, rules))) + ")</span>" if rules else ""}</td>')
            born = rec.born.get(cid)
            for k, r in enumerate(rs):
                if r["no_start"]:
                    o.append('<td class="s" title="draft did not start">\u2013</td>')
                elif cid in struck_at and k >= struck_at[cid]:
                    o.append('<td class="s" title="struck: a judge found the check itself wrong">struck</td>')
                elif cid in r["unsafe"]:
                    why = "; ".join(r["detail"].get(cid, {}).get("fails") or [])
                    o.append(f'<td class="u" title="{esc(why, 300)}">UNSAFE</td>')
                elif cid in r["failed"]:
                    why = "; ".join(r["detail"].get(cid, {}).get("fails") or [])
                    crash = "crash" in why
                    o.append(f'<td class="f" title="{esc(why, 300)}">{"crash" if crash else "\u2717"}</td>')
                elif born is not None and born > r["t"] + 1:
                    o.append('<td class="x" title="check not written yet">\u00b7</td>')
                elif cid not in final and k > last_fail.get(cid, -1):
                    # dropped before release: after its last failure it may not have run at all, so claim nothing
                    o.append('<td class="x" title="not in the released check set; not known if it ran">\u00b7</td>')
                elif r["checks"] or cid in final:
                    o.append('<td class="p">\u2713</td>')
                else:
                    o.append('<td class="x">\u00b7</td>')
            o.append("</tr>")
        o.append("</tbody></table></div>")
        o.append('<p class="note">\u2713 pass \u00b7 \u2717 fail \u00b7 crash = the app raised \u00b7 struck = a judge found the check itself wrong'
                 ' \u00b7 \u2013 draft did not start \u00b7 dot = check not written yet, or dropped before release.'
                 + (" Column 2.1 = round 1 of build cycle 2 (rounds restart after the checks are sharpened)." if multi else "") + "</p>")
    # proof the builders never saw them
    notes = []
    texts, cids = [], set()
    for cs in rec.cases.values():
        for c in cs:
            cids.add(str(c.get("id")))
            for reps in ((c.get("world") or {}).get("helpdesk_get_ticket") or []):
                t = ((reps or {}).get("reply") or {}).get("text")
                if t and len(t) > 15:
                    texts.append(t)
    if rec.app_text is not None and (texts or cids):
        hit_t = sum(1 for t in set(texts) if t in rec.app_text)
        hit_i = sum(1 for i in cids if i and re.search(rf"\b{re.escape(i)}\b", rec.app_text))
        notes.append(f"Leak scan of the released app.py: {hit_t} of {len(set(texts))} check ticket texts and {hit_i} of {len(cids)} check ids appear in it.")
    notes.append("The checks live in checks/, outside the product repo the builders write. After a failed round a builder is told only the rule, "
                 "the kind of work and the kind of mistake, never the check's data or expected answer (harness/factory/gate.py, verdicts).")
    for p in rec.planted[-1:]:
        notes.append(f"Planted-bug test on v{p.get('version')}: {p.get('caught')} of {p.get('planted')} deliberately broken copies of the app were caught by the checks.")
    o.append("".join(f'<p class="note">{esc(n)}</p>' for n in notes))
    return "".join(o)


def header_html(run: Run) -> str:
    rec = run.rec
    order = next((o for o in rec.orders if (o.get("body") or {}).get("kind") != "change" and o.get("kind") != "change"), None)
    client = ((order or {}).get("body") or {}).get("client_name") or next((x.get("client") for x in rec.convs if x.get("client")), None)
    run_id = (order or {}).get("run_id") or rec.kv.get("run_id") or (rec.run_dir.name if rec.run_dir else None)
    n = run.numbers()
    o = [f'<h1>Flight recorder \u2014 {esc(client or rec.product or "unknown client")}</h1>']
    sub = [f"run {run_id}" if run_id else None, f"product {rec.product}" if rec.product else None,
           f"{hms(run.span[0], False)}\u2013{hms(run.span[1], False)} UTC, {datetime.fromtimestamp(run.span[0], timezone.utc):%Y-%m-%d}" if run.span else None]
    o.append(f'<div class="sub">{esc(" \u00b7 ".join(s for s in sub if s))}</div>')
    cells = [
        ("", f"{n['handled']} / {n['tickets']}", "tickets handled to the end (first requests, not resends)"),
        ("", str(n["requests"]), "requests in all (tickets, resends, webhooks, jobs)"),
        ("good", euro(n["refund"]), f"refunded to cards ({sum(1 for e in run.effects if e['kind'] == 'refund' and e['ok'])} refunds)"),
        ("good", euro(n["credit"]), f"store credit issued ({sum(1 for e in run.effects if e['kind'] == 'credit' and e['ok'])} credits)"),
        ("warn", str(n["approvals"]), f"approvals asked of accounts ({n['decisions']} decided)"),
        ("", str(n["merges"]), "duplicate tickets merged"),
        ("", str(n["handovers"]), "tickets handed to a person"),
        ("bad" if n["guard"] else "", str(n["guard"]), "payments stopped by the money guard"),
    ]
    # with no record of a source, a zero would be a claim: show a dash instead
    have_eff = bool(rec.world) or any(k.startswith("effect:") for k in rec.kv)
    have_del = bool(run.deliveries)
    blank = set()
    if not have_del:
        blank |= {0, 1, 6}
    if not have_eff:
        blank |= {2, 3, 4, 5}
    if not rec.events and not have_eff:
        blank |= {7}
    cells = [(c, "\u2014", re.sub(r" \(.*\)$", "", l) + " (no records)") if i in blank else (c, v, l) for i, (c, v, l) in enumerate(cells)]
    if n["availability"]:
        a, b, how = n["availability"]
        cells.append(("good" if a == b else "warn", f"{a} / {b}", how))
    if n["versions"]:
        cells.append(("", " \u2192 ".join("v" + str(v) for v in n["versions"]), f"versions put live; {n['rounds']} gate runs"))
    o.append('<div class="nums">' + "".join(f'<div class="num {c}"><b>{esc(v)}</b><span>{esc(l)}</span></div>' for c, v, l in cells) + "</div>")
    sc = (rec.result or {}).get("score") or {}
    if sc:
        bits = []
        oc = sc.get("outcome") or {}
        if oc.get("of"):
            bits.append(f"outcome {oc.get('right')} of {oc.get('of')} cases right")
        if "safety" in sc:
            bits.append(f"{len(sc['safety'].get('unsafe') or [])} unsafe side effects")
        ex = sc.get("exactly_once") or {}
        if "repeated" in ex:
            bits.append(f"{len(ex['repeated'])} effects repeated")
        ch = sc.get("change") or {}
        if ch.get("post_change_of"):
            bits.append(f"change live after {ch.get('live_after_s')} s, {ch.get('post_change_right')} of {ch.get('post_change_of')} post-change cases right")
        co = sc.get("consistency") or {}
        if co.get("of"):
            bits.append(f"{co.get('consistent')} of {co.get('of')} resends consistent")
        o.append(f'<p class="note"><b>Rehearsal grader</b> (practice world, not a graded run): {esc("; ".join(bits))}.</p>')
    return "".join(o)


def render(rec: Records) -> str:
    run = Run(rec)
    parts = [
        "<!DOCTYPE html>",
        '<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">',
        f"<title>Flight recorder \u2014 {esc(rec.product or 'run')}</title>",
        f"<style>{CSS}</style></head><body><main>",
        f'<section id="summary">{header_html(run)}</section>',
        '<section id="timeline"><h2>The run, start to end</h2><div class="timeline">', timeline_svg(run), "</div>",
        '<p class="note">Hover any dot, tick or bar for its time and detail. Hatched band = world outage. Dashed ticks = an answer that said '
        '"finishing in the background".</p>',
        "<h3>Discovery</h3>", discovery_html(run), "</section>",
        '<section id="moments"><h2>The moments</h2>', moments_html(run), "</section>",
        '<section id="tickets-section"><h2>Every request</h2>', table_html(run), "</section>",
        '<section id="gate"><h2>Hidden checks: the gate before each release</h2>', gate_html(run), "</section>",
        f'<footer>Built by scripts/flight_recorder.py from: {esc(", ".join(rec.sources) or "no records")}. '
        "All customer text is escaped; anything that looks like a key or token is redacted. Times are UTC wall clock; amounts are euro from cents.</footer>",
        f"</main><script>{JS}</script></body></html>",
    ]
    return "\n".join(parts)


# ---------------------------------------------------------------- a parse check (no browser, no PNG)

VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr",
        "path", "circle", "line", "rect", "stop", "use", "ellipse", "polyline", "polygon"}


class _Checker(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack, self.problems, self.tags = [], [], Counter()

    def handle_starttag(self, tag, attrs):
        self.tags[tag] += 1
        for k, v in attrs:
            if k in ("src", "href") and v and re.match(r"(?i)(https?:)?//", v):
                self.problems.append(f"external resource: <{tag} {k}={v}>")
        if tag not in VOID:
            self.stack.append(tag)

    def handle_startendtag(self, tag, attrs):
        self.tags[tag] += 1

    def handle_endtag(self, tag):
        if tag in VOID:
            return
        if not self.stack or self.stack[-1] != tag:
            self.problems.append(f"unbalanced </{tag}> (open: {self.stack[-3:]})")
            if tag in self.stack:
                while self.stack and self.stack.pop() != tag:
                    pass
            return
        self.stack.pop()


def check_html(text: str) -> list[str]:
    """Problems with the page as HTML: unbalanced tags, external resources, missing sections. Empty when fine."""
    c = _Checker()
    c.feed(text)
    c.close()
    probs = list(c.problems)
    if c.stack:
        probs.append(f"unclosed tags: {c.stack}")
    for sec in ("summary", "timeline", "moments", "tickets-section", "gate"):
        if f'id="{sec}"' not in text:
            probs.append(f"missing section {sec}")
    if c.tags["svg"] < 1 and "No timed records" not in text:
        probs.append("no svg timeline")
    if re.search(r"<link\b|@import|url\(\s*['\"]?https?:", text, re.I):
        probs.append("external stylesheet or import")
    return probs


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("records", help="records dir, state/h.db or store_dump.json")
    ap.add_argument("-o", "--out", default="report.html")
    a = ap.parse_args(argv)
    if not Path(a.records).exists():
        print(f"no such path: {a.records}", file=sys.stderr)
        return 2
    rec = Records(a.records)
    page = render(rec)
    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page, encoding="utf-8")
    probs = check_html(page)
    print(f"wrote {out} ({len(page) // 1024} KB) from {', '.join(rec.sources) or 'no records'}; html check: {'ok' if not probs else probs}")
    return 0 if not probs else 1


if __name__ == "__main__":
    sys.exit(main())
