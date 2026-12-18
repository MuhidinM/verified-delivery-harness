"""Plan item 2: a change order goes live fast, even when the factory world does not answer (Larkspur run 1: the factory handshake failed
26 times from 14:21:57 to 14:36:41 and the change stayed "queued"). No model: the builder, the analyst and the examiner are stubbed."""
import asyncio
import json
import time

import pytest

from harness import orders
from harness.factory import builder
from harness.factory import factory as fac
from harness.factory.discovery import Discovery
from harness.factory.process import AppError
from harness.router import Router
from harness.store import Store
from tests.test_factory import CASES, GOOD, MOLD, TOOLS, case, refund

MOLD0 = {**MOLD, "rules": [r | {"default": False} for r in MOLD["rules"]], "product": "shop", "summary": "s"}
NEW_RULE = "Refund what was paid. Above 50 needs approval; exactly 50 does not."
AT_50 = case("C5", 50, [refund(50)])  # the new check, written after the release
ASK_ABOVE = [c for c in CASES if c["id"] != "C1"]  # the old checks on M1 still hold for 101 and 150


def limit(n):
    return GOOD.replace("LIMIT = 100", f"LIMIT = {n}")


class HangingWorld:
    """The factory world of run 1: the handshake never finishes. The report itself gets through (it waits the outage out anyway)."""

    def __init__(self, router):
        self.router, self.reports, self.tools = router, [], {}

    async def initialize(self, retries=7):
        await asyncio.sleep(3600)

    async def call(self, tool, args, **_):
        if tool == "brief":
            await asyncio.sleep(3600)
        self.reports.append((tool, args, self.router.live))
        return {"ok": True}


class Checks:
    """The examiner without a model: old checks come back at once, new ones after `slow` seconds."""
    fresh, slow, made, until = [AT_50], 0.0, [], None  # until(): the new checks wait for it too (up to 60 s)

    def __init__(self, llm, tools, samples, log, start=0):
        self.log, self.n, self.until, self.disputes, self.rejected = log, start, None, [], set()
        Checks.made.append(self)

    async def resettle(self, mold, cases):
        return [c for c in ASK_ABOVE if any(c["id"] == x["id"] for x in cases)]

    async def cases(self, mold, only=None):
        await asyncio.sleep(Checks.slow)
        t0 = time.time()
        while Checks.until and not Checks.until() and time.time() - t0 < 60:
            await asyncio.sleep(0.05)
        self.finished = time.time()
        return Checks.fresh

    async def correct(self, *a):
        return {}

    async def fill(self, *a):
        return False

    async def judge(self, *a):
        return {"right": "A", "why": "x"}

    async def mend(self, *a):
        return []


@pytest.fixture
def shop(tmp_path, monkeypatch):
    for v in ("SIMHOURS_GIT_REMOTE", "PRODUCT_GIT_REMOTE", "PRODUCT_REPO_URL"):
        monkeypatch.delenv(v, raising=False)
    monkeypatch.setattr(orders, "DATA", tmp_path)
    monkeypatch.setattr(orders, "CHANGE_WAIT_S", 2.0)  # 30 in a run: see test_the_wait_on_the_world_is_bounded
    monkeypatch.setattr(fac, "Examiner", Checks)
    Checks.fresh, Checks.slow, Checks.made, Checks.until = [AT_50], 0.0, [], None

    async def changed_mold(self, mold, request):
        return {**mold, "rules": [{**mold["rules"][0], "text": NEW_RULE}], "changed_rules": ["M1"]}
    monkeypatch.setattr(Discovery, "changed_mold", changed_mold)
    answers = []

    async def revise(llm, mold, tools, samples, code, why, think=False):
        return answers.pop(0) if len(answers) > 1 else answers[0]
    monkeypatch.setattr(builder, "revise", revise)

    st = Store(tmp_path / "s.db")
    router = Router(st)
    w = orders.OrderWorker(st, router, {"repo_url": "https://example.test/repo"})
    f = w.factory
    f._save("shop", {"version": "1.0.0", "mold": MOLD0, "tools": TOOLS, "samples": {}, "cases": CASES, "check_count": 4, "versions": ["1.0.0"]})
    d = f._deployed("shop", "1.0.0")
    d.mkdir(parents=True)
    (d / "app.py").write_text(GOOD, encoding="utf-8")
    world = HangingWorld(router)
    monkeypatch.setattr(orders.OrderWorker, "_factory", lambda self, order: world)
    return w, router, world, answers


