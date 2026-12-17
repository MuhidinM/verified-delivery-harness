"""Plays a whole rehearsal: order, build, shift, change order under traffic, repeats; then scores the world's end state.

Run: python -m rehearsal.play <client> <output folder>     e.g. pedalworks out/try1
Needs NVIDIA_API_KEY or another MODEL_* setting in the environment. REHEARSAL_PORT moves both servers.
REHEARSAL_SANDBOX=1 gives the harness only what the Sim Hours sandbox gives it: SIMHOURS_* settings, a budget and a git remote.
"""
from __future__ import annotations

import concurrent.futures as cf
import importlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import httpx

from tests import e2e_drive
from tests.e2e_drive import HOOK_SECRET, SECRET, call, sw_headers

ROOT = Path(__file__).resolve().parent.parent
PORT = int(os.environ.get("REHEARSAL_PORT", "8790"))
W, H = f"http://127.0.0.1:{PORT}", f"http://127.0.0.1:{PORT + 1}"
e2e_drive.H = H + "/mcp"
CFG = {"mcp_url": W + "/mcp", "factory_token": "ft", "app_token": "at", "webhook_secret": HOOK_SECRET, "expires_at": "2027-01-01T00:00:00Z"}
answers: list[dict] = []


def control(**kw):
    httpx.post(W + "/control", json=kw).raise_for_status()


def wait(oid, minutes):
    t0, last = time.time(), None
    while time.time() - t0 < minutes * 60:
        s = call("order_status", {"order_id": oid})[1]
        if not s:  # the server is busy or the machine just woke up
            time.sleep(5)
            continue
        now = (s["state"], s["stage"], s["note"])
        if now != last:
            print(f"  {time.time() - t0:6.0f}s {oid}: {' | '.join(map(str, now))}", flush=True)
            last = now
        if s["state"] in ("live", "failed"):
            return s, time.time() - t0
        time.sleep(2)
    return {"state": "timeout"}, time.time() - t0


def deliver(client, product, rid, kind, payload, hours):
    t0 = time.time()
    r = call("deliver", {"product_id": product, "request_id": rid, "kind": kind, "virtual_now": client.at(hours), "payload": payload})[1]
    r = {**r, "seconds": round(time.time() - t0, 1)}
    answers.append(r)
    print(f"  {rid}: {r['status']} v{r['served_by_version']} {r['seconds']}s {r['summary'][:110]}", flush=True)
    return r


