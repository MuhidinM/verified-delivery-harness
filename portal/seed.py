"""Demo-mode seed: a DATA_ROOT where v1.0.0 of the Larkspur box desk is already built, gated and live, so the portal starts in seconds.

The source is rehearsal reh-3b (19 Dec 2026, 08:04-09:39 UTC build of 1.0.0, 26 of 29 cases right, 0 unsafe moves). `pack()` takes
from it only what a restart needs and writes portal/seed/reh-3b.zip, so the demo does not depend on the scratchpad surviving:
  products/larkspur-pantry/   the product's own git repo, reset to its v1.0.0 tag (the change makes a fresh 1.1.0 commit live)
  checks/larkspur-pantry/     1.0.0.json, gate.jsonl (the 1.0.0 rounds), struck.jsonl
  conversations/larkspur-order-1.jsonl, ledger/larkspur-pantry.jsonl (order-1 rows)
  state/deployed/larkspur-pantry/1.0.0/app.py, state/larkspur-pantry.json (version 1.0.0, its mold and checks)
  prebuilt/1.1.0/             app.py, mold.json, cases.json, waived.json, gate.jsonl of the change as reh-3b built and gated it
`make()` unpacks that into a fresh folder and writes the harness store (state/h.db) the way the harness itself leaves it after a
release, so the harness's own restart path (frontdoor._rehydrate, Factory.restore) brings 1.0.0 back.
"""
from __future__ import annotations

import io
import json
import shutil
import subprocess
import tempfile
import time
import zipfile
from pathlib import Path

PRODUCT = "larkspur-pantry"
ORDER_ID = "larkspur-order-1"
HERE = Path(__file__).resolve().parent
ZIP = HERE / "seed" / "reh-3b.zip"
SOURCE = Path("C:/Users/Coop/AppData/Local/Temp/claude/s/754554512744/scratchpad/reh-3b")
BUILT_NOTE = "v1.0.0 live (built in rehearsal reh-3b, 19 Dec 08:04-09:39 UTC)"


def _git(repo, *a) -> str:
    return subprocess.run(["git", *a], cwd=repo, capture_output=True, text=True, check=True).stdout


def _rows(path: Path, keep=lambda r: True) -> list[dict]:
    out = []
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if keep(r):
                out.append(r)
    return out


def _jsonl(rows) -> str:
    return "".join(json.dumps(r) + "\n" for r in rows)


def pack(src: Path = SOURCE, out: Path = ZIP) -> Path:
    """Writes the seed zip from a finished rehearsal folder."""
    src = Path(src)
    with tempfile.TemporaryDirectory() as tmp:
        t = Path(tmp)
        repo = t / "products" / PRODUCT
        shutil.copytree(src / "products" / PRODUCT, repo)
        pre = t / "prebuilt" / "1.1.0"
        pre.mkdir(parents=True)
        (pre / "app.py").write_text(_git(repo, "show", "v1.1.0:app.py"), encoding="utf-8", newline="\n")
        (pre / "mold.json").write_text(_git(repo, "show", "v1.1.0:mold.json"), encoding="utf-8", newline="\n")
        mold_1 = json.loads(_git(repo, "show", "v1.0.0:mold.json"))
        _git(repo, "reset", "-q", "--hard", "v1.0.0")
        _git(repo, "tag", "-d", "v1.1.0")
        _git(repo, "reflog", "expire", "--expire=now", "--all")
        _git(repo, "gc", "-q", "--prune=now")
        checks = src / "checks" / PRODUCT
        (pre / "cases.json").write_text((checks / "1.1.0.json").read_text(encoding="utf-8"), encoding="utf-8")
        gate = _rows(checks / "gate.jsonl")
        last = [r for r in gate if r.get("version") == "1.1.0"]
        waived = [{"check": f["id"], "rules": f["rules"], "fails": f["fails"], "closed_without_act": bool(f.get("closed_without_act"))}
                  for f in (last[-1]["failed"] if last else [])]
        (pre / "waived.json").write_text(json.dumps(waived, indent=1), encoding="utf-8")
        (pre / "gate.jsonl").write_text(_jsonl(last), encoding="utf-8")
        c = t / "checks" / PRODUCT
        c.mkdir(parents=True)
        shutil.copy(checks / "1.0.0.json", c / "1.0.0.json")
        shutil.copy(checks / "struck.jsonl", c / "struck.jsonl")
        (c / "gate.jsonl").write_text(_jsonl(r for r in gate if r.get("version") == "1.0.0"), encoding="utf-8")
        (t / "conversations").mkdir()
        shutil.copy(src / "conversations" / f"{ORDER_ID}.jsonl", t / "conversations" / f"{ORDER_ID}.jsonl")
        (t / "ledger").mkdir()
        (t / "ledger" / f"{PRODUCT}.jsonl").write_text(_jsonl(_rows(src / "ledger" / f"{PRODUCT}.jsonl", lambda r: r.get("order_id") == ORDER_ID)),
                                                         encoding="utf-8")
        dep = t / "state" / "deployed" / PRODUCT / "1.0.0"
        dep.mkdir(parents=True)
        shutil.copy(src / "state" / "deployed" / PRODUCT / "1.0.0" / "app.py", dep / "app.py")
        st = json.loads((src / "state" / f"{PRODUCT}.json").read_text(encoding="utf-8"))
        cases = json.loads((checks / "1.0.0.json").read_text(encoding="utf-8"))
        st |= {"version": "1.0.0", "versions": ["1.0.0"], "mold": mold_1, "cases": cases}
        (t / "state" / f"{PRODUCT}.json").write_text(json.dumps(st), encoding="utf-8")
        out.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            for p in sorted(t.rglob("*")):
                if p.is_file():
                    z.write(p, p.relative_to(t).as_posix())
    return out


