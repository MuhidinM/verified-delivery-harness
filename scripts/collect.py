"""Writes RESULTS.md and evidence/routing.md from the records alone. No figure in either is typed by hand.

    python scripts/collect.py

Inputs: ledger/, deliveries/ (put there by scripts/import_run.py, one call per graded run), evidence/routing-changes.md (the routing
changes, each with commit, reason and measured effect, every figure naming its file), and evidence/rehearsals/*/ (practice runs).
Run it again after each import; `python scripts/collect.py --check` exits 1 if RESULTS.md or evidence/routing.md differ from what the
records give, so a stale page is caught before a commit.
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PY = sys.executable


def run(*args) -> str:
    return subprocess.run([PY, *map(str, args)], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", check=True).stdout


def build() -> tuple[str, str]:
    logs = sorted(p.relative_to(ROOT).as_posix() for p in ROOT.glob("evidence/rehearsals/*/model-calls.jsonl"))
    routing = ("# How each model did in each role (rehearsals)\n\nWritten by `scripts/collect.py`: `python scripts/routing.py` over these "
               f"{len(logs)} files:\n\n" + "".join(f"- `{x}`\n" for x in logs) + "\n" + run(ROOT / "scripts" / "routing.py", *logs))
    tries = sorted(p.parent.relative_to(ROOT).as_posix() for p in ROOT.glob("evidence/rehearsals/*/result.json"))
    results = (
        "# Results\n\nWritten by `scripts/collect.py` from the records; every table names its file. Graded-run figures come from `ledger/` "
        "and `deliveries/` (`scripts/figures.py`); rehearsal figures from each rehearsal folder (`scripts/results.py`). The routing-changes "
        "table is copied from `evidence/routing-changes.md`, where each effect names its file.\n\n"
        + run(ROOT / "scripts" / "figures.py").strip() + "\n\n"
        + (ROOT / "evidence" / "routing-changes.md").read_text(encoding="utf-8").strip() + "\n\n"
        + "Per role and model over all rehearsals: `evidence/routing.md`.\n\n"
        + "# Rehearsals (practice, not graded)\n\nPractice clients played by models on this PC. They show time, tokens and mistakes, not a "
        "result with a client. Cost is $0 (free NVIDIA endpoint) except in the two sandbox-condition rehearsals (`h`, `i`), where a budget "
        "meter counted tokens at placeholder prices set high on purpose ($2 in / $8 out per million, `harness/factory/llm.py`), not an invoice.\n\n"
        + run(ROOT / "scripts" / "results.py", *tries).strip() + "\n")
    return results, routing


def main(argv):
    results, routing = build()
    targets = {ROOT / "RESULTS.md": results, ROOT / "evidence" / "routing.md": routing}
    if "--check" in argv:
        stale = [p.name for p, text in targets.items() if not p.exists() or p.read_text(encoding="utf-8") != text]
        print("stale: " + ", ".join(stale) if stale else "RESULTS.md and evidence/routing.md match the records")
        return 1 if stale else 0
    for p, text in targets.items():
        p.write_text(text, encoding="utf-8", newline="\n")
    print("written: RESULTS.md, evidence/routing.md")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
