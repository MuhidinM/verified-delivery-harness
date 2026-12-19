import pytest

from harness.factory import discovery


@pytest.fixture(autouse=True)
def _no_ask_pause(monkeypatch):
    """A failed ask waits ASK_PAUSE_S (20 s live) before its one retry: not in tests."""
    monkeypatch.setattr(discovery, "ASK_PAUSE_S", 0.0)
