"""Every figure of the graded-run part of RESULTS.md, recomputed from ledger/ and deliveries/ alone. No number is typed by hand.

    python scripts/figures.py            -> Markdown on stdout (scripts/collect.py puts it into RESULTS.md)

Reads: ledger/<product>.jsonl (stage lines, each tagged run_label/kind/run_id by scripts/import_run.py), ledger/model-calls.jsonl,
deliveries/<run_id>/{deliveries,model_calls}.jsonl and summary.json, every planted-bugs.jsonl under runs/ and evidence/, and the
result.json of the Larkspur replay rehearsals. Every table names the file it comes from.
"""
from __future__ import annotations

import ast
import datetime as dt
import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def rows(p: Path) -> list[dict]:
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()] if p.exists() else []


def n(x) -> float:
    try:
        return float(x or 0)
    except (TypeError, ValueError):
        return 0.0


def epoch(at: str) -> float:
    return dt.datetime.fromisoformat(at.replace("Z", "+00:00")).timestamp()


def fmt(x) -> str:
    return f"{x:,.0f}"


def usd(x) -> str:
    return f"${x:.4f}" if x else "$0"


def stages() -> list[str]:
    out = ["# Graded runs: cost and time", "",
           "Cost source: every model call went to NVIDIA build's free endpoint, so the money cost is $0 and **tokens are the cost measure**. "
           "Halden Trail used no model at all.", ""]
    calls = rows(ROOT / "ledger" / "model-calls.jsonl")
    for led in sorted((ROOT / "ledger").glob("*.jsonl")):
        if led.name == "model-calls.jsonl":
            continue
        r = rows(led)
        for label in dict.fromkeys(x.get("run_label") for x in r):
            g = [x for x in r if x.get("run_label") == label]
            out += [f"## {led.stem}, run `{label}` ({g[0].get('kind')}, Sim Hours run {g[0].get('run_id')})", "",
                    f"Per stage, from `ledger/{led.name}` (lines with run_label `{label}`):", "",
                    "| Order | Stage | Times | Seconds (sum) | Tokens | Cost | Last outcome |", "|---|---|---|---|---|---|---|"]
            by = defaultdict(list)
            for x in g:
                by[x["order_id"], x["stage"]].append(x)
            for (order, stage), xs in by.items():
                out.append(f"| {order} | {stage} | {len(xs)} | {sum(n(x['seconds']) for x in xs):.1f} | {fmt(sum(n(x.get('tokens')) for x in xs))} | "
                           f"{usd(sum(n(x.get('cost_usd')) for x in xs))} | {str(xs[-1]['outcome'])[:50]} |")
            out += ["", "Per order. *Stage sum* adds every stage's seconds; *wall* is from the first stage's start to the last stage's end. "
                    "They differ because `write-checks` and `build` run at the same time (both cover the same window).", "",
                    "| Order | Stage sum (s) | Wall (min) | Tokens (stages) | Tokens (`ledger/model-calls.jsonl`) | Adds up |", "|---|---|---|---|---|---|"]
            for order in dict.fromkeys(x["order_id"] for x in g):
                o = [x for x in g if x["order_id"] == order]
                start = min(epoch(x["at"]) - n(x["seconds"]) for x in o)
                wall = max(epoch(x["at"]) for x in o) - start
                tok = sum(n(x.get("tokens")) for x in o)
                again = sum(n(c.get("tokens_in")) + n(c.get("tokens_out")) for c in calls if c.get("run_label") == label and c.get("order_id") == order)
                same = "no model calls" if not tok and not again else ("yes" if tok == again else f"**no** ({fmt(tok - again)} apart)")
                out.append(f"| {order} | {sum(n(x['seconds']) for x in o):.1f} | {wall / 60:.1f} | {fmt(tok)} | {fmt(again)} | {same} |")
                live = next((x for x in o if x["stage"] in ("report_change_live",)), None)
                rel = next((x for x in o if x["stage"] == "mark_build_complete"), None)
                if live:
                    out.append(f"|  | accepted change: live {wall / 60:.1f} min after its first stage began, {fmt(tok)} tokens, $0 | | | | |")
                elif rel:
                    out.append(f"|  | first release reported {(epoch(rel['at']) - start) / 60:.1f} min after discovery began | | | | |")
            out.append("")
    return out


