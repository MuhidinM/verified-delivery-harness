"""Puts the records of the submitted runs where the assignment asks for them: ledger/, conversations/, deliveries/, RELEASES.md, RESULTS.md.

    python scripts/collect.py runs/run2 runs/friday-1        -> rewrites those five from the given run folders

Nothing is typed by hand: the files are copied, RESULTS.md is computed by scripts/results.py from the copies and from the rehearsals. Run
folders come from scripts/fetch_records.py. The product and checks repositories in a run folder are repositories of their own; they are
pushed, not copied into this one.
"""
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main(folders):
    for d in ("ledger", "conversations", "deliveries"):
        shutil.rmtree(ROOT / d, ignore_errors=True)
        (ROOT / d).mkdir()
    head, lines = None, []
    for f in map(Path, folders):
        run = next(iter(p.name for p in sorted((f / "deliveries").iterdir()) if p.is_dir()), f.name)
        for p in sorted((f / "ledger").glob("*.jsonl")):
            with open(ROOT / "ledger" / p.name, "ab") as out:  # one file per product, all its runs in order
                out.write(p.read_bytes())
        for p in sorted((f / "conversations").glob("*.jsonl")):
            shutil.copy(p, ROOT / "conversations" / p.name)
        for p in sorted((f / "deliveries" / run).glob("*.jsonl")):
            (ROOT / "deliveries" / run).mkdir(exist_ok=True)
            shutil.copy(p, ROOT / "deliveries" / run / p.name)
        text = (f / "RELEASES.md").read_text(encoding="utf-8").splitlines()
        head = head or text[:4]
        lines += [x for x in text[4:] if x.strip()]
    (ROOT / "RELEASES.md").write_text("\n".join(head + lines) + "\n", encoding="utf-8", newline="\n")
    tries = sorted(p.parent.relative_to(ROOT).as_posix() for p in (ROOT / "evidence" / "rehearsals").glob("*/result.json"))
    got = [subprocess.run([sys.executable, str(ROOT / "scripts" / "results.py"), *x], cwd=ROOT, capture_output=True, text=True, encoding="utf-8", check=True).stdout
           for x in ([Path(f).as_posix() for f in folders], tries)]
    routing = (ROOT / "evidence" / "routing-changes.md").read_text(encoding="utf-8")
    (ROOT / "RESULTS.md").write_text(
        "# Results\n\nWritten by `scripts/collect.py` from the records; every table names its file. Nothing here is typed by hand except the routing "
        "section, which is copied from `evidence/routing-changes.md`.\n\n# Submitted runs\n\n" + got[0].strip() + "\n\n" + routing.strip()
        + "\n\n# Rehearsals\n\nPractice clients played by models on our own machine. They show time, tokens and mistakes, not a result with a client.\n\n"
        + got[1].strip() + "\n", encoding="utf-8", newline="\n")
    print("written:", "ledger/ conversations/ deliveries/ RELEASES.md RESULTS.md, from", ", ".join(folders))


if __name__ == "__main__":
    main(sys.argv[1:] or sys.exit(__doc__))
