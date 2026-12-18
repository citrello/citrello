"""Your research map (research_map.py): from the library's DOIs and OpenAlex (a pretend one: tests/openalex_mock.py)."""
import json
import os
import sys
from datetime import date

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.dirname(__file__))
import library  # noqa: E402
import openalex_mock as OA  # noqa: E402
import research_map as R  # noqa: E402


@pytest.fixture
def oa(monkeypatch):
    monkeypatch.setattr(R, "_get", lambda path, params: OA.answer(f"{R.API}/{path}?" + __import__("urllib.parse").parse.urlencode(params)))
    OA.SEEN.clear()
    return OA


def lib_data(n=6):
    return {"items": [{"csl": {"DOI": f"10.1/lib{i}"}} for i in range(1, n + 1)], "projects": []}


def test_the_map(oa):
    m = R.build(lib_data(), today=date(2026, 12, 18))
    assert m["papers_mapped"] == 6
    assert [t["name"] for t in m["topics"][:2]] == ["Metalenses", "Solar concentrators"]
    assert m["niche"] == {"topics": ["Metalenses", "Solar concentrators"], "papers": 3}
    assert {a["name"] for a in m["key_authors"]} >= {"Ana Lens", "Bo Sun", "Prof Big"}
    # collaborators: the people whose recent papers combine both topics and match the library's words come first
    names = [p["name"] for p in m["collaborators"]]
    assert names.index("Eve Close") < names.index("Gus Far") and "Prof Big" in names
    eve = next(p for p in m["collaborators"] if p["name"] == "Eve Close")
    assert eve["institution"] == "Univ E" and eve["h_index"] == 12 and "combining Metalenses and Solar concentrators" in eve["reason"]
    assert "not in your library yet" in eve["reason"]
    # supervisors: group leaders (last author) with a track record
    assert m["supervisors"][0]["name"] == "Prof Big" and "Leads a group" in m["supervisors"][0]["reason"]
    assert "you cite 2 of their papers" in m["supervisors"][0]["reason"]
    # reviewers: one per institution
    insts = [p["institution"] for p in m["reviewers"]]
    assert len(insts) == len(set(insts))
    # papers: missing ones aren't in the library, closest to the library's subject first
    assert m["missing"] and all(not p["doi"].startswith("10.1/") for p in m["missing"])
    assert "concentrat" in m["missing"][0]["title"].lower() or "metalens" in m["missing"][0]["title"].lower()
    assert [p["doi"] for p in m["new_papers"]] == ["10.3/new1"]  # a library paper among OpenAlex's new ones is left out
    assert [p["doi"] for p in m["retracted"]] == ["10.1/lib6"]
    assert m["venues"][0]["name"] == "Optics Express"
    # OpenAlex is asked politely (Citrello's address), with only DOIs and topic ids
    assert all(q.get("mailto", "hello@citrello.app") == "hello@citrello.app" for _, q in OA.SEEN)


def test_too_few_papers_and_offline(oa, monkeypatch):
    with pytest.raises(R.MapError, match="at least 5 papers"):
        R.build(lib_data(3))

    def down(path, params):
        raise R.MapError("OpenAlex (the open database of papers the map uses) couldn't be reached.")
    monkeypatch.setattr(R, "_get", down)
    with pytest.raises(R.MapError, match="couldn't be reached"):
        R.build(lib_data())


def test_saved_in_the_library_and_given_to_the_connector(oa, monkeypatch):
    import mcp_server
    import webapp
    saved = library.load()
    try:
        with library.editing() as data:
            data.update(items=[], projects=[])
            for i in range(1, 7):
                library.add_csl(data, {"type": "article-journal", "title": f"Paper {i}", "DOI": f"10.1/lib{i}",
                                       "author": [{"family": "Lens", "given": "Ana"}], "issued": {"date-parts": [[2020 + i]]}}, None, "test")
        assert mcp_server.t_research_map()["map"] is None
        st, _, _, out = webapp.handle("POST", "/api/research-map/build", {"Content-Type": "application/json"}, b"{}")
        assert st == 200 and json.loads(out)["map"]["niche"]["topics"] == ["Metalenses", "Solar concentrators"]
        st, _, _, out = webapp.handle("GET", "/api/research-map", {}, b"")
        assert json.loads(out)["map"]["papers_mapped"] == 6
        got = mcp_server.t_research_map()
        assert got["map"]["collaborators"] and "OpenAlex" in got["note"]
        # a second map: "new papers" start from the last one
        m = R.build(today=date(2026, 12, 30))
        assert m["news_since"] >= library.load()["research_map"]["made"][:10]
        monkeypatch.setattr(R, "_get", lambda *a: (_ for _ in ()).throw(R.MapError("OpenAlex couldn't be reached.")))
        st, _, _, out = webapp.handle("POST", "/api/research-map/build", {"Content-Type": "application/json"}, b"{}")
        assert st == 400 and "OpenAlex" in json.loads(out)["error"]
    finally:
        with library.editing() as data:
            data.clear()
            data.update(saved)