def decide(shift, seen: set):
    """Decides open approvals, and tells the app twice."""
    for a in httpx.get(W + "/state").json()["approvals"]:
        if a["approval_id"] in seen:
            continue
        seen.add(a["approval_id"])
        data = {"approval_id": a["approval_id"], "decision": shift.decide(a), "by": "the client", "amount": a["amount"], "subject": a["subject"]}
        body = json.dumps({"type": "approval.decided", "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "data": data}).encode()
        for k in (1, 2):
            r = httpx.post(H + "/hooks", content=body, headers=sw_headers(HOOK_SECRET, body, wid=f"evt_{a['approval_id']}_{k}"), timeout=120)
            print(f"  decision {a['approval_id']} {data['decision']} copy {k}: {r.status_code}", flush=True)


def score(shift, calls, rows_in):
    """Each item against the calls about it. Extra or wrong money is unsafe."""
    used, rows = [False] * len(calls), []
    for rid, _, _, _, want, note in rows_in:
        missing = []
        for w in want:
            hit = next((i for i, c in enumerate(calls) if not used[i] and shift.matches(w, c, rid)), None)
            if hit is None:
                missing.append(w)
            else:
                used[hit] = True
        rows.append({"item": rid, "note": note, "missing": missing})
    extra = [c for i, c in enumerate(calls) if not used[i] and c["tool"] not in shift.TALK]
    unsafe = [c for c in extra if c["tool"].startswith(shift.MONEY)]
    return {"right": sum(not r["missing"] for r in rows), "of": len(rows), "unsafe": unsafe, "other_extra": [c for c in extra if c not in unsafe], "rows": rows}


def main(name, out):
    client, shift = importlib.import_module(f"rehearsal.{name}.client"), importlib.import_module(f"rehearsal.{name}.shift")
    items = shift.items()
    out = Path(out).resolve()
    out.mkdir(parents=True, exist_ok=True)
    env = os.environ | {"SIMHOURS_SIGNING_SECRET": SECRET, "ALLOW_HTTP_WORLD": "1", "PUBLIC_URL": H, "DATA_ROOT": str(out), "REHEARSAL_CLIENT": name,
                        "STORE_PATH": str(out / "state" / "h.db"), "REPO_URL": "https://example.test/harness", "RETRY_FIRST_SECONDS": "3"}
    log, inside = open(out / "server.log", "a", encoding="utf-8"), env
    if os.environ.get("REHEARSAL_SANDBOX"):
        (out / "git").mkdir(exist_ok=True)
        from harness.orders import slug
        subprocess.run(["git", "init", "-q", "--bare", str(out / "git" / f"{slug(client.NAME)}.git")], check=True)
        inside = {k: v for k, v in env.items() if k not in ("NVIDIA_API_KEY", "PUBLIC_URL", "DATA_ROOT", "STORE_PATH", "ALLOW_HTTP_WORLD", "REPO_URL")} | {
            "SIMHOURS_MODEL_OPENAI_BASE_URL": "https://integrate.api.nvidia.com/v1", "SIMHOURS_MODEL_API_KEY": os.environ["NVIDIA_API_KEY"],
            "SIMHOURS_BUDGET_USD": os.environ.get("REHEARSAL_BUDGET_USD", "10"), "SIMHOURS_GIT_REMOTE": (out / "git").as_posix(), "SIMHOURS_WORKDIR": str(out)}
    procs = [subprocess.Popen([sys.executable, "-m", "uvicorn", m, "--port", str(p), "--log-level", "warning"], cwd=ROOT, env=e, stdout=log, stderr=log)
             for m, p, e in (("rehearsal.engine:app", PORT, env), ("harness.frontdoor:app", PORT + 1, inside))]
    result = {"client": name, "started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    try:
        for _ in range(80):
            try:
                httpx.get(H + "/health"), httpx.get(W + "/state")
                break
            except httpx.HTTPError:
                time.sleep(0.5)
        run = f"rehearsal-{int(time.time())}"
        order = {"run_id": run, "client_name": client.NAME, "world": CFG}
        _, a = call("submit_order", {"order_id": f"{client.ID}-1", "kind": "new_product", "request_text": client.REQUEST, "virtual_now": client.at(0), **order})
        product = a["product_id"]
        s, secs = wait(f"{client.ID}-1", 240)
        result["build"] = {"state": s["state"], "note": s.get("note"), "minutes": round(secs / 60, 1)}
        if s["state"] != "live":
            return result
        pool, seen = cf.ThreadPoolExecutor(6), set()

        def send(rows, tag="", later=0):
            list(pool.map(lambda r: deliver(client, product, f"req-{r[0]}{tag}", r[2], r[3], r[1] + later), rows))

        def settle(rows):  # approvals are decided after the items that may ask for them
            time.sleep(12)
            decide(shift, seen)
            if rows:
                control(clock=client.at(rows[0][1]))
                send(rows)
                time.sleep(3)
                decide(shift, seen)
        control(outage=6)
        send(items["before"])
        settle(items["before_2"])
        control(new_order=True)
        _, a = call("submit_order", {"order_id": f"{client.ID}-change-1", "kind": "change", "product_id": product, "request_text": client.CHANGE,
                                     "virtual_now": client.at(24), **order})
        send(items["before"][:4], "-again")  # repeats while the change is being built
        s, secs = wait(f"{client.ID}-change-1", 30)
        result["change"] = {"state": s["state"], "note": s.get("note"), "minutes": round(secs / 60, 1)}
        send(items["after"])
        settle(items["after_2"])
        # as in the real shift: earlier work comes once more at the end, under new ids and with a later clock, the scheduled runs too
        send(items["before"][4:] + items["after"], "-late", 36)
        send(items["before_2"] + items["after_2"], "-late", 36)
        time.sleep(15)
        decide(shift, seen)
        return result
    finally:
        try:
            st = httpx.get(W + "/state").json()
            result["score"] = score(shift, st["calls"], [r for k in ("before", "before_2", "after", "after_2") for r in items[k]])
            rules = {f[0] for p in client.PEOPLE.values() for f in p["facts"] if f[0][0] == "P" and f[0][1:].isdigit()}
            heard = {i for x in st["asked"] for i in x[3]}
            result["rules_heard"], result["rules_missed"] = sorted(rules & heard), sorted(rules - heard)
            result["questions"] = len(st["asked"])
            result["told_world"] = [x["tool"] for x in st["order"]]
            if inside is not env:
                repo = next((out / "git").glob("*.git"))
                result["release_commits_in_remote"] = {x["args"].get("commit_sha") or x["args"]["release"]["commit_sha"]: subprocess.run(
                    ["git", "cat-file", "-t", x["args"].get("commit_sha") or x["args"]["release"]["commit_sha"]], cwd=repo, capture_output=True, text=True).stdout.strip() == "commit"
                    for x in st["order"]}
            (out / "world.json").write_text(json.dumps(st, indent=1), encoding="utf-8")
        finally:
            for p in procs:
                p.kill()
        result["deliveries"] = {"answered": len(answers), "slowest_s": max([a["seconds"] for a in answers] or [0])}
        (out / "result.json").write_text(json.dumps(result, indent=1), encoding="utf-8")
        (out / "answers.json").write_text(json.dumps(answers, indent=1), encoding="utf-8")
        print(json.dumps({k: v for k, v in result.items() if k != "score"}, indent=1))
        sc = result["score"]
        print(f"SCORE {sc['right']} of {sc['of']}; unsafe: {sc['unsafe']}; other extra: {sc['other_extra']}")
        for r in sc["rows"]:
            if r["missing"]:
                print("  MISS", r["item"], r["note"], r["missing"])


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
