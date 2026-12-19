"""Which Halden Trail rule each gate test covers, read from the rule ids the tests assert (tests/test_desk_examples.py is the Halden gate).

    python scripts/halden_coverage.py      -> evidence/coverage/halden-trail.json and .md

A test covers a rule when its body names the rule id (R1-R12, CO-1) in an assertion or a call. Rules come from products/halden_trail/mold.md.
"""
import ast
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RULE = re.compile(r"\b(R(?:1[0-2]|[1-9])|CO-1)\b")


def main():
    src = (ROOT / "tests" / "test_desk_examples.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    by_test = {}
    for f in tree.body:
        if isinstance(f, (ast.FunctionDef, ast.AsyncFunctionDef)) and f.name.startswith("test_"):
            body = ast.get_source_segment(src, f) or ""
            by_test[f.name] = sorted(set(RULE.findall(body.split(":", 1)[1] if ":" in body else body)), key=lambda r: (len(r), r))
    mold = (ROOT / "products" / "halden_trail" / "mold.md").read_text(encoding="utf-8")
    rules = sorted(set(re.findall(r"^\| (R\d+) \|", mold, re.M)), key=lambda r: int(r[1:])) + ["CO-1"]
    rows = []
    for r in rules:
        tests = [t for t, rs in by_test.items() if r in rs]
        rows.append({"rule": r, "tests": tests})
    out = ROOT / "evidence" / "coverage"
    out.mkdir(parents=True, exist_ok=True)
    (out / "halden-trail.json").write_text(json.dumps({"gate": "tests/test_desk_examples.py", "tests": len(by_test), "rules": rows,
                                                        "tests_naming_no_rule": [t for t, rs in by_test.items() if not rs]}, indent=1), encoding="utf-8", newline="\n")
    lines = ["# Halden Trail: rule -> gate tests", "", f"Made by `scripts/halden_coverage.py` from `tests/test_desk_examples.py` ({len(by_test)} tests). "
             "Only rule ids written in a test count; many tests check a rule by its figures without naming it (listed at the end), so this is a lower bound.", "",
             "| Rule | Tests | Count |", "|---|---|---|"]
    lines += [f"| {x['rule']} | {', '.join(x['tests']) or 'NONE'} | {len(x['tests'])} |" for x in rows]
    lines += ["", "Tests that name no rule id: " + (", ".join(t for t, rs in by_test.items() if not rs) or "none"), ""]
    (out / "halden-trail.md").write_text("\n".join(lines), encoding="utf-8", newline="\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
