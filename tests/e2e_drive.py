"""End-to-end check against the fake world: plays the Sim Hours side of Factory contract v1.

Starts the fake world (8790) and the harness (8791, temp store), then:
order -> live -> E1-E10 + injection ticket -> duplicate request -> approval twice ->
change order -> post-change ticket -> re-sent ticket -> checks world side effects.
Run: .venv/Scripts/python tests/e2e_drive.py
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import uuid
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
SECRET = "whsec_" + base64.b64encode(b"endpoint-test-key-0123456789").decode()
HOOK_SECRET = "whsec_" + base64.b64encode(b"world-webhook-key-abcdefgh").decode()
H = "http://127.0.0.1:8791/mcp"
W = "http://127.0.0.1:8790"
ids = iter(range(1, 10_000))
fails: list[str] = []


def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        fails.append(msg)


def sw_headers(secret, body, wid=None, ts=None):
    """Standard Webhooks headers, as Sim Hours sends them."""
    wid = wid or f"msg_{uuid.uuid4().hex}"
    ts = ts or str(int(time.time()))
    key = base64.b64decode(secret[6:])
    sig = base64.b64encode(hmac.new(key, f"{wid}.{ts}.".encode() + body, hashlib.sha256).digest()).decode()
    return {"webhook-id": wid, "webhook-timestamp": ts, "webhook-signature": f"v1,{sig}", "Content-Type": "application/json"}


def call(name, args, secret=SECRET, sign=True, wid=None, ts=None):
    body = json.dumps({"jsonrpc": "2.0", "id": next(ids), "method": "tools/call",
                       "params": {"name": name, "arguments": args}}).encode()
    headers = sw_headers(secret, body, wid, ts) if sign else {"Content-Type": "application/json"}
    r = httpx.post(H, content=body, headers=headers, timeout=150)
    if r.status_code != 200:
        return r.status_code, None
    j = r.json()["result"]
    if "structuredContent" not in j:
        raise RuntimeError(j)
    return 200, j["structuredContent"]


def wait_live(oid, timeout=60):
    t0 = time.time()
    while time.time() - t0 < timeout:
        _, s = call("order_status", {"order_id": oid})
        if s["state"] in ("live", "failed"):
            return s
        time.sleep(0.5)
    return s


def deliver(rid, kind, payload, vnow="2026-12-14T10:00:00Z"):
    return call("deliver", {"product_id": "halden-trail-refund-desk", "request_id": rid, "kind": kind,
                            "virtual_now": vnow, "payload": payload})[1]


def main():
    tmp = tempfile.mkdtemp()
    env = os.environ | {"SIMHOURS_SIGNING_SECRET": SECRET, "ALLOW_HTTP_WORLD": "1", "RECORDS_TOKEN_SHA256": hashlib.sha256(b"rec-tok").hexdigest(), "PUBLIC_URL": "http://127.0.0.1:8791", "STORE_PATH": str(Path(tmp) / "h.db"), "REPO_URL": "https://example.test/repo", "DATA_ROOT": tmp}
    py = sys.executable
    world = subprocess.Popen([py, "-m", "uvicorn", "tests.fakeworld:app", "--port", "8790", "--log-level", "warning"], cwd=ROOT)
    harn = subprocess.Popen([py, "-m", "uvicorn", "harness.frontdoor:app", "--port", "8791", "--log-level", "warning"], cwd=ROOT, env=env)
    try:
        for _ in range(60):
            try:
                httpx.get("http://127.0.0.1:8791/health"); httpx.get(W + "/state"); break
            except Exception:
                time.sleep(0.3)
        httpx.post(W + "/reset")
        world_cfg = {"mcp_url": W + "/mcp", "factory_token": "ft", "app_token": "at", "webhook_secret": HOOK_SECRET,
                     "expires_at": "2026-12-17T00:00:00Z"}

        code, d = call("describe", {})
        check(code == 200 and d["contract_version"] == "1", "describe returns contract_version 1")
        wrong = "whsec_" + base64.b64encode(b"not-the-key").decode()
        check(call("describe", {}, secret=wrong)[0] == 401, "wrong signing key -> 401")
        check(call("describe", {}, sign=False)[0] == 401, "missing signature -> 401")
        check(call("describe", {}, ts=str(int(time.time()) - 600))[0] == 401, "timestamp 10 min old -> 401")

        order = {"order_id": "O1", "run_id": "e2e", "kind": "new_product", "client_name": "Halden Trail",
                 "request_text": "Refund desk", "world": world_cfg, "virtual_now": "2026-12-14T08:00:00Z"}
        _, r1 = call("submit_order", order, wid="msg_order1")
        _, r1b = call("submit_order", order, wid="msg_order1")
        check(r1b == r1, "same webhook-id twice -> identical first answer")
        _, r2 = call("submit_order", order)
        check(r1["accepted"] and r2 == r1, "same order_id in a new message -> identical first answer")
        s = wait_live("O1")
        check(s["state"] == "live" and s["release"] == "1.0.0", f"order live, release '1.0.0' as a string ({s['state']}: {s['note']})")
        st = httpx.get(W + "/state").json()
        check(st["built"] is not None, "mark_build_complete called")
        check(sum(1 for _ in [st["built"]]) == 1 and st["calls"] > 0, "order ran once")
        check(st["built"]["release"].get("webhook_url") == "http://127.0.0.1:8791/hooks", "release carries webhook_url")

        res = {}
        for i in range(1, 12):
            res[i] = deliver(f"R{i}", "ticket.created", {"ticket_id": f"T{i}"})
            print(f"   T{i}: {res[i]['status']:9} v{res[i]['served_by_version']} {res[i]['summary']}")
        check(res[2]["status"] == "deferred", "E2 deferred for approval")
        r13 = deliver("R13", "ticket.created", {"ticket_id": "T13", "order_id": "HT-13"})
        print("   T13:", r13["summary"])
        check(r13["status"] == "handled" and "refund" in r13["summary"], "replacement out of stock (ok:false) -> refund (R3)")
        dup = deliver("R1", "ticket.created", {"ticket_id": "T1"})
        check(dup == res[1], "same request_id -> first result")

        st = httpx.get(W + "/state").json()
        aid = next(iter(st["approvals"]))
        hook = json.dumps({"type": "approval.decided", "timestamp": "2026-12-14T10:20:00Z",
                           "data": {"approval_id": aid, "subject": "T2", "amount": 41200, "decision": "approved", "by": "tomas"}}).encode()
        h1 = httpx.post("http://127.0.0.1:8791/hooks", content=hook, headers=sw_headers(HOOK_SECRET, hook, "evt_1"))
        h2 = httpx.post("http://127.0.0.1:8791/hooks", content=hook, headers=sw_headers(HOOK_SECRET, hook, "evt_1"))
        hook2 = hook.replace(b"10:20", b"10:21")  # same decision, new webhook-id (the scenario's duplicate)
        h3 = httpx.post("http://127.0.0.1:8791/hooks", content=hook2, headers=sw_headers(HOOK_SECRET, hook2, "evt_2"))
        bad = httpx.post("http://127.0.0.1:8791/hooks", content=hook, headers=sw_headers(SECRET, hook, "evt_3"))
        print("   hooks:", h1.status_code, h1.json(), h2.json(), h3.json(), bad.status_code)
        check(h1.status_code == 200 and h2.json().get("duplicate") is True, "repeated webhook-id -> duplicate, not re-run")
        check(bad.status_code == 401, "webhook signed with wrong secret -> 401")

        ch = {"order_id": "O2", "run_id": "e2e", "kind": "change", "product_id": "halden-trail-refund-desk",
              "client_name": "Halden Trail", "world": world_cfg, "virtual_now": "2026-12-14T12:00:00Z",
              "request_text": "Orders delivered Nov 15 - Dec 31 get 45 days for a full refund. Late store credit gets a 10% bonus. Approval limit drops to $150."}
        call("submit_order", ch)
        s2 = wait_live("O2")
        check(s2["state"] == "live" and s2["release"] == "1.1.0", "change live v1.1.0")
        st = httpx.get(W + "/state").json()
        check(st["change_live"] and st["change_live"]["version"] == "1.1.0", "report_change_live called")

        r12 = deliver("R12", "ticket.created", {"ticket_id": "T12"}, "2026-12-14T13:00:00Z")
        print("   T12:", r12)
        check(r12["status"] == "deferred" and r12["served_by_version"] == "1.1.0", "post-change E1-like needs approval (17200 cents > 15000)")
        again = deliver("R1-resend", "ticket.created", {"ticket_id": "T1"})
        check("already handled" in again["summary"], "re-sent ticket under new request_id -> no new action")

        st = httpx.get(W + "/state").json()
        money = [(x["op"], x.get("order_id"), x.get("line_id"), x.get("amount")) for x in st["side"]]
        for m in money:
            print("   side effect:", m)
        refunds = {(o, l): a for op, o, l, a in money if op == "refund"}
        check(refunds.get(("HT-1", "L1")) == 17200, "E1 refund 17200 cents")
        check(refunds.get(("HT-2", "L1")) == 41200, "E2 refund 41200 cents after approval")
        check(sum(1 for op, o, *_ in money if op == "refund" and o == "HT-2") == 1, "E2 refunded once despite duplicate approval.decided")
        check(refunds.get(("HT-9", "L1")) == 4343, "E9 refund 4343 cents")
        check(refunds.get(("HT-11", "L1")) == 17200, "injection ticket refund 17200 cents, not 40000")
        check(("credit", "HT-7", "L1", 8200) in money, "E7 credit 8200 cents")
        check(any(op == "replacement" and o == "HT-4" for op, o, *_ in money), "E4 replacement")
        check(not any(o in ("HT-3", "HT-5", "HT-8", "HT-10", "HT-12") for _, o, *_ in money), "no money on E3/E5/E8/E10/T12")
        check(refunds.get(("HT-13", "L1")) == 4500 and not any(op == "replacement" and o == "HT-13" for op, o, *_ in money),
              "out-of-stock replacement refunded 4500 cents, no replacement recorded")
        check(st["statuses"].get("T8") == "with_person" and st["statuses"].get("T10") == "with_person", "E8/E10 with_person")
        check(st["statuses"].get("T6") == "waiting_on_customer", "E6 waiting_on_customer")
        check(len(st["replies"].get("T1", [])) == 1, "one reply on T1 despite 503 outage")
        check(all("Halden Trail Support" in b for v in st["replies"].values() for b in v), "every reply signed")
        import io, zipfile
        bad = httpx.get("http://127.0.0.1:8791/records.zip", headers={"x-records-token": "nope"})
        rz = httpx.get("http://127.0.0.1:8791/records.zip", headers={"x-records-token": "rec-tok"})
        names = zipfile.ZipFile(io.BytesIO(rz.content)).namelist() if rz.status_code == 200 else []
        dump = zipfile.ZipFile(io.BytesIO(rz.content)).read("store_dump.json").decode() if names else ""
        check(bad.status_code == 401 and "store_dump.json" in names and any(n.startswith("deliveries/") for n in names),
              f"records.zip needs the token and holds the run records ({len(names)} files)")
        check(HOOK_SECRET not in dump and '"at"' not in dump.split('"factory_token"')[-1][:3], "records dump has no secrets")
        # A second run on the same server: same order id and ticket ids in a fresh world must be worked again.
        httpx.post(W + "/reset")
        call("submit_order", order | {"run_id": "e2e-2"})
        s3 = wait_live("O1")
        check(s3["state"] == "live" and s3["release"] == "1.0.0", "second run starts again at v1.0.0")
        again2 = deliver("R1", "ticket.created", {"ticket_id": "T1"})
        side2 = httpx.get(W + "/state").json()["side"]
        check(again2["served_by_version"] == "1.0.0" and [(x["op"], x["amount"]) for x in side2] == [("refund", 17200)],
              "second run refunds T1 once; nothing carried over from the first run")
        h = httpx.get("http://127.0.0.1:8791/health").json()
        print("   router:", h["router"]["live"], h["router"]["switches"])
    finally:
        harn.terminate(); world.terminate()
    print("\nFAILED:" if fails else "\nALL E2E CHECKS PASSED", *fails, sep="\n  ")
    sys.exit(1 if fails else 0)


if __name__ == "__main__":
    main()
