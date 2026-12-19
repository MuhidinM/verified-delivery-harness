"""Import one Sim Hours run's records into the harness repository, redacted, without typing a figure by hand.

    python scripts/import_run.py <state-dir> <label> [--debrief debrief.json] [--rehearsal] [--run-id ID] [--root DIR]

<state-dir> is the harness's DATA_ROOT after a run (ledger/, conversations/, deliveries/<run_id>/, checks/<product>/, products/<product>/,
RELEASES.md, state/harness.db) or a folder fetched by scripts/fetch_records.py (store_dump.json instead of the database).
It is only read: the database is opened with ?mode=ro.

Writes, under --root (default: this repository):
  runs/<label>/                    a redacted copy of the records (checks and product files without their .git), store_dump.json, debrief/
  ledger/<product>.jsonl           the run's stage lines, each tagged with "run_label" and "run_id"; lines of an earlier import of the same
  ledger/model-calls.jsonl         label are replaced, never doubled
  conversations/<label>-<name>.jsonl
  molds/<product>/<label>/         mold.md, mold.json, RELEASE.md and coverage-*.json of that run
  deliveries/<run_id>/             deliveries.jsonl as served, plus summary.json: one line per request_id, first answer and final outcome
  RELEASES.md                      one row per release, the label and "graded" or "rehearsal" in the notes
  runs/<label>/import-check.json   every release commit matched against a ledger deploy line; a Friday release before 06:00 UTC is an error

Exit status 1 when a check fails, so that nothing inconsistent is committed by accident.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RUN_ID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
SECRETS = [re.compile(p) for p in (r"nvapi-[A-Za-z0-9_\-]{10,}", r"whsec_[A-Za-z0-9+/=_\-]{8,}", r"gh[pousr]_[A-Za-z0-9]{20,}",
                                   r"github_pat_[A-Za-z0-9_]{20,}", r"x-access-token:[^@\s\"']+", r"(?i)bearer\s+[A-Za-z0-9._\-]{16,}",
                                   r"sk-[A-Za-z0-9_\-]{20,}", r"(?i)(token|secret|api_key|apikey|password)=[^&\s\"']+")]
SECRET_KEYS = ("token", "secret", "password", "api_key", "apikey", "authorization", "signature")
FRIDAY_OPEN = "2026-12-18 06:00:00"
HALDEN = "halden-trail-refund-desk"


def redact(text: str) -> str:
    for p in SECRETS:
        text = p.sub("[redacted]", text)
    return text


def _redact_obj(x):
    if isinstance(x, dict):
        return {k: ("[redacted]" if any(w in str(k).lower() for w in SECRET_KEYS) and not isinstance(v, (int, float, bool)) else _redact_obj(v))
                for k, v in x.items()}
    if isinstance(x, list):
        return [_redact_obj(v) for v in x]
    return redact(x) if isinstance(x, str) else x


def jsonl(path: Path) -> list[dict]:
    out = []
    for line in path.read_text(encoding="utf-8").splitlines() if path.exists() else []:
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def write_jsonl(path: Path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8", newline="\n")


def copy_tree(src: Path, dst: Path):
    """Text files redacted, .git folders and databases left out."""
    for f in src.rglob("*"):
        rel = f.relative_to(src)
        if not f.is_file() or ".git" in rel.parts or f.suffix in (".db", ".db-wal", ".db-shm", ".pyc") or f.name.startswith(".env"):
            continue
        out = dst / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        try:
            out.write_text(redact(f.read_text(encoding="utf-8")), encoding="utf-8", newline="\n")
        except UnicodeDecodeError:
            shutil.copy(f, out)


def store_dump(src: Path) -> dict | None:
    if (src / "store_dump.json").exists():
        return _redact_obj(json.loads((src / "store_dump.json").read_text(encoding="utf-8")))
    db = src / "state" / "harness.db"
    if not db.exists():
        return None
    con = sqlite3.connect(f"file:{db.as_posix()}?mode=ro", uri=True)
    try:
        dump = {}
        for (table,) in con.execute("select name from sqlite_master where type='table'").fetchall():
            if table == "kv":
                continue  # keys, cached replies and other working state; the run's facts are in the other tables
            cur = con.execute(f'select * from "{table}"')
            cols = [c[0] for c in cur.description]
            rows = []
            for r in cur:
                rec = dict(zip(cols, r))
                for k, v in list(rec.items()):
                    if isinstance(v, str) and v[:1] in "{[":
                        try:
                            rec[k] = json.loads(v)
                        except ValueError:
                            pass
                rows.append(rec)
            dump[table] = rows
        return _redact_obj(dump)
    finally:
        con.close()


def delivery_summary(rows: list[dict]) -> list[dict]:
    """The answer Sim Hours got for each request_id (its first row) and how it ended (its last row). Later rows of the same request_id are
    background completions of that delivery (a deferred answer finished, a retry handed to a person, a repeat recalled), not new deliveries."""
    by: dict[str, list[dict]] = {}
    for r in rows:
        by.setdefault(str(r.get("request_id")), []).append(r)
    out = []
    for rid, rs in by.items():
        first, last = rs[0], rs[-1]
        out.append({"request_id": rid, "answered_status": first.get("status"), "answered_by_version": first.get("served_by_version"),
                    "answered_at": first.get("at"), "final_status": last.get("status"), "final_by_version": last.get("served_by_version"),
                    "final_at": last.get("at"), "rows": len(rs), "notes": [r["note"] for r in rs if r.get("note")]})
    return out


def release_rows(text: str) -> list[list[str]]:
    rows = []
    for line in text.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) >= 7 and re.match(r"\d{4}-\d{2}-\d{2} ", cells[0]):
            rows.append(cells[:6] + [" | ".join(cells[6:])])
    return rows


HEAD = "# Releases\n\n| UTC time | Product | Version | Commit | Sim Hours run | Order | Notes |\n|---|---|---|---|---|---|---|\n"


def main(argv=None):
    a = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    a.add_argument("state")
    a.add_argument("label")
    a.add_argument("--debrief")
    a.add_argument("--rehearsal", action="store_true", help="a practice run: labelled rehearsal everywhere")
    a.add_argument("--run-id", help="only this deliveries/<run_id> folder (default: every folder named like a run id)")
    a.add_argument("--root", default=str(ROOT))
    o = a.parse_args(argv)
    src, root, label = Path(o.state), Path(o.root), o.label
    kind = "rehearsal" if o.rehearsal else "graded"
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", label):
        sys.exit("label: letters, digits, . _ - only")
    run_dir = root / "runs" / label
    shutil.rmtree(run_dir, ignore_errors=True)
    problems, notes = [], []

    # 1. the redacted copy of everything, as it was
    for sub in ("ledger", "conversations", "deliveries", "checks"):
        if (src / sub).exists():
            copy_tree(src / sub, run_dir / sub)
    for prod in sorted((src / "products").iterdir()) if (src / "products").exists() else []:
        if prod.is_dir():
            copy_tree(prod, run_dir / "products" / prod.name)
            gl = run_dir / "products" / prod.name / "GIT-LOG.txt"
            if (prod / ".git").exists():
                import subprocess
                got = subprocess.run(["git", "log", "--format=%H %an %aI %s", "--all"], cwd=prod, capture_output=True, text=True)
                gl.write_text(redact(got.stdout), encoding="utf-8", newline="\n")
    if (src / "RELEASES.md").exists():
        (run_dir / "RELEASES.md").write_text(redact((src / "RELEASES.md").read_text(encoding="utf-8")), encoding="utf-8", newline="\n")
    dump = store_dump(src)
    if dump is not None:
        (run_dir / "store_dump.json").write_text(json.dumps(dump, indent=1, default=str, ensure_ascii=False), encoding="utf-8", newline="\n")
    debrief = None
    if o.debrief:
        debrief = _redact_obj(json.loads(Path(o.debrief).read_text(encoding="utf-8")))
        (run_dir / "debrief").mkdir(parents=True, exist_ok=True)
        (run_dir / "debrief" / "debrief.json").write_text(json.dumps(debrief, indent=1, ensure_ascii=False), encoding="utf-8", newline="\n")

    # 2. which Sim Hours run: deliveries/<run_id>/ folders, else the run_id the ledger carries
    runs = [p.name for p in sorted((src / "deliveries").iterdir()) if p.is_dir() and RUN_ID.match(p.name)] if (src / "deliveries").exists() else []
    if o.run_id:
        runs = [o.run_id]
    ledger_rows = {p.name: jsonl(p) for p in sorted((src / "ledger").glob("*.jsonl"))} if (src / "ledger").exists() else {}
    if not runs:
        runs = sorted({str(r["run_id"]) for rows in ledger_rows.values() for r in rows if r.get("run_id")})
    main_run = runs[0] if runs else None
    if len(runs) > 1:
        notes.append(f"several run ids in one state folder: {runs}")

    # 3. ledger: tagged, appended per product; an earlier import of this label is replaced
    for name, rows in ledger_rows.items():
        rows = [_redact_obj(r) | {"run_label": label, "kind": kind, "run_id": r.get("run_id") or main_run} for r in rows]
        dst = root / "ledger" / name
        kept = [r for r in jsonl(dst) if r.get("run_label") != label]
        write_jsonl(dst, kept + rows)

    # 4. conversations and molds
    for p in sorted((src / "conversations").glob("*.jsonl")) if (src / "conversations").exists() else []:
        dst = root / "conversations" / f"{label}-{p.name}"
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_text(redact(p.read_text(encoding="utf-8")), encoding="utf-8", newline="\n")
    made = {Path(n).stem for n in ledger_rows} - {"model-calls"}  # products this run built; a snapshot may carry others' folders
    for prod in sorted((src / "products").iterdir()) if (src / "products").exists() else []:
        if prod.name not in made:
            continue
        out = root / "molds" / prod.name / label
        for f in ("mold.md", "mold.json", "RELEASE.md"):
            if (prod / f).exists():
                out.mkdir(parents=True, exist_ok=True)
                (out / f).write_text(redact((prod / f).read_text(encoding="utf-8")), encoding="utf-8", newline="\n")
        for f in sorted((src / "checks" / prod.name).glob("coverage-*.json")) if (src / "checks" / prod.name).exists() else []:
            out.mkdir(parents=True, exist_ok=True)
            shutil.copy(f, out / f.name)

    # 5. deliveries, with one line per request_id
    for rid in runs:
        d = src / "deliveries" / rid
        if not d.exists():
            continue
        copy_tree(d, root / "deliveries" / rid)
        rows = jsonl(d / "deliveries.jsonl")
        summ = delivery_summary(rows)
        (root / "deliveries" / rid / "summary.json").write_text(json.dumps({
            "run_id": rid, "label": label, "kind": kind, "rows": len(rows), "request_ids": len(summ),
            "by_version": {v: sum(s["answered_by_version"] == v for s in summ) for v in sorted({str(s["answered_by_version"]) for s in summ})},
            "deliveries": summ}, indent=1, ensure_ascii=False), encoding="utf-8", newline="\n")
        if debrief:
            answered = ((debrief.get("hidden_event_counts") or {}).get("endpoint.answered"))
            if answered is not None and answered != len(summ):
                notes.append(f"Sim Hours counted {answered} answered calls; deliveries.jsonl holds {len(summ)} request_ids")

    # 6. releases: rows of this label replaced; each commit must be in a ledger deploy line
    rel = release_rows((src / "RELEASES.md").read_text(encoding="utf-8")) if (src / "RELEASES.md").exists() else []
    deploys = [r for rows in ledger_rows.values() for r in rows if r.get("stage") in ("deploy", "release", "switch")]
    shas = {str(r.get("release_commit") or r.get("commit") or "") for r in deploys} - {""}
    matched = []
    for row in rel:
        sha = row[3].strip("`")
        ok = any(s.startswith(sha) or sha.startswith(s) for s in shas)
        matched.append({"time": row[0], "product": row[1], "version": row[2], "commit": sha, "in_ledger": ok})
        if not ok:
            problems.append(f"release {row[1]} {row[2]} commit {sha} matches no ledger deploy line")
        if row[1] != HALDEN and row[0] < FRIDAY_OPEN:
            problems.append(f"release {row[1]} {row[2]} at {row[0]} is before Friday 06:00 UTC")
    top = root / "RELEASES.md"
    text = top.read_text(encoding="utf-8") if top.exists() else HEAD
    keep = [l for l in text.splitlines() if f": {label}]" not in l]
    new = [f"| {r[0]} | {r[1]} | {r[2]} | {r[3]} | {r[4]} | {r[5]} | {r[6]} [{kind}: {label}] |" for r in rel]
    top.write_text("\n".join(keep + new) + "\n", encoding="utf-8", newline="\n")

    # 7. nothing secret left anywhere written
    for f in list(run_dir.rglob("*")) + [root / "RELEASES.md"]:
        if f.is_file() and f.suffix in (".json", ".jsonl", ".md", ".txt", ".py"):
            t = f.read_text(encoding="utf-8", errors="replace")
            if any(p.search(t) for p in SECRETS[:6]):
                problems.append(f"secret-looking text left in {f.relative_to(root)}")
    check = {"label": label, "kind": kind, "run_ids": runs, "releases": matched, "problems": problems, "notes": notes,
             "ledger_lines": {k: len(v) for k, v in ledger_rows.items()}}
    (run_dir / "import-check.json").write_text(json.dumps(check, indent=1), encoding="utf-8", newline="\n")
    print(json.dumps(check, indent=1))
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
