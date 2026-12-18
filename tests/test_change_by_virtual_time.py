"""Which rules a ticket gets is decided by its own virtual time against the change order's, not by the version that took it.

Rehearsal reh-full-1 (larkspur-pantry): the change order came at virtual 13:00. LK-21 (opened 14:00, 37.50 missing) and LK-23 (16:00,
spoiled with a photo) came during the outage, before v1.1.0 was built. Both were retried on v1.0.0, a few seconds after v1.1.0 went live:
LK-21 was refunded without the approval the change asks for (unsafe), LK-23 got credit instead of a card refund.
"""
import asyncio

from tests.test_live_robust import FakeApp, count, door, go_live, no_waiting, settle  # noqa: F401 (fixtures)
from harness.factory.process import AppError

CHANGE_AT = "2026-03-10T13:00:00Z"


def change_ordered(fd, oid="larkspur-change-1", vnow=CHANGE_AT):
    fd.store.add_order(oid, "run", "change", "larkspur-pantry", {"order_id": oid, "kind": "change", "virtual_now": vnow})
    fd._note_change(oid, vnow)


def deliver(fd, rid, vnow, payload=None):
    return fd.t_deliver({"request_id": rid, "kind": "ticket.created", "virtual_now": vnow, "payload": payload or {"ticket_id": rid}})


def test_a_ticket_opened_after_the_change_never_runs_on_the_old_version(door):
    async def go():
        old, new = FakeApp(door, "1.0.0"), FakeApp(door, "1.1.0")
        go_live(door, old)
        change_ordered(door)
        r = await deliver(door, "LK-21", "2026-03-10T14:00:00Z")
        assert r["status"] == "deferred" and old.runs == []
        await settle(door, rounds=50)  # the build is still going: it waits, and nothing runs
        assert old.runs == [] and count(door, "delivery.gave_up") == 0
        go_live(door, new)
        await settle(door, rounds=2000)
        assert old.runs == [] and new.runs == ["LK-21"]
        assert door.store.get("retry:LK-21") is None
    asyncio.run(go())


def test_a_ticket_opened_after_the_change_goes_straight_to_the_new_version_once_live(door):
    async def go():
        old, new = FakeApp(door, "1.0.0"), FakeApp(door, "1.1.0")
        go_live(door, old)
        change_ordered(door)
        go_live(door, new)
        assert (await deliver(door, "LK-22", "2026-03-10T14:30:00Z"))["served_by_version"] == "1.1.0"
        assert new.runs == ["LK-22"] and old.runs == []
    asyncio.run(go())


def test_a_retry_saved_on_the_old_version_runs_on_the_new_one(door):
    """The exact reh-full-1 path: retry:LK-21 held version 1.0.0 across the restart; v1.1.0 is live when it runs again."""
    async def go():
        old, new = FakeApp(door, "1.0.0"), FakeApp(door, "1.1.0")
        go_live(door, old)
        change_ordered(door)
        go_live(door, new)
        await door._retry_later("LK-21", "ticket.created", {"ticket_id": "LK-21"}, "2026-03-10T14:00:00Z", "1.0.0",
                                AppError("breaker open", down=True))
        assert old.runs == [] and new.runs == ["LK-21"]
    asyncio.run(go())


def test_an_outage_retry_of_a_post_change_ticket_waits_for_the_new_version(door):
    """LK-23: first try failed on the outage while only v1.0.0 existed. Its retries must not fall back to v1.0.0."""
    async def go():
        old, new = FakeApp(door, "1.0.0"), FakeApp(door, "1.1.0")
        go_live(door, old)
        change_ordered(door)
        task = asyncio.ensure_future(door._retry_later("LK-23", "ticket.created", {"ticket_id": "LK-23"}, "2026-03-10T16:00:00Z", "1.0.0",
                                                       AppError("ReadTimeout('')", down=True)))
        for _ in range(50):
            await asyncio.sleep(0)
        assert old.runs == [] and not task.done()
        go_live(door, new)
        await asyncio.wait_for(task, 5)
        assert old.runs == [] and new.runs == ["LK-23"]
    asyncio.run(go())


