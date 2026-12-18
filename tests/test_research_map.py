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


def test_people_on_the_map(oa):
    """The globe and constellation's people: heat, stage, roles, and where they work now from their latest papers."""
    m = R.build(lib_data(), today=date(2026, 12, 18))
    by = {p["name"]: p for p in m["people"]}
    eve, fay, big, gus = by["Eve Close"], by["Fay Near"], by["Prof Big"], by["Gus Far"]
    # Eve's two latest papers are at Univ E2 (Zurich): she moved, and the map says so with the paper that shows it
    assert eve["institution"] == "Univ E2" and eve["city"] == "Zurich" and eve["moved"] and eve["place_from"] == "papers"
    assert (eve["lat"], eve["lon"]) == (47.37, 8.54) and eve["evidence"]["doi"] == "10.4/l1"
    assert eve["evidence"]["affiliation"] == "Department of Physics, Univ E2"
    # Fay's latest paper has no affiliation: the ones that do say Univ F
    assert fay["place_from"] == "papers" and fay["institution"] == "Univ F" and fay["city"] == "Paris" and not fay["moved"]
    assert big["institution"] == "Univ Big" and big["city"] == "Delft"
    # closeness: the people writing on the library's subject are hotter than the wireless-surfaces one
    assert eve["heat"] > gus["heat"] and 0 <= gus["heat"] <= 1
    assert big["stage"] == "leader" and "supervisor" in big["roles"] and "cited" in big["roles"]
    assert "collaborator" in eve["roles"] and eve["reasons"]["collaborator"]
    # co-authors: Prof Big wrote with Eve and with Gus
    pairs = {tuple(sorted((e["a"], e["b"]))): e["papers"] for e in m["edges"]}
    assert pairs[("A10", "A9")] >= 2 and ("A12", "A9") in pairs and ("A10", "A12") in pairs


def test_place_from_the_profile_when_papers_say_nothing(oa, monkeypatch):
    monkeypatch.setattr(R, "_works", lambda *a, **k: [])
    loc, _ = R._locate(["A11"], ["T1"], "2024-01-01", {"A11": OA.AUTHORS["A11"]})
    assert loc["A11"]["place_from"] == "profile" and loc["A11"]["institution"] == "Univ F" and loc["A11"]["city"] == "Paris"


def test_where_are_you(oa):
    hits = R.find_institutions("univ e")
    assert {h["name"] for h in hits} == {"Univ E", "Univ E2"} and all(h["lat"] is not None for h in hits)
    saved = library.load()
    try:
        assert R.set_me({"institution": "Univ E", "city": "Berlin", "country": "DE", "lat": 52.52, "lon": 13.4, "junk": 1}) == \
            {"institution": "Univ E", "city": "Berlin", "country": "DE", "lat": 52.52, "lon": 13.4}
        assert R.me()["city"] == "Berlin"
        assert R.set_me(None) is None and R.me() is None
    finally:
        with library.editing() as data:
            data.clear(); data.update(saved)


def test_the_quoted_affiliation_names_the_place():
    raws = ["School of Chemistry, Jishou University, China", "Joint Lab, Southwest University of Science and Technology, Mianyang"]
    assert R._matching(raws, "Southwest University of Science and Technology") == raws[1]
    assert R._matching(raws[:1], "Southwest University of Science and Technology") == ""  # never a line about another place
