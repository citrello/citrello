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


def test_an_empty_library_says_how_to_check_a_pasted_list(empty_library):
    out = mcp_server.t_verify()
    assert out["to_check"] == 0 and "`references`" in out["next_step"] and "library is empty" in out["next_step"]


def test_a_pasted_list_is_checked_without_the_library(empty_library, monkeypatch):
    asked = []

    def fake_verify(it, email=None):
        c = it["csl"]
        asked.append(c)
        if "Imaginary" in c["title"]:
            return c, [{"level": "problem", "text": "this reference may not exist"}], "problem", [], False
        return dict(c, volume="12"), [], "verified", ["volume: 11 → 12", "issue: none → 3", "authors: Page → Page, Moher"], True
    monkeypatch.setattr(library, "verify_item", fake_verify)
    out = mcp_server.t_verify(references=[
        {"title": "A real paper", "authors": ["Page MJ", "et al."], "year": 2021, "volume": "11", "doi": "https://doi.org/10.1136/bmj.n71"},
        {"title": "Imaginary results", "authors": ["Hartwell, T."], "year": "in press", "journal": ""},
        "Lee (2020) A typed reference", {"authors": ["Lee, B."]}])
    assert [r.get("verdict") for r in out["results"]] == ["verified", "problem", None, None] and out["checked"] == 2
    assert out["results"][0]["differences"] == ["volume: 11 → 12"]          # what the list leaves out isn't a mistake
    assert asked[0]["author"] == [{"family": "Page", "given": "MJ"}] and asked[0]["DOI"] == "10.1136/bmj.n71"
    assert "issued" not in asked[1] and "as fields" in out["results"][2]["error"] and "title or a DOI" in out["results"][3]["error"]
    assert "?import" in out["tell_user"] and library.load()["items"] == []    # nothing added

    def no_answer(it, email=None):
        raise ConnectionError("down")
    monkeypatch.setattr(library, "verify_item", no_answer)
    out = mcp_server.t_verify(references=[{"title": f"Paper {i}"} for i in range(5)])
    assert out["stopped"] and out["not_checked"] == [1, 2, 3, 4, 5] and out["results"] == []
    monkeypatch.setattr(library, "verify_item", fake_verify)
    out = library.verify_given([{"title": f"Paper {i}"} for i in range(4)], seconds=-1)
    assert out["remaining"] == [2, 3, 4]
