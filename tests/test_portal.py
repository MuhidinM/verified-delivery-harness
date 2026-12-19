"""Larkspur Live (portal/): the demo seed, the env-gated release of a prebuilt change, the harness booting over the seed, and the
portal's API routes against a fake harness. Offline: no model, no network beyond 127.0.0.1."""
import asyncio
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx
import pytest

from harness import orders
from harness.router import Router
from harness.store import Store
from portal import seed
from rehearsal.larkspur import client as lclient
from rehearsal.larkspur import shift as lshift
from tests import e2e_drive

ROOT = Path(__file__).resolve().parents[1]


def _free_port():
    """A free port in 9150-9199 (the portal's own range; 7860 and 87xx-89xx belong to graded and rehearsal runs)."""
    for p in range(9150, 9200):
        s = socket.socket()
        try:
            s.bind(("127.0.0.1", p))
            return p
        except OSError:
            continue
        finally:
            s.close()
    raise RuntimeError("no free port in 9150-9199")


@pytest.fixture
def seeded(tmp_path):
    data = tmp_path / "data"
    cfg = seed.make(data, "run-test", "http://127.0.0.1:1/world/mcp")
    return data, cfg


def test_seed_is_the_state_a_release_leaves(seeded):
    data, cfg = seeded
    assert "webhook_secret" in cfg and cfg["app_token"] == "at"
    s = Store(data / "state" / "h.db")
    try:
        assert s.get("live_version") == "1.0.0" and s.get("factory_product") == "larkspur-pantry"
        assert s.get("webhook_secrets") == [e2e_drive.HOOK_SECRET]
        o = s.order("larkspur-order-1")
        assert o["state"] == "live" and o["release"]["version"] == "1.0.0"
    finally:
        s.db.close()
    st = json.loads((data / "state" / "larkspur-pantry.json").read_text(encoding="utf-8"))
    assert st["version"] == "1.0.0" and st["versions"] == ["1.0.0"] and st["cases"]
    assert (data / "state" / "deployed" / "larkspur-pantry" / "1.0.0" / "app.py").exists()
    pre = data / "prebuilt" / "1.1.0"
    assert all((pre / f).exists() for f in ("app.py", "mold.json", "cases.json", "waived.json", "gate.jsonl"))
    assert [w["check"] for w in json.loads((pre / "waived.json").read_text(encoding="utf-8"))] == ["C006"]
    # the product's repo stands at v1.0.0: the change makes its own 1.1.0 commit live
    tags = subprocess.run(["git", "tag"], cwd=data / "products" / "larkspur-pantry", capture_output=True, text=True).stdout.split()
    assert tags == ["v1.0.0"]


class ReportWorld:
    def __init__(self):
        self.reports = []

    async def initialize(self, retries=7):
        return None

    async def call(self, tool, args, **_):
        self.reports.append((tool, args))
        return {"ok": True}