def make(data: Path, run_id: str | None = None, world_url: str = "http://127.0.0.1:9100/world/mcp", zip_path: Path = ZIP) -> dict:
    """Unpacks the seed into data (a new folder) and writes the harness store. Returns the order's world cfg."""
    from harness.store import Store
    from tests.e2e_drive import HOOK_SECRET

    data = Path(data)
    data.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path) as z:
        z.extractall(data)
    for d in ("refs/heads", "refs/tags", "objects/info", "objects/pack"):  # git needs these folders; a zip keeps no empty ones
        (data / "products" / PRODUCT / ".git" / d).mkdir(parents=True, exist_ok=True)
    run_id = run_id or f"larkspur-live-{int(time.time())}"
    cfg = {"mcp_url": world_url, "factory_token": "ft", "app_token": "at", "webhook_secret": HOOK_SECRET, "expires_at": "2027-01-01T00:00:00Z"}
    s = Store(data / "state" / "h.db")
    try:
        s.put("run_id", run_id)
        s.put("factory_product", PRODUCT)
        s.put("app_world", {"mcp_url": world_url, "app_token": "at", "run_id": run_id})
        s.put("webhook_secrets", [HOOK_SECRET])
        s.put("live_version", "1.0.0")
        s.put("last_live_version", "1.0.0")
        s.put("handover_channel", "accounts")
        s.put("switch_history", [{"at": time.time(), "from": None, "to": "1.0.0", "reason": f"order {ORDER_ID} (built in rehearsal reh-3b)",
                                  "inflight_on_old_at_switch": 0}])
        from rehearsal.larkspur import client
        body = {"order_id": ORDER_ID, "kind": "new_product", "request_text": client.REQUEST, "virtual_now": client.at(-12), "run_id": run_id,
                "client_name": client.NAME, "world": cfg, "product_id": PRODUCT}
        answer = {"accepted": True, "product_id": PRODUCT, "message": f"new_product order {ORDER_ID} accepted; working in background"}
        s.add_order(ORDER_ID, run_id, "new_product", PRODUCT, body)
        s.put(f"order_answer:{ORDER_ID}", answer)
        sha = _git(data / "products" / PRODUCT, "rev-parse", "v1.0.0").strip()
        st = json.loads((data / "state" / f"{PRODUCT}.json").read_text(encoding="utf-8"))
        release = {"product_id": PRODUCT, "version": "1.0.0", "repo_url": "local", "commit_sha": sha,
                   "notes": f"{len(st.get('cases') or [])} checks gated it (reh-3b)"}
        s.set_order(ORDER_ID, state="live", stage="live", note=BUILT_NOTE, release=release)
        s.event("order.seeded", order_id=ORDER_ID, version="1.0.0", source="rehearsal reh-3b")
    finally:
        s.db.close()
    return cfg


if __name__ == "__main__":
    import sys
    print(pack(Path(sys.argv[1]) if len(sys.argv) > 1 else SOURCE))