def deliveries() -> list[str]:
    out = ["# Graded runs: per delivery", "",
           "From `deliveries/<run>/`. A *row* is a line of deliveries.jsonl; a *request_id* is one delivery Sim Hours sent. Later rows of the "
           "same request_id are background completions of that delivery (a deferred answer finished, a retry handed to a person), not new "
           "deliveries; `summary.json` beside each file has one line per request_id.", "",
           "| Run | Rows | Request ids | Answered (first row) by version and status | Middle / slowest answer (s) | Model tokens: total, average, middle, most per request_id |",
           "|---|---|---|---|---|---|"]
    for d in sorted(p for p in (ROOT / "deliveries").iterdir() if p.is_dir()):
        r = rows(d / "deliveries.jsonl")
        first: dict[str, dict] = {}
        for x in r:
            first.setdefault(str(x.get("request_id")), x)
        by = defaultdict(int)
        for x in first.values():
            by[f"{x.get('served_by_version')} {x.get('status')}"] += 1
        ms = sorted(n(x.get("ms")) for x in first.values() if x.get("ms") is not None)
        calls = rows(d / "model_calls.jsonl")
        per = defaultdict(float)
        for c in calls:
            per[str(c.get("request_id"))] += n(c.get("tokens_in")) + n(c.get("tokens_out"))
        vals = [per.get(k, 0.0) for k in first]
        tok = (f"{fmt(sum(per.values()))}; {fmt(sum(per.values()) / len(first))}; {fmt(statistics.median(vals))}; {fmt(max(vals))}"
               if calls else "0 (no model)")
        out.append(f"| `{d.name}` | {len(r)} | {len(first)} | {', '.join(f'{k}: {v}' for k, v in sorted(by.items()))} | "
                   f"{statistics.median(ms) / 1000:.2f} / {ms[-1] / 1000:.1f} | {tok} |")
    out.append("")
    return out


def routing() -> list[str]:
    calls = rows(ROOT / "ledger" / "model-calls.jsonl")
    out = ["# Graded runs: model calls by role", "",
           "From `ledger/model-calls.jsonl` (build-time calls of graded runs; Halden Trail made none). Live calls of the shift are in "
           "`deliveries/<run>/model_calls.jsonl`.", "",
           "| Run | Role | Model | Calls | ok | Other outcomes | Middle seconds (ok) | Tokens |", "|---|---|---|---|---|---|---|---|"]
    g = defaultdict(list)
    for c in calls:
        g[c.get("run_label"), c.get("role"), c.get("model")].append(c)
    for d in sorted(p for p in (ROOT / "deliveries").iterdir() if p.is_dir()):
        for c in rows(d / "model_calls.jsonl"):
            g[f"{d.name[:8]} live", c.get("role"), c.get("model")].append(c)
    for (label, role, model), cs in sorted(g.items(), key=lambda kv: tuple(map(str, kv[0]))):
        ok = [c for c in cs if c.get("outcome") == "ok"]
        other = defaultdict(int)
        for c in cs:
            if c.get("outcome") != "ok":
                other[str(c.get("outcome"))[:20]] += 1
        mid = f"{statistics.median(n(c.get('seconds')) for c in ok):.1f}" if ok else "-"
        out.append(f"| {label} | {role} | {model} | {len(cs)} | {len(ok)} | {', '.join(f'{k} {v}' for k, v in other.items()) or '-'} | {mid} | "
                   f"{fmt(sum(n(c.get('tokens_in')) + n(c.get('tokens_out')) for c in cs))} |")
    out.append("")
    return out


