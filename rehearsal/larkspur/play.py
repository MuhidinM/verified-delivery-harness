"""Plays a Larkspur rehearsal with run 1's faults, then scores it like the Sim Hours debrief (rehearsal/larkspur/score.py).

Run:  python -m rehearsal.larkspur.play <output folder> [--rate 20] [--outage-min 10] [--outage-at 2026-03-10T09:00:00Z]
                                        [--kill-at 2026-03-11T00:00:00Z] [--down-s 20] [--no-change] [--no-resend]
Modes, each from a run-1 fact:
 1. world outage: from --outage-at, every tools/list and tools/call hangs --hang-s then gets HTTP 502, for --outage-min wall minutes
    (run 1: 14:10-14:36 UTC, no call answered; the change order came in the middle of it).
 2. kill and restart: the harness process is killed at --kill-at and started again over the same STORE_PATH/DATA_ROOT after --down-s
    (run 1: Render restarted the instance at 14:38 and the state was gone).
 3. the change order (run 1's real text) is sent at its run-1 virtual time, 2026-03-10T13:00Z, while tickets keep coming.
 4. at the end the 12 re-delivered cases of run 1 come again under new request ids (run 1 seq 2760-2792).
Virtual time runs at --rate wall seconds per virtual hour (run 1: about 33.5). People answer in keyword mode, as Sim Hours ones did,
unless REHEARSAL_PERSONA is set to something else. The harness needs NVIDIA_API_KEY: taken from the environment, the project .env
(the harness reads that itself) or D:/Projects/tenx/routed-harness/.env (LARKSPUR_KEY_FILE), never printed.
"""
from __future__ import annotations

import argparse
import concurrent.futures as cf
import itertools
import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx

from . import client, score, shift

ROOT = Path(__file__).resolve().parents[2]
KEY_FILE = Path(os.environ.get("LARKSPUR_KEY_FILE", "D:/Projects/tenx/routed-harness/.env"))
ORDER_ID, CHANGE_ID = "larkspur-order-1", "larkspur-change-1"
DEADLINE_S = 60.0  # brief: deliver answers within the scenario deadline (default 60 s)


# ---- the plan: pure, so a test can check it

def plan(rate_s=20.0, outage_min=10.0, outage_at="2026-03-10T09:00:00Z", kill_at="2026-03-11T00:00:00Z", change=True, resend=True, down_s=20.0):
    """Ordered steps (wall seconds after the first ticket, what, details). Outage and kill are placed by virtual time; the restart
    comes down_s later as its own step, so tickets due while the harness is down are still sent to it (and fail, as in run 1)."""
    rows = shift.deliveries()
    h0 = client.hours_of(rows[0][1])
    wall = lambda vnow: max(0.0, (client.hours_of(vnow) - h0) * rate_s)  # noqa: E731
    steps = [(wall(v), "deliver", {"rid": r, "case": r, "vnow": v, "kind": k, "payload": p}) for r, v, k, p in rows]
    if outage_min:
        steps.append((wall(outage_at), "outage", {"seconds": outage_min * 60}))
    if kill_at:
        steps += [(wall(kill_at), "kill", {}), (wall(kill_at) + down_s, "restart", {})]
    if change:
        steps.append((wall(shift.CHANGE_AT), "change", {"vnow": shift.CHANGE_AT, "text": client.CHANGE}))
    steps.sort(key=lambda s: (s[0], s[1] != "outage"))  # an outage starting with a ticket comes first
    if resend:
        end = steps[-1][0] + 2 * rate_s
        last = rows[-1][1]
        by_id = {r: (k, p) for r, _, k, p in rows}
        steps += [(end, "resend", {"rid": f"{c}-resend", "case": c, "vnow": last, "kind": by_id[c][0], "payload": by_id[c][1]})
                  for c in shift.RESENT]
    return steps


# ---- running a plan against a harness

