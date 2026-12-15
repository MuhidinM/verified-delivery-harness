"""World tool names: `view` and `ask_person` win; older names are fallbacks; tools/list decides."""
from harness.world import World


def _world(names):
    w = World("http://unused", "t", log_path=None, label="test")
    w.tools = {n: {"name": n, "inputSchema": {"type": "object", "properties": {}}} for n in names}
    return w


def test_primary_names_preferred_when_both_present():
    w = _world(["world_brief", "world_ask", "world_clock", "view", "ask_person"])
    assert w.resolve("brief") == "view"
    assert w.resolve("clock") == "view"
    assert w.resolve("ask") == "ask_person"


def test_old_names_still_work_as_fallback():
    w = _world(["world_brief", "world_ask", "world_clock"])
    assert w.resolve("brief") == "world_brief"
    assert w.resolve("ask") == "world_ask"
    assert w.resolve("clock") == "world_clock"


def test_unknown_role_falls_back_to_suffix_match():
    w = _world(["halden_helpdesk_get_ticket"])
    assert w.resolve("helpdesk_get_ticket") == "halden_helpdesk_get_ticket"