def waived_of(folder: Path) -> set[str]:
    """Check ids the release waived, from the deploy line of the run's ledger."""
    out = set()
    for led in folder.rglob("*.jsonl"):
        for x in rows(led) if "ledger" in led.parts else []:
            if x.get("stage") == "deploy" and x.get("waived"):
                w = x["waived"]
                if isinstance(w, str):
                    try:
                        w = ast.literal_eval(w)
                    except (ValueError, SyntaxError):
                        w = []
                out |= {str(i.get("check") if isinstance(i, dict) else i) for i in w}
    return out


def planted() -> list[str]:
    out = ["# Planted bugs", "",
           "Small bugs are planted in a released app (`harness/factory/mutants.py`) and the checks are run against each. *Caught* is as the "
           "record says. *Caught by a check that passed at release* leaves out catches made only by checks the release waived (failing at "
           "release, so they fail on every bug); since `c4f9241` the harness does this itself. Mutants measure how sharp the checks are against "
           "our rules, not whether the rules are right.", "",
           "| Record | Graded or rehearsal | Version | Seed | Planted | Caught (record) | Caught by a check that passed at release | Missed kinds |",
           "|---|---|---|---|---|---|---|---|"]
    tot = defaultdict(lambda: [0, 0, 0])
    for f in sorted([*ROOT.glob("runs/**/planted-bugs.jsonl"), *ROOT.glob("evidence/**/planted-bugs.jsonl")]):
        rel = f.relative_to(ROOT).as_posix()
        if "snapshot-1428" in rel:
            continue  # same record as snapshot-1436
        kind = "graded" if rel.startswith("runs/") else "rehearsal"
        run_folder = f.parent.parent if f.parent.name == "checks" else f.parents[2] if f.parent.parent.name == "checks" else f.parent
        waived = waived_of(run_folder)
        for x in rows(f):
            bugs = x.get("bugs") or []
            real = sum(1 for b in bugs if set(b.get("caught_by") or []) - waived)
            missed = sorted({b.get("what") for b in bugs if not (set(b.get("caught_by") or []) - waived)})
            out.append(f"| `{rel}` | {kind} | {x.get('version')} | {x.get('seed')} | {x.get('planted')} | {x.get('caught')} | "
                       f"{real if bugs else '-'} | {', '.join(map(str, missed)) or '-'} |")
            t = tot[kind]
            t[0] += n(x.get("planted"))
            t[1] += n(x.get("caught"))
            t[2] += real if bugs else n(x.get("caught"))
    out.append("")
    for kind, (p, c, r) in tot.items():
        out.append(f"- {kind}: {fmt(p)} planted, {fmt(c)} caught as recorded, {fmt(r)} caught by a check that passed at release.")
    out += ["- No planted-bug record exists for a change version (1.1.0) or for Halden Trail.", ""]
    return out


def replays() -> list[str]:
    out = ["# Larkspur replay rehearsals (practice, not graded)", "",
           "These replay the tickets of graded Larkspur run 1 (taken from its debrief) against a local copy of the world, so they are **not "
           "blind**: the harness was tuned on the same tickets. They show how much one build differs from the next on the same order.", "",
           "| Folder | Started (UTC) | Change | Right | Unsafe | Answered in time |", "|---|---|---|---|---|---|"]
    for f in sorted(ROOT.glob("evidence/rehearsals/*larkspur-replay*/result.json")):
        x = json.loads(f.read_text(encoding="utf-8"))
        s = x["score"]
        ch = x.get("change") or {}
        live = f"live after {n(ch.get('live_after_s')) / 60:.1f} min" if ch.get("state") == "live" else str(ch.get("state"))
        out.append(f"| `{f.parent.relative_to(ROOT).as_posix()}` | {x.get('started')} | {live} | {s['outcome']['right']} of {s['outcome']['of']} | "
                   f"{len(s['safety']['unsafe'])} | {s['availability']['in_time']} of {s['availability']['of']} |")
    out.append("")
    return out


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    print("\n".join(stages() + deliveries() + routing() + planted() + replays()))