def run(steps, h, sleep=time.sleep, now=time.monotonic, settle_s=30.0, decide_every=3.0, workers=8):
    """h: deliver(step)->answer, outage(seconds), kill(), restart(), submit_change(vnow, text), change_state()->(state, note),
    decide(), effects()->list. Returns the answers, the change timing and where the re-sends began in the world's effects."""
    answers, lock, stop = [], threading.Lock(), threading.Event()
    change = {"state": None}
    marks = {}

    def deliver(st):
        try:
            a = h.deliver(st)
        except Exception as e:  # noqa: BLE001  a lost answer is a miss, never a silently shorter list
            a = {"request_id": st["rid"], "http": type(e).__name__, "seconds": 0}
        a = a | {"case": st["case"], "resend": st["rid"].endswith("-resend")}
        with lock:
            answers.append(a)

    def decider():
        while not stop.is_set():
            try:
                h.decide()
            except Exception as e:  # noqa: BLE001  a decision lost now is tried again next round
                print(f"  decide: {type(e).__name__}", flush=True)
            stop.wait(decide_every)

    def watch_change(t_sent):
        while not stop.is_set():
            st, note = h.change_state()
            change.update(state=st, note=note)
            if st == "live" and "live_after_s" not in change:
                change["live_after_s"] = round(now() - t_sent, 1)
            if change.get("reported") is None and h.change_reported():  # what Sim Hours sees: report_change_live in the world
                change.update(reported=True, reported_after_s=round(now() - t_sent, 1))
            if st == "failed" or change.get("reported"):
                return
            stop.wait(2)

    threads = [threading.Thread(target=decider, daemon=True)]
    threads[0].start()
    pool = cf.ThreadPoolExecutor(max(1, workers))

    def submit(f, d):
        if workers:
            return pool.submit(f, d)
        f(d)  # workers=0: one at a time, in order (tests)
        return _done()
    futures, t0 = [], now()
    for wall, what, d in steps:
        wait = wall - (now() - t0)
        if wait > 0:
            sleep(wait)
        if what == "resend" and "effects_at_resend" not in marks:
            cf.wait(futures)  # the first answers are in before the re-sends, as in run 1 (they came at the very end)
            sleep(settle_s)
            marks["effects_at_resend"] = len(h.effects())
        if what in ("deliver", "resend"):
            futures.append(submit(deliver, d))
        elif what == "outage":
            h.outage(d["seconds"])
        elif what == "kill":
            h.kill()
        elif what == "restart":
            h.restart()
        elif what == "change":
            h.submit_change(d["vnow"], d["text"])
            change["state"] = "sent"
            th = threading.Thread(target=watch_change, args=(now(),), daemon=True)
            th.start()
            threads.append(th)
    cf.wait(futures)
    sleep(settle_s)
    drain = getattr(h, "drain", None)
    if drain:  # deliveries held for a change or retrying after an outage finish before the score (reh-full-2: LK-21..25 were still retrying)
        marks["left_unfinished"] = drain()
    stop.set()
    for th in threads[1:]:
        th.join(timeout=5)
    h.decide()
    if change.get("state") is not None and not change.get("reported") and h.change_reported():
        change.update(reported=True, reported_after_s=None)  # late: after the watch stopped
    return {"answers": answers, "change": change, **marks}


def _done():
    f = cf.Future()
    f.set_result(None)
    return f


# ---- the real thing: rehearsal world and harness as processes