def test_a_ticket_opened_before_the_change_keeps_the_old_version(door):
    async def go():
        old, new = FakeApp(door, "1.0.0", lambda n: AppError("ReadTimeout('')", down=True) if n == 1 else None), FakeApp(door, "1.1.0")
        go_live(door, old)
        assert (await deliver(door, "LK-9", "2026-03-10T11:00:00Z"))["status"] == "deferred"
        change_ordered(door)
        go_live(door, new)
        await settle(door, rounds=2000)
        assert old.runs == ["LK-9", "LK-9"] and new.runs == []
    asyncio.run(go())


def test_a_failed_change_hands_post_change_tickets_to_a_person_not_the_old_rules(door):
    async def go():
        old = FakeApp(door, "1.0.0")
        go_live(door, old)
        change_ordered(door)
        door.store.set_order("larkspur-change-1", state="failed", stage="error", note="x")
        r = await deliver(door, "LK-24", "2026-03-10T15:00:00Z")
        await settle(door)
        assert old.runs == [] and r["status"] == "deferred" and count(door, "delivery.needs_person", "LK-24") == 1
    asyncio.run(go())


def test_a_decision_still_goes_to_the_version_that_asked(door):
    """An approval asked by v1.0.0 for a pre-change ticket is decided on v1.0.0, even when the decision comes after the change."""
    async def go():
        old, new = FakeApp(door, "1.0.0"), FakeApp(door, "1.1.0")
        go_live(door, old)
        door.store.put("pin:AP-7", "1.0.0")
        change_ordered(door)
        go_live(door, new)
        await deliver(door, "hook-AP-7", "2026-03-10T15:00:00Z", {"approval_id": "AP-7", "decision": "approved"})
        assert old.runs == ["hook-AP-7"] and new.runs == []
    asyncio.run(go())


def test_waiting_for_the_change_costs_no_tries_on_the_hand_checked_desk(door):
    async def go():
        door.store.drop("factory_product")  # the desk counts tries for outages too
        old, new = FakeApp(door, "1.0.0"), FakeApp(door, "1.1.0")
        go_live(door, old)
        change_ordered(door)
        task = asyncio.ensure_future(door._retry_later("TK-1", "ticket.created", {"ticket_id": "TK-1"}, "2026-03-10T14:00:00Z", "1.0.0"))
        for _ in range(200):  # far more than 6 rounds of waiting
            await asyncio.sleep(0)
        assert not task.done() and count(door, "delivery.gave_up") == 0
        go_live(door, new)
        await asyncio.wait_for(task, 5)
        assert new.runs == ["TK-1"] and old.runs == []
    asyncio.run(go())


def test_a_patch_of_the_old_line_does_not_count_as_the_change(door):
    """A second change ordered while 1.1.1 (a patch of the first change) is still being built: 1.1.1 is not in 'before', but it does
    not carry the second change, so tickets opened after it wait for 1.2.0."""
    async def go():
        v10, v11 = FakeApp(door, "1.0.0"), FakeApp(door, "1.1.0")
        go_live(door, v10)
        go_live(door, v11)
        change_ordered(door, "change-2", "2026-03-11T09:00:00Z")
        p = FakeApp(door, "1.1.1")
        go_live(door, p)
        r = await deliver(door, "LK-40", "2026-03-11T10:00:00Z")
        assert r["status"] == "deferred" and p.runs == [] and v11.runs == []
        v12 = FakeApp(door, "1.2.0")
        go_live(door, v12)
        await settle(door, rounds=2000)
        assert v12.runs == ["LK-40"] and p.runs == []
    asyncio.run(go())


def test_times_without_a_zone_compare_with_zoned_ones(door):
    """A naive and an aware datetime raise TypeError when compared; that must not crash a delivery."""
    async def go():
        old, new = FakeApp(door, "1.0.0"), FakeApp(door, "1.1.0")
        go_live(door, old)
        change_ordered(door, vnow="2026-03-10T13:00:00")
        go_live(door, new)
        r = await deliver(door, "LK-41", "2026-03-10T14:00:00Z")
        assert r["served_by_version"] == "1.1.0" and new.runs == ["LK-41"] and old.runs == []
    asyncio.run(go())
