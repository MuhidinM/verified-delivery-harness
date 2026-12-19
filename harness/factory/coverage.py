"""Which rule each check covers, and which rules have none: written beside the checks at every release (coverage-<version>.json).

A rule counts as covered only by a check that passed in the release gate. A rule whose only checks were waived or struck is listed with
that reason. A rule that moves money (examiner.MONEY) with no passing check is named in money_uncovered: the release records it as a
known gap and the rule's issue stays open.
"""
from __future__ import annotations

import json
from pathlib import Path

from .examiner import MONEY


def build(mold: dict, cases: list[dict], version: str, waived=(), struck: list[dict] | None = None) -> dict:
    waived = {str(w.get("check") if isinstance(w, dict) else w) for w in waived}
    gone: dict[str, list[str]] = {}
    for s in struck or []:
        case = s.get("case") or {}
        if s.get("type") == "struck" and s.get("version") in (None, version):
            for rid in case.get("rules") or []:
                gone.setdefault(str(rid), []).append(str(case.get("id")))
    rules = {}
    for r in mold.get("rules") or []:
        rid = str(r["id"])
        on = [c for c in cases if rid in map(str, c.get("rules") or [])]
        passing = [str(c["id"]) for c in on if str(c["id"]) not in waived]
        row = {"text": r.get("text"), "default": bool(r.get("default")), "money": bool(MONEY.search(str(r.get("text") or ""))),
               "checks": passing, "waived": [str(c["id"]) for c in on if str(c["id"]) in waived], "struck": sorted(set(gone.get(rid, [])))}
        if not passing:
            row["reason"] = ("only waived checks: " + ", ".join(row["waived"]) if row["waived"] else
                             "its checks were struck as wrong: " + ", ".join(row["struck"]) if row["struck"] else
                             "no check was written for it")
        rules[rid] = row
    unc = [k for k, v in rules.items() if not v["checks"]]
    return {"version": version, "rules": rules, "checks": len(cases), "covered": len(rules) - len(unc), "of": len(rules),
            "uncovered": unc, "money_uncovered": [k for k in unc if rules[k]["money"]]}


def read_struck(path: Path) -> list[dict]:
    if not Path(path).exists():
        return []
    out = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def table(cov: dict) -> str:
    lines = [f"Coverage of {cov['version']}: {cov['covered']} of {cov['of']} rules have a passing check ({cov['checks']} checks).", "",
             "| Rule | Money? | Checks | Not covered because |", "|---|---|---|---|"]
    for rid, r in cov["rules"].items():
        lines.append(f"| {rid} | {'yes' if r['money'] else 'no'} | {', '.join(r['checks']) or 'NONE'} | {r.get('reason', '')} |")
    return "\n".join(lines) + "\n"