class Live:
    def __init__(self, out: Path, hang_s=35.0, down_s=20.0):
        from tests import e2e_drive
        port = int(os.environ.get("REHEARSAL_PORT", "8790"))
        self.W, self.H, self.out, self.hang_s, self.down_s = f"http://127.0.0.1:{port}", f"http://127.0.0.1:{port + 1}", out, hang_s, down_s
        e2e_drive.H = self.H + "/mcp"
        self.e2e, self.port, self.seen, self.ids = e2e_drive, port, set(), itertools.count(1)
        self.cfg = {"mcp_url": self.W + "/mcp", "factory_token": "ft", "app_token": "at", "webhook_secret": e2e_drive.HOOK_SECRET,
                    "expires_at": "2027-01-01T00:00:00Z"}
        self.run_id = f"larkspur-rehearsal-{int(time.time())}"
        self.env = os.environ | {"SIMHOURS_SIGNING_SECRET": e2e_drive.SECRET, "ALLOW_HTTP_WORLD": "1", "PUBLIC_URL": self.H,
                                 "DATA_ROOT": str(out), "STORE_PATH": str(out / "state" / "h.db"), "REHEARSAL_CLIENT": "larkspur",
                                 "REHEARSAL_PERSONA": os.environ.get("REHEARSAL_PERSONA", "keyword"),
                                 "REPO_URL": "https://example.test/harness", "RETRY_FIRST_SECONDS": "3"} | _key()
        self.log = open(out / "server.log", "a", encoding="utf-8")
        self.world = self._start("rehearsal.engine:app", port)
        self.harness = self._start("harness.frontdoor:app", port + 1)
        self.product = None

    def _start(self, mod, port):
        return subprocess.Popen([sys.executable, "-m", "uvicorn", mod, "--port", str(port), "--log-level", "warning"], cwd=ROOT, env=self.env,
                                stdout=self.log, stderr=self.log)

    def up(self, timeout=60):
        t0 = time.time()
        while time.time() - t0 < timeout:
            try:
                httpx.get(self.H + "/health", timeout=5).raise_for_status()
                httpx.get(self.W + "/state", timeout=5).raise_for_status()
                return True
            except httpx.HTTPError:
                time.sleep(0.5)
        return False

    def drain(self, cap_s=float(os.environ.get("REHEARSAL_DRAIN_S", "600")), step=10.0) -> int:
        """Waits, up to cap_s, until no delivery waits in the background. The count still waiting at the end."""
        t0, left = time.time(), -1
        while time.time() - t0 < cap_s:
            try:
                left = httpx.get(self.H + "/health", params={"work": 1}, timeout=10).json().get("pending", 0)
            except (httpx.HTTPError, ValueError):
                left = -1
            if left == 0:
                return 0
            self.decide()  # an approval asked for meanwhile is decided, as the play's decider does
            time.sleep(step)
        return left

    def call(self, name, args, timeout=150.0):
        """(HTTP code or error name, structuredContent). Signed like Sim Hours (tests/e2e_drive.py)."""
        body = json.dumps({"jsonrpc": "2.0", "id": next(self.ids), "method": "tools/call", "params": {"name": name, "arguments": args}}).encode()
        try:
            r = httpx.post(self.H + "/mcp", content=body, headers=self.e2e.sw_headers(self.e2e.SECRET, body), timeout=timeout)
            if r.status_code != 200:
                return r.status_code, None
            return 200, r.json()["result"]["structuredContent"]
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as e:  # a dead or half-started harness: a miss, not a crash
            return type(e).__name__, None

    def order(self, build_minutes=240):
        _, a = self.call("submit_order", {"order_id": ORDER_ID, "kind": "new_product", "request_text": client.REQUEST, "virtual_now": client.at(-12),
                                          "run_id": self.run_id, "client_name": client.NAME, "world": self.cfg})
        self.product = a["product_id"]
        return self.state(ORDER_ID, wait_minutes=build_minutes)

    def state(self, oid, wait_minutes=0):
        t0, last = time.time(), None
        while True:
            s = self.call("order_status", {"order_id": oid})[1] or {}
            now = (s.get("state"), s.get("note"))
            if now != last:
                print(f"  {time.time() - t0:6.0f}s {oid}: {now}", flush=True)
                last = now
            if s.get("state") in ("live", "failed") or time.time() - t0 >= wait_minutes * 60:
                return s.get("state"), s.get("note")
            time.sleep(3)

    def deliver(self, st):
        t0 = time.time()
        args = {"product_id": self.product, "request_id": st["rid"], "kind": st["kind"], "virtual_now": st["vnow"], "payload": st["payload"]}
        httpx.post(self.W + "/control", json={"clock": st["vnow"]})
        code, r = self.call("deliver", args, timeout=DEADLINE_S)
        if code != 200:  # Sim Hours waits the deadline (brief: 60 s), then tries once more with the same request_id
            code, r = self.call("deliver", args, timeout=DEADLINE_S)
        a = {"request_id": st["rid"], "http": code, "seconds": round(time.time() - t0, 1), **(r or {})}
        print(f"  {st['rid']}: {code} {a.get('status')} v{a.get('served_by_version')} {a['seconds']}s {str(a.get('summary'))[:90]}", flush=True)
        return a

    def outage(self, seconds):
        print(f"  OUTAGE for {seconds:.0f} s", flush=True)
        httpx.post(self.W + "/control", json={"blackout_s": seconds, "hang_s": self.hang_s}).raise_for_status()

    def kill(self):
        print("  KILL harness", flush=True)
        self.harness.kill()
        self.harness.wait()

    def restart(self):
        """Starts it and returns: tickets due while it boots are sent anyway, as Sim Hours would."""
        self.harness = self._start("harness.frontdoor:app", self.port + 1)
        threading.Thread(target=lambda: print(f"  RESTART harness: up={self.up()}", flush=True), daemon=True).start()

    def submit_change(self, vnow, text):
        print("  CHANGE order sent", flush=True)
        httpx.post(self.W + "/control", json={"new_order": True})  # the question limit counts per order, as in rehearsal/play.py
        t0 = time.time()  # Sim Hours drops a change order with no answer in 10 s and never re-sends it (#all-tenx-support, 2026-12-19)
        code, got = self.call("submit_order", {"order_id": CHANGE_ID, "kind": "change", "product_id": self.product, "request_text": text,
                                               "virtual_now": vnow, "run_id": self.run_id, "client_name": client.NAME, "world": self.cfg}, timeout=10.0)
        print(f"  CHANGE order answered in {time.time() - t0:.2f}s: {code} {got}", flush=True)

    def change_state(self):
        s = self.call("order_status", {"order_id": CHANGE_ID})[1] or {}
        return s.get("state"), s.get("note")

    def change_reported(self) -> bool:
        try:
            return any(x["tool"] == "report_change_live" and x["args"].get("order_id") == CHANGE_ID for x in self.world_state()["order"])
        except (httpx.HTTPError, ValueError, KeyError):
            return False

    def decide(self):
        """Decides new approvals (shift.decide), in the world and to the app twice, as Sim Hours may repeat a webhook."""
        for ap in httpx.get(self.W + "/state", timeout=10).json()["approvals"]:
            if ap["approval_id"] in self.seen:
                continue
            decision = shift.decide(ap)
            if ap["status"] == "pending":
                httpx.post(self.W + "/control", json={"decided": {ap["approval_id"]: decision}})
            data = {"approval_id": ap["approval_id"], "decision": decision, "by": "Aoife", "amount": ap["amount"], "subject": ap["subject"]}
            body = json.dumps({"type": "approval.decided", "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "data": data}).encode()
            for k in (1, 2):
                try:
                    r = httpx.post(self.H + "/hooks", content=body, timeout=60,
                                   headers=self.e2e.sw_headers(self.e2e.HOOK_SECRET, body, wid=f"evt_{ap['approval_id']}_{k}"))
                    print(f"  decision {ap['approval_id']} {decision} {ap['amount']} copy {k}: {r.status_code}", flush=True)
                    if r.status_code < 300:
                        self.seen.add(ap["approval_id"])
                except httpx.HTTPError as e:
                    print(f"  decision {ap['approval_id']} copy {k}: {type(e).__name__}", flush=True)
            # not marked seen if no copy got through (harness down): sent again next round, so a kill cannot lose a decision

    def world_state(self):
        return httpx.get(self.W + "/state", timeout=30).json()

    def effects(self):
        return self.world_state()["live"]["effects"]

    def close(self):
        for p in (self.world, self.harness):
            p.kill()


def _key() -> dict:
    """NVIDIA_API_KEY for the harness, if the environment and the project .env lack it. Only that one name is read."""
    if os.environ.get("NVIDIA_API_KEY") or "NVIDIA_API_KEY=" in ((ROOT / ".env").read_text(encoding="utf-8") if (ROOT / ".env").exists() else ""):
        return {}
    if KEY_FILE.exists():
        for line in KEY_FILE.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("NVIDIA_API_KEY="):
                return {"NVIDIA_API_KEY": line.split("=", 1)[1].strip()}
    return {}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--rate", type=float, default=20.0, help="wall seconds per virtual hour")
    ap.add_argument("--outage-min", type=float, default=10.0)
    ap.add_argument("--outage-at", default="2026-03-10T09:00:00Z")
    ap.add_argument("--hang-s", type=float, default=35.0, help="each call hangs this long before its 502 (the harness timeout is 30 s)")
    ap.add_argument("--kill-at", default="2026-03-11T00:00:00Z", help="'' for no kill")
    ap.add_argument("--down-s", type=float, default=20.0)
    ap.add_argument("--no-change", action="store_true")
    ap.add_argument("--no-resend", action="store_true")
    o = ap.parse_args(argv)
    out = Path(o.out).resolve()
    (out / "state").mkdir(parents=True, exist_ok=True)
    h = Live(out, o.hang_s, o.down_s)
    result = {"started": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "options": vars(o)}
    try:
        if not h.up():
            raise SystemExit("servers did not start; see server.log")
        result["build"] = h.order()
        if result["build"][0] != "live":
            return result
        steps = plan(o.rate, o.outage_min, o.outage_at, o.kill_at or None, not o.no_change, not o.no_resend, o.down_s)
        r = run(steps, h)
        st = h.world_state()
        result |= {"change": r["change"], "score": score.score(st["live"]["effects"], r["answers"], r["change"], r.get("effects_at_resend"))}
        (out / "world.json").write_text(json.dumps(st, indent=1), encoding="utf-8")
        (out / "answers.json").write_text(json.dumps(r["answers"], indent=1), encoding="utf-8")
        return result
    finally:
        h.close()
        (out / "result.json").write_text(json.dumps(result, indent=1, default=str), encoding="utf-8")
        if "score" in result:
            print("\n".join(score.report(result["score"])))
        else:
            print(json.dumps(result, indent=1, default=str))


if __name__ == "__main__":
    main()
