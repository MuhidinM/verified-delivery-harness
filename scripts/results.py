"""Writes the figures of RESULTS.md from the records alone: no number in it is typed by hand.

    python scripts/results.py runs/run2 evidence/rehearsals/2026-12-17-b-pedalworks ...    -> Markdown on stdout

Each folder holds what one run left behind (scripts/fetch_records.py or scripts/keep_rehearsal.sh). For every figure the table names the
file it comes from. The script also adds the model calls up a second time from their own log and says so when the two do not agree.
"""
import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path


def rows(p):
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()]


def num(x):
    return f"{x:,.0f}"


def dollars(x):
    return f"${x:.4f}" if x else "$0"


def one(folder: Path) -> list[str]:
    files = [p for p in folder.rglob("*.jsonl") if ".before-" not in p.name]
    logs = [p for p in files if p.name == "model-calls.jsonl"]
    live = [p for p in files if p.name == "model_calls.jsonl"]
    done = [p for p in files if p.name == "deliveries.jsonl"]
    ledgers = [p for p in files if p not in logs + live + done and any("stage" in r and "outcome" in r and "seconds" in r for r in rows(p)[:1])]
    out = [f"## {folder.as_posix()}", ""]
    for led in ledgers:
        r = rows(led)
        out += [f"Stages, from `{led.as_posix()}`:", "", "| Order | Stage | Times | Seconds | Tokens | Cost | Last outcome |", "|---|---|---|---|---|---|---|"]
        groups = defaultdict(list)
        for x in r:
            groups[x["order_id"], x["stage"]].append(x)
        for (order, stage), g in groups.items():
            out.append(f"| {order} | {stage} | {len(g)} | {sum(x['seconds'] for x in g):.1f} | {num(sum(x.get('tokens') or 0 for x in g))} | "
                       f"{dollars(sum(x.get('cost_usd') or 0 for x in g))} | {str(g[-1]['outcome'])[:60]} |")
        totals = defaultdict(lambda: [0, 0.0])
        for x in r:
            totals[x["order_id"]][0] += x.get("tokens") or 0
            totals[x["order_id"]][1] += x.get("cost_usd") or 0
        out += ["", "| Order | Tokens | Cost | Adds up with |", "|---|---|---|---|"]
        for order, (tokens, usd) in totals.items():
            again = [sum((x.get("tokens_in") or 0) + (x.get("tokens_out") or 0) for x in rows(p) if x.get("order_id") == order) for p in logs]
            said = "no model calls were made" if not logs else f"`{logs[0].as_posix()}`: " + ("yes" if again[0] == tokens else f"**no, it says {num(again[0])}**")
            out.append(f"| {order} | {num(tokens)} | {dollars(usd)} | {said} |")
        for order in totals:  # an accepted change: from the order's first stage to its report
            change = next((x for x in r if x["order_id"] == order and x["stage"] == "report_change_live"), None)
            if change:
                g = [x for x in r if x["order_id"] == order]
                wall = _epoch(change["at"]) - _epoch(g[0]["at"]) + g[0]["seconds"]
                out += ["", f"The change `{order}` was live {wall / 60:.1f} min after its first stage began, for {num(totals[order][0])} tokens and {dollars(totals[order][1])}."]
        out.append("")
    calls = [x for p in live for x in rows(p)]
    for p in done:
        d = rows(p)
        ms = sorted(x["ms"] for x in d if isinstance(x.get("ms"), (int, float)))
        by = defaultdict(int)
        for x in d:
            by[x.get("served_by_version"), x.get("status")] += 1
        tokens = sum((x.get("tokens_in") or 0) + (x.get("tokens_out") or 0) for x in calls)
        usd = sum(x.get("usd") or x.get("cost_usd") or 0 for x in calls)
        out += [f"Deliveries, from `{p.as_posix()}`: {len(d)} answered"
                + (f"; middle {statistics.median(ms) / 1000:.2f} s, slowest {ms[-1] / 1000:.1f} s" if ms else "")
                + f"; on average {num(tokens / len(d))} tokens and {dollars(usd / len(d))} a row" + (f" (`{live[0].as_posix()}`)" if live else " (no model was used)") + ".", "",
                "| Version | Status | Deliveries |", "|---|---|---|", *(f"| {v} | {s} | {n} |" for (v, s), n in sorted(by.items(), key=str)), ""]
    result = folder / "result.json"
    if result.exists():
        x = json.loads(result.read_text(encoding="utf-8"))["score"]
        if "outcome" in x:  # the Larkspur replay's scorer (rehearsal/larkspur)
            out += [f"Score, from `{result.as_posix()}`: {x['outcome']['right']} of {x['outcome']['of']} right, {len(x['safety']['unsafe'])} unsafe, "
                    f"{x['availability']['in_time']} of {x['availability']['of']} answered in time.", ""]
        else:
            out += [f"Score, from `{result.as_posix()}`: {x['right']} of {x['of']} right, {len(x['unsafe'])} unsafe, {len(x['other_extra'])} other calls nobody asked for.", ""]
    return out


def _epoch(at):
    import datetime as dt
    return dt.datetime.fromisoformat(at.replace("Z", "+00:00")).timestamp()


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    for f in sys.argv[1:]:
        print("\n".join(one(Path(f))))
