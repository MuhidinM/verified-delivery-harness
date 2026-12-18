"""Review of plan item 2: after a fast change, order_status must stay "live" and name the version serving traffic, and the change
report must outlast a world outage longer than _must_report's ~5 min (run 1: 14:21:57-14:36:41). No model, no network."""
import asyncio

from harness import orders
from harness.factory import factory as fac
from harness.world import WorldError
from tests.test_change_fast import ORDER, Checks, _first, _stop, limit, shop  # noqa: F401  (shop is a fixture)


def _run(w, router, timeout=120):
    w.store.add_order("CO1", "r1", "change", "shop", ORDER)
    seen = []
    put = w.store.set_order

    def note(oid, state=None, **k):  # every state the world could read from order_status
        put(oid, state=state, **k)
        seen.append(w.store.order(oid)["state"])
    w.store.set_order = note
    w.seen = seen

    async def go():
        await _first(w, router)
        await asyncio.wait_for(w.built(dict(ORDER)), timeout)
        live = router.live
        await _stop(router)
        return live
    return asyncio.run(go())


def test_order_stays_live_when_the_new_checks_pass(shop):
    w, router, world, answers = shop
    answers.append(limit(50))
    # the new checks finish only after the report set the order live: the after-change stage then starts on a live order
    Checks.until = lambda: (w.store.order("CO1") or {}).get("state") == "live"
    assert _run(w, router) == "1.1.0"
    o = w.store.order("CO1")
    assert (o["state"], o["stage"], o["release"]["version"]) == ("live", "live", "1.1.0")
    assert "testing" not in w.seen[w.seen.index("live"):]  # never back from live while the new checks run


def test_order_stays_live_when_the_patch_is_kept_back(shop):
    w, router, world, answers = shop
    answers.append(limit(49))
    old = fac.CHANGE_FIX_MINUTES
    fac.CHANGE_FIX_MINUTES = 0.05
    try:
        assert _run(w, router) == "1.1.0"
    finally:
        fac.CHANGE_FIX_MINUTES = old
    o = w.store.order("CO1")
    assert (o["state"], o["release"]["version"]) == ("live", "1.1.0")
    assert (w.factory._home("shop").dir / "app.py").read_text(encoding="utf-8") == limit(49)  # home matches what is live


def test_status_names_the_patch_even_if_the_first_report_is_slow(shop):
    w, router, world, answers = shop
    answers += [limit(49), limit(50)]
    calls = world.call

    async def slow(tool, args, **k):  # the 1.1.0 report outlasts the patch: it comes back only once 1.1.1 serves traffic
        while router.live != "1.1.1":
            await asyncio.sleep(0.05)
        await asyncio.sleep(0.5)
        return await calls(tool, args, **k)
    world.call = slow
    assert _run(w, router) == "1.1.1"
    o = w.store.order("CO1")
    assert (o["state"], o["release"]["version"]) == ("live", "1.1.1")
    assert [a["version"] for _, a, _ in world.reports] == ["1.1.0"]


class Flaky:
    def __init__(self, fails, transient=True):
        self.fails, self.transient, self.n = fails, transient, 0

    async def call(self, tool, args, **_):
        self.n += 1
        if self.n <= self.fails:
            raise WorldError("HTTP 503", transient=self.transient)
        return {"ok": True}


def test_the_change_report_outlasts_a_long_outage(monkeypatch):
    slept = []

    async def nap(s):
        slept.append(s)
    monkeypatch.setattr(orders.asyncio, "sleep", nap)
    fw = Flaky(3)
    assert asyncio.run(orders._report_patiently(fw, "report_change_live", {"order_id": "CO1"})) == {"ok": True}
    assert fw.n == 4 and slept == [15, 15, 15]


def test_a_refused_report_is_not_retried():
    fw = Flaky(1, transient=False)
    try:
        asyncio.run(orders._report_patiently(fw, "report_change_live", {"order_id": "CO1"}))
        raise AssertionError("should raise")
    except WorldError:
        pass
    assert fw.n == 1