def test_prebuilt_change_goes_out_through_the_real_release(seeded, monkeypatch):
    data, _ = seeded
    for v in ("SIMHOURS_GIT_REMOTE", "PRODUCT_GIT_REMOTE", "PRODUCT_REPO_URL"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setenv("PORTAL_PREBUILT_CHANGE", str(data / "prebuilt"))
    monkeypatch.setattr(orders, "DATA", data)
    st = Store(data / "state" / "h2.db")
    router = Router(st)
    w = orders.OrderWorker(st, router, {"repo_url": "https://example.test/repo", "app_world": None})
    world = ReportWorld()
    order = {"order_id": "larkspur-change-1", "kind": "change", "product_id": "larkspur-pantry", "run_id": "run-test",
             "request_text": lclient.CHANGE}
    st.add_order(order["order_id"], "run-test", "change", "larkspur-pantry", order)

    async def go():
        t0 = time.time()
        release, _old = await w.factory.change(order, world, [])
        took = time.time() - t0
        for app in list(router.apps.values()):
            await app.stop()
        return release, took
    release, took = asyncio.run(go())
    assert release["version"] == "1.1.0" and router.live == "1.1.0" and took < 60
    assert [t for t, _ in world.reports] == ["report_change_live"]
    assert st.order(order["order_id"])["state"] == "live"
    stages = [json.loads(x)["stage"] for x in (data / "ledger" / "larkspur-pantry.jsonl").read_text(encoding="utf-8").splitlines()]
    assert "replay-prebuilt" in stages and stages[-1] == "report_change_live"
    gate = [json.loads(x) for x in (data / "checks" / "larkspur-pantry" / "gate.jsonl").read_text(encoding="utf-8").splitlines()]
    assert any(r.get("replayed") and r["version"] == "1.1.0" for r in gate)
    tags = subprocess.run(["git", "tag"], cwd=data / "products" / "larkspur-pantry", capture_output=True, text=True).stdout.split()
    assert "v1.1.0" in tags


def test_without_the_switch_a_change_does_not_replay(monkeypatch, tmp_path):
    """Graded runs never set PORTAL_PREBUILT_CHANGE: the real change build runs (here it stops at once on a missing product state)."""
    monkeypatch.delenv("PORTAL_PREBUILT_CHANGE", raising=False)
    monkeypatch.setattr(orders, "DATA", tmp_path)
    st = Store(tmp_path / "s.db")
    w = orders.OrderWorker(st, Router(st), {"repo_url": "x", "app_world": None})
    with pytest.raises(KeyError):
        asyncio.run(w.factory._change({"order_id": "c", "product_id": "nothing"}, ReportWorld(), []))


def test_harness_boots_over_the_seed_with_1_0_0_live(seeded):
    data, _ = seeded
    port = _free_port()
    env = os.environ | {"SIMHOURS_SIGNING_SECRET": e2e_drive.SECRET, "ALLOW_HTTP_WORLD": "1", "DATA_ROOT": str(data),
                        "STORE_PATH": str(data / "state" / "h.db"), "PUBLIC_URL": f"http://127.0.0.1:{port}"}
    p = subprocess.Popen([sys.executable, "-m", "uvicorn", "harness.frontdoor:app", "--port", str(port), "--log-level", "warning"],
                         cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        h, t0 = None, time.time()
        while time.time() - t0 < 60:
            try:
                h = httpx.get(f"http://127.0.0.1:{port}/health", timeout=3).json()
                break
            except httpx.HTTPError:
                time.sleep(0.5)
        assert h and h["router"]["live"] == "1.0.0" and h["router"]["deployed"] == ["1.0.0"]
        body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "describe", "arguments": {}}}).encode()
        r = httpx.post(f"http://127.0.0.1:{port}/mcp", content=body, headers=e2e_drive.sw_headers(e2e_drive.SECRET, body), timeout=10)
        assert r.status_code == 200 and r.json()["result"]["structuredContent"]["contract_version"] == "1"
        unsigned = httpx.post(f"http://127.0.0.1:{port}/mcp", content=body, headers={"Content-Type": "application/json"}, timeout=10)
        assert unsigned.status_code == 401
    finally:
        p.kill()
        p.wait()


# ------------------------------------------------------------------ the portal's routes, with a fake harness
class FakeHarness:
    starts = 1

    def __init__(self):
        self.delivered, self.hooks, self.changes, self.killed = [], [], [], 0

    async def health(self):
        return {"router": {"live": "1.0.0", "deployed": ["1.0.0"], "inflight": {"1.0.0": 0}, "switches": []}, "model_key": True}

    async def deliver(self, rid, tid, oid, vnow):
        self.delivered.append((rid, tid, oid, vnow))
        return {"http": 200, "tries": 1, "seconds": 0.1, "request_id": rid, "status": "handled", "served_by_version": "1.0.0", "summary": "ok"}

    async def hook(self, data, wid):
        self.hooks.append((data, wid))
        return 200

    async def change(self, text, vnow):
        self.changes.append((text, vnow))
        return "larkspur-change-1", 200, {"accepted": True}

    def kill(self):
        self.killed += 1

    def start(self):
        self.starts += 1

    async def up(self, timeout=60):
        return True


@pytest.fixture
def portal(seeded, monkeypatch):
    from fastapi.testclient import TestClient

    import rehearsal.engine as eng
    from portal import server
    monkeypatch.setattr(eng, "CLIENT", lclient)  # another test may have imported the engine for another client
    monkeypatch.setattr(eng, "SHIFT", lshift)
    data, _ = seeded
    fake = FakeHarness()
    p = server.Portal()
    p.mode, p.data, p.harness = "demo", data, fake
    monkeypatch.setattr(server, "P", p)
    with TestClient(server.app) as c:
        yield c, fake, eng, p


