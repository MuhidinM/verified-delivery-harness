"""Rule -> check coverage for a run folder that was made before the factory wrote coverage-<version>.json itself.

    python scripts/coverage_map.py <run-folder> [--out DIR]

For each product in <run-folder>/products/ with a mold.json, and each <run-folder>/checks/<product>/<version>.json, it joins the
mold's rules with the checks, the struck checks (struck.jsonl) and the checks the release waived (the ledger's deploy line), and
writes coverage-<version>.json and .md to --out (default: <run-folder>/checks/<product>/). Same code as the factory's
(harness/factory/coverage.py), so old and new runs are counted alike.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from harness.factory import coverage  # noqa: E402


def main(argv=None):
    a = argparse.ArgumentParser()
    a.add_argument("run")
    a.add_argument("--out")
    o = a.parse_args(argv)
    run = Path(o.run)
    made = []
    for mold_file in sorted((run / "products").glob("*/mold.json")):
        product = mold_file.parent.name
        mold = json.loads(mold_file.read_text(encoding="utf-8"))
        checks = run / "checks" / product
        ledger = run / "ledger" / f"{product}.jsonl"
        deploys = [json.loads(x) for x in ledger.read_text(encoding="utf-8").splitlines() if '"deploy"' in x] if ledger.exists() else []
        for f in sorted(checks.glob("*.json")):
            if not re.fullmatch(r"\d+\.\d+\.\d+", f.stem):
                continue
            waived = next((d.get("waived") or [] for d in deploys if d.get("version") == f.stem), [])
            cov = coverage.build(mold, json.loads(f.read_text(encoding="utf-8")), f.stem, waived, coverage.read_struck(checks / "struck.jsonl"))
            cov["source"] = {"mold": mold_file.as_posix(), "checks": f.as_posix(), "waived_from": ledger.as_posix()}
            out = Path(o.out) if o.out else checks
            out.mkdir(parents=True, exist_ok=True)
            (out / f"coverage-{f.stem}.json").write_text(json.dumps(cov, indent=1), encoding="utf-8", newline="\n")
            (out / f"coverage-{f.stem}.md").write_text(coverage.table(cov), encoding="utf-8", newline="\n")
            made.append(f"{product} {f.stem}: {cov['covered']} of {cov['of']} rules covered; money rules uncovered {cov['money_uncovered']}")
    print("\n".join(made) or "no mold.json with checks found")
    return 0


if __name__ == "__main__":
    sys.exit(main())
