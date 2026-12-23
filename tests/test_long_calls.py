"""Long jobs through a connector stop before the connector gives up, keep what's done and say how to go on."""
import pytest

import library
import mcp_server
from test_connector_tips import empty_library  # noqa: F401

TITLES = ["Offshore wind farms in winter", "Recycling of composite blades", "Deep learning for tides",
          "Seabed cables and their repair", "Harbour porpoises and noise"]


@pytest.fixture
def slow(monkeypatch):
    """Every look at the clock finds 30 more seconds gone."""
    now = [0.0]

    def clock():
        now[0] += 30
        return now[0]
    monkeypatch.setattr(library.time, "monotonic", clock)


def add_all():
    for t in TITLES:
        library.add_reference(t)
    return [it["key"] for it in library.load()["items"]]


def test_a_long_check_comes_in_parts(empty_library, slow, monkeypatch):
    keys, seen = add_all(), []

    def fake(it, email=None):
        seen.append(it["key"])
        return dict(it["csl"]), [], "check", [], True  # stays "check": without keys it would be checked again
    monkeypatch.setattr(library, "verify_item", fake)
    out = mcp_server.t_verify()
    assert 0 < out["checked"] < len(keys) and "remaining_keys" in out["next_step"]
    for _ in range(10):
        if not out.get("remaining_keys"):
            break
        out = mcp_server.t_verify(keys=out["remaining_keys"])
    assert seen == keys and "next_step" not in out  # each once, none left out


def test_the_apps_own_check_has_no_limit(empty_library, slow, monkeypatch):
    keys = add_all()
    monkeypatch.setattr(library, "verify_item", lambda it, email=None: (dict(it["csl"]), [], "verified", [], True))
    out = library.verify()
    assert out["checked"] == len(keys) and "remaining_keys" not in out


def test_adding_many_comes_in_parts(empty_library, slow):
    left, rounds = list(TITLES), 0
    while left:
        out = mcp_server.t_add_many(left)
        assert out["results"]
        n = out.get("not_added_yet", 0)
        assert bool(n) == ("next_step" in out)
        left, rounds = left[len(left) - n:] if n else [], rounds + 1
    assert rounds > 1
    assert [it["csl"]["title"] for it in library.load()["items"]] == TITLES