ORDER = {"order_id": "CO1", "kind": "change", "product_id": "shop", "run_id": "r1", "request_text": "Approval now above $50, not $100.",
         "world": {"mcp_url": "https://world.test/mcp", "factory_token": "t"}}


async def _first(w, router):
    router.deploy(await w.factory._app("shop", "1.0.0").start())
    router.switch("1.0.0", "first release")


async def _stop(router):
    for app in list(router.apps.values()):
        await app.stop()


def test_a_change_goes_live_fast_while_the_world_hangs(shop):
    w, router, world, answers = shop
    answers.append(limit(50))
    # the new checks finish only once 1.1.0 is live: a release that waited for them would stall 60 s (timing-proof on a busy machine)
    Checks.until = lambda: router.live == "1.1.0"

    async def go():
        await _first(w, router)
        t0 = time.time()
        job = asyncio.create_task(w.built(dict(ORDER)))
        while router.live != "1.1.0" and time.time() - t0 < 60:
            await asyncio.sleep(0.05)
        live_after = time.time() - t0
        await asyncio.wait_for(job, 60)
        await _stop(router)
        return t0, live_after
    t0, live_after = asyncio.run(go())
    print(f"change live {live_after:.1f} s after the order, with the world's handshake hanging")
    assert router.live == "1.1.0" and live_after < 120
    assert Checks.made[0].finished - t0 > live_after  # live before the new checks were done
    assert [(t, a["version"], at) for t, a, at in world.reports] == [("report_change_live", "1.1.0", "1.1.0")]  # once, after the swap
    assert w.store.get("release:CO1")["release"]["version"] == "1.1.0"


def test_new_checks_that_fail_after_the_release_ship_a_patch_and_rollback_still_works(shop):
    w, router, world, answers = shop
    answers += [limit(49), limit(50)]  # 1.1.0 asks approval at exactly 50; the fix does not

    async def go():
        await _first(w, router)
        await asyncio.wait_for(w.built(dict(ORDER)), 90)
        live = router.live
        assert [h["to"] for h in router.history] == ["1.0.0", "1.1.0", "1.1.1"]
        # a patch that crashes on live traffic is pulled back to 1.1.0, not to 1.0.0
        for rid in ("r1", "r2", "r3"):
            w.factory.watch("1.1.1", rid, AppError("KeyError"))
        back = router.live
        await _stop(router)
        return live, back
    live, back = asyncio.run(go())
    assert live == "1.1.1" and back == "1.1.0"
    assert [a["version"] for _, a, _ in world.reports] == ["1.1.0"]  # the change is reported once; the patch is not a second change
    cases = json.loads((w.factory._checks_dir("shop") / "1.1.1.json").read_text(encoding="utf-8"))
    assert "C5" in {c["id"] for c in cases}


def test_a_patch_that_is_no_better_is_not_shipped(shop):
    w, router, world, answers = shop
    answers.append(limit(49))  # every fix attempt fails C5 the same way

    async def go():
        await _first(w, router)
        old = fac.CHANGE_FIX_MINUTES
        fac.CHANGE_FIX_MINUTES = 0.05
        try:
            await asyncio.wait_for(w.built(dict(ORDER)), 120)
        finally:
            fac.CHANGE_FIX_MINUTES = old
        live = router.live
        await _stop(router)
        return live
    assert asyncio.run(go()) == "1.1.0"
    assert [a["version"] for _, a, _ in world.reports] == ["1.1.0"]


def test_a_change_reuses_the_open_factory_world():
    ctx = {}
    w = orders.OrderWorker.__new__(orders.OrderWorker)
    w.ctx = ctx
    o = {"run_id": "r", "world": {"mcp_url": "https://world.test/mcp", "factory_token": "t"}}
    assert orders.OrderWorker._factory(w, o) is orders.OrderWorker._factory(w, dict(o))
    assert orders.OrderWorker._factory(w, o | {"world": {"mcp_url": "https://world.test/mcp", "factory_token": "u"}}) is not ctx["factory_worlds"][("https://world.test/mcp", "t")]


def test_the_wait_on_the_world_is_bounded():
    assert orders.CHANGE_WAIT_S <= 30 and fac.CHANGE_MINUTES <= 4 and not fac.CHANGE_ASK
