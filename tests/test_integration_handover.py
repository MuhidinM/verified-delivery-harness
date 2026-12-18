"""Seams between the four Larkspur fix groups: discovery's channel probe feeds give_up's hand-over (product._hand_over reads
"handover_channel" from the store), and a delivery taken with nothing live waits for a restored version. Offline: no model, no world."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from harness.factory.discovery import Discovery
from harness.factory.factory import Factory
from harness.factory.product import _post_tool
from harness.frontdoor import _down

TOOLS = json.loads((Path(__file__).resolve().parents[1] / "rehearsal" / "larkspur" / "run1.json").read_text(encoding="utf-8"))["tools"]


def _disc(worked, qa=()):
    d = Discovery(None, SimpleNamespace(tools=TOOLS), lambda r: None)
    d.channels = {"heard": ["accounts", "ops"], "tried": list(worked), "worked": list(worked), "refused": []}
    d.qa = list(qa)
    return d


def test_the_channel_practice_accepted_on_the_post_tool_is_the_handover_channel():
    # run 1: "#accounts" was refused 330 of 330 times; only a spelling that worked on practice may be used
    d = _disc(["teamchat_request_approval #accounts", "teamchat_post accounts"])
    assert d.handover_channel() == "accounts"
    assert _post_tool(TOOLS) == "teamchat_post"  # the tool product._hand_over posts with is the one the probe vouched for


def test_no_channel_worked_means_no_handover_channel():
    assert _disc(["teamchat_request_approval accounts"]).handover_channel() is None  # not the plain post tool
    assert _disc([]).handover_channel() is None


def test_a_channel_named_for_hand_overs_comes_first():
    qa = [{"person": "aoife", "question": "q", "answer": "Approvals go in #accounts."},
          {"person": "roisin", "question": "q", "answer": "Escalate anything odd to #ops."}]
    d = _disc(["teamchat_post accounts", "teamchat_post ops"], qa)
    assert d.handover_channel() == "ops"


class _Store:
    def __init__(self):
        self.kv = {}

    def put(self, k, v):
        self.kv[k] = v

    def get(self, k, default=None):
        return self.kv.get(k, default)


def test_the_factory_keeps_the_probed_channel_where_give_up_reads_it():
    f = Factory.__new__(Factory)
    f.store = _Store()
    f._keep_handover(_disc(["teamchat_post accounts"]))
    assert f.store.get("handover_channel") == "accounts"
    f2 = Factory.__new__(Factory)
    f2.store = _Store()
    f2._keep_handover(_disc([]))
    assert "handover_channel" not in f2.store.kv  # nothing guessed


def test_nothing_live_is_waited_out_like_an_outage():
    # frontdoor._no_live answers deferred and retries; router.acquire raises this until _restore_built brings a version back
    assert _down(RuntimeError("no live version"))
    assert not _down(RuntimeError("something else"))
