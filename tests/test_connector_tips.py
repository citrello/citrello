"""What the connector tells ChatGPT and Claude to pass on: an empty library (with the Import link), the first
papers added (once), and a paper with no full text (the extension)."""
import pytest

import library
import mcp_server

TOPHAM = {"type": "article-journal", "title": "Sustainable decommissioning of an offshore wind farm",
          "author": [{"family": "Topham", "given": "Eva"}], "issued": {"date-parts": [[2017]]}}


@pytest.fixture
def empty_library(monkeypatch):
    saved = library.load()
    with library.editing() as data:
        data.update(items=[], projects=[])

    def fake_add(reference, project=None, email=None):  # no lookups online: the reference as given
        with library.editing() as data:
            it, created, how = library.add_csl(data, dict(TOPHAM, title=reference), source="test")
        return it, created, how
    monkeypatch.setattr(library, "add_reference", fake_add)
    yield
    with library.editing() as data:
        data.clear()
        data.update(saved)


def test_an_empty_library_points_to_import(empty_library):
    out = mcp_server.t_search("wind")
    assert out["total_in_library"] == 0
    assert "https://citrello.app/app/?import" in out["next_step"] and "Zotero" in out["next_step"]


def test_the_first_papers_added_say_where_to_see_them_once(empty_library):
    first = mcp_server.t_add("Sustainable decommissioning of an offshore wind farm")
    assert first["status"] == "added" and "https://citrello.app/app/?import" in first["tell_user"]
    second = mcp_server.t_add("Another paper on offshore wind")
    assert "tell_user" not in second  # only the first time
    assert "next_step" not in mcp_server.t_search("wind")  # not empty any more


def test_several_first_papers_at_once(empty_library):
    out = mcp_server.t_add_many(["Paper one about wind", "Paper two about wind"])
    assert "tell_user" in out and all("tell_user" not in r for r in out["results"])


def test_no_full_text_points_to_the_extension(empty_library):
    mcp_server.t_add("Sustainable decommissioning of an offshore wind farm")
    key = library.load()["items"][0]["key"]
    msg = mcp_server.t_read_paper(key, "cost of cables")["message"]
    assert "https://citrello.app/extension" in msg and "university access" in msg


def test_the_instructions_mention_checking_every_claim_once():
    text = mcp_server.INSTRUCTIONS
    assert "https://citrello.app/app/?paper" in text and "100 credits" in text
