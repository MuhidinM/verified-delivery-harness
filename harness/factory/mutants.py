"""Plants small bugs in a passing app and counts how many the checks catch. A bug nobody catches shows a weak check."""
from __future__ import annotations

import ast
import asyncio
import copy
import random
import shutil
from pathlib import Path

from .gate import run_gate

SWAP = {ast.Lt: ast.LtE, ast.LtE: ast.Lt, ast.Gt: ast.GtE, ast.GtE: ast.Gt, ast.Eq: ast.NotEq, ast.NotEq: ast.Eq}


def plant(code: str, limit=12, seed=7) -> list[dict]:
    """One change per copy: a moved boundary, a changed number, an and/or or true/false swap, a fraction cut off."""
    tree = ast.parse(code)
    spots = []
    for i, n in enumerate(ast.walk(tree)):
        if isinstance(n, ast.Compare) and type(n.ops[0]) in SWAP:
            spots.append((i, "compare"))
        elif isinstance(n, ast.Constant) and type(n.value) is int and n.value > 1:
            spots.append((i, "number"))
        elif isinstance(n, ast.Constant) and type(n.value) is bool:
            spots.append((i, "bool"))
        elif isinstance(n, ast.BoolOp):
            spots.append((i, "and/or"))
        elif isinstance(n, (ast.Name, ast.Attribute)) and getattr(n, "id", getattr(n, "attr", "")) in ("ROUND_HALF_UP", "ROUND_HALF_EVEN"):
            spots.append((i, "rounding"))
    random.Random(seed).shuffle(spots)
    spots.sort(key=lambda s: s[1] != "rounding")  # always among them: half a cent lost on every bill is seen by nobody
    out = []
    for i, what in spots[:limit]:
        t = copy.deepcopy(tree)
        n = next(x for k, x in enumerate(ast.walk(t)) if k == i)
        before = ast.unparse(n)
        if what == "compare":
            n.ops[0] = SWAP[type(n.ops[0])]()
        elif what == "number":
            n.value += 1
        elif what == "bool":
            n.value = not n.value
        elif what == "rounding":
            setattr(n, "id" if isinstance(n, ast.Name) else "attr", "ROUND_DOWN")
            first = next((k for k, x in enumerate(t.body) if not (isinstance(x, ast.ImportFrom) and x.module == "__future__" or isinstance(x, ast.Expr))), 0)
            t.body.insert(first, ast.parse("from decimal import ROUND_DOWN").body[0])
        else:
            n.op = ast.Or() if isinstance(n.op, ast.And) else ast.And()
        line = getattr(n, "lineno", 1)
        out.append({"line": line, "what": what, "before": before, "after": ast.unparse(n), "code": ast.unparse(t),
                    "around": "\n".join(code.splitlines()[max(0, line - 4):line + 3])})
    return out


async def measure(code, work_dir: Path, cases, tools, reader, samples, classes, seed=7, exclude=()) -> dict:
    """A bug counts as caught only by a check that passes on the code as it is. Rehearsal reh-full-2 scored 12 of 12 on a build that already
    failed 7 checks: every planted bug was "caught" by a check that failed anyway, and the sharpening step was skipped."""
    sem = asyncio.Semaphore(3)
    base_dir = Path(work_dir) / "base"
    base_dir.mkdir(parents=True, exist_ok=True)
    (base_dir / "app.py").write_text(code, encoding="utf-8")
    base = await run_gate(base_dir, cases, tools, reader, samples, classes, timeout=25, money_runs=1)
    shutil.rmtree(base_dir, ignore_errors=True)
    failing = {r["id"] for r in base["failed"]} if base["started"] else {c["id"] for c in cases}
    # a check the release waived failed in the gate, whatever this base run says: it catches nothing (Larkspur run 1 counted
    # 11 of 12 bugs as caught by its 4 waived checks)
    failing |= {str(x) for x in exclude if x}

    async def one(k, m):
        d = Path(work_dir) / f"m{k}"
        d.mkdir(parents=True, exist_ok=True)
        (d / "app.py").write_text(m["code"], encoding="utf-8")
        async with sem:
            g = await run_gate(d, cases, tools, reader, samples, classes, timeout=25, money_runs=1)  # a planted bug may well loop for ever
        shutil.rmtree(d, ignore_errors=True)
        return {k2: v for k2, v in m.items() if k2 != "code"} | {
            "caught_by": [r["id"] for r in g["failed"] if r["id"] not in failing][:5] if g["started"] else ["does not start"]}
    bugs = list(await asyncio.gather(*[one(k, m) for k, m in enumerate(plant(code, seed=seed))]))
    return {"planted": len(bugs), "caught": sum(bool(b["caught_by"]) for b in bugs), "bugs": bugs, "already_failing": sorted(failing),
            "excluded_as_waived": sorted({str(x) for x in exclude if x})}