def test_ticket_text_is_kept_verbatim_and_returned_as_json(portal):
    c, fake, eng, p = portal
    text = 'Tagine missing <script>alert("x")</script> & <!-- hi -->'
    r = c.post("/api/ticket", json={"order_id": "LKO-1", "text": text, "photo": True})
    assert r.status_code == 200 and r.json()["ticket_id"] == "LK-P1"
    assert eng.ST["live"]["tickets"]["LK-P1"]["_text"] == text + " Photo attached."
    assert eng.ST["live"]["tickets"]["LK-P1"]["customer"] == "cust-lko-1"
    for _ in range(50):
        if fake.delivered:
            break
        time.sleep(0.05)
    assert fake.delivered[0][:3] == ("portal-LK-P1", "LK-P1", "LKO-1")
    s = c.get("/api/state")
    assert s.headers["content-type"].startswith("application/json")
    t = s.json()["tickets"][0]
    assert t["text"] == text + " Photo attached." and t["answer"]["status"] == "handled"
    assert s.json()["clock"] == "2026-03-09T08:10:00Z"  # each ticket moves the virtual clock 10 minutes
    assert "webhook_secret" not in s.text and e2e_drive.SECRET not in s.text and e2e_drive.HOOK_SECRET not in s.text


def test_ticket_is_refused_for_an_unknown_order_or_empty_text(portal):
    c, *_ = portal
    assert c.post("/api/ticket", json={"order_id": "NOPE", "text": "x"}).status_code == 400
    assert c.post("/api/ticket", json={"order_id": "LKO-1", "text": "   "}).status_code == 400


def test_approval_goes_out_once_as_a_signed_hook(portal):
    c, fake, eng, _ = portal
    eng.ST["approvals"].append({"approval_id": "ap_9", "channel": "accounts", "amount": 3750, "subject": "LK-P1", "status": "pending"})
    r = c.post("/api/approve", json={"id": "ap_9", "decision": "approved"})
    assert r.status_code == 200 and r.json()["hook_http"] == 200
    assert fake.hooks == [({"approval_id": "ap_9", "decision": "approved", "by": "Aoife", "amount": 3750, "subject": "LK-P1"}, "evt_ap_9_1")]
    assert eng.ST["approvals"][-1]["status"] == "approved"
    assert c.post("/api/approve", json={"id": "ap_9", "decision": "approved"}).status_code == 409
    assert c.post("/api/approve", json={"id": "ap_9", "decision": "maybe"}).status_code == 400
    assert c.post("/api/approve", json={"id": "ap_x", "decision": "approved"}).status_code == 404


def test_change_order_and_chaos_routes(portal):
    c, fake, eng, p = portal
    r = c.post("/api/change", json={})
    assert r.status_code == 200 and fake.changes[0][0] == lclient.CHANGE
    assert c.get("/api/state").json()["changes"][0]["order_id"] == "larkspur-change-1"
    assert c.post("/api/order", json={}).status_code == 409  # demo: 1.0.0 is already built
    r = c.post("/api/chaos/outage", json={"s": 30})
    assert r.status_code == 200 and eng.ST["blackout_until"] > time.time() + 25 and eng.ST["hang_s"] == 5.0
    assert c.get("/api/state").json()["outage_until"] > 0
    r = c.post("/api/chaos/kill")
    assert r.status_code == 200 and fake.killed == 1
    assert c.post("/api/chaos/kill").status_code == 409  # one restart at a time
    k = c.get("/api/state").json()["harness"]["restarts"]
    assert len(k) == 1 and k[0]["killed_at"] > 0 and k[0]["back_at"] is None  # the Operator tab shows it as restarting


def test_state_shows_the_recorded_factory(portal):
    c, *_ = portal
    f = c.get("/api/state").json()["factory"]
    assert len(f["qa"]) == 57 and f["rules"] and f["releases"][0]["version"] == "1.0.0"
    assert f["releases"][0]["waived"] == ["C006"] and f["releases"][0]["checks"] == 4
    assert any(g["version"] == "1.0.0" for g in f["gates"])


def test_replay_mode_sends_nothing(monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from portal import server
    p = server.Portal()
    p.mode, p.replay_file = "replay", "rec.jsonl"
    p.replay = [{"t": 0, "state": {"mode": "demo", "tickets": [], "clock": "x"}}]
    monkeypatch.setattr(server, "P", p)
    with TestClient(server.app) as c:
        assert c.get("/api/state").json()["mode"] == "replay"
        assert c.post("/api/ticket", json={"order_id": "LKO-1", "text": "x"}).status_code == 409
        assert c.post("/api/change", json={}).status_code == 409
