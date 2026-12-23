"""The "Add to Citrello" button when Crossref doesn't answer: the paper's page already gave its title and authors."""
import library
import urllib.error

META = {"citation_title": ["Sustainable decommissioning of an offshore wind farm"], "citation_author": ["Topham, Eva", "McMillan, David"],
        "citation_doi": ["10.1016/j.renene.2016.10.066"], "citation_journal_title": ["Renewable Energy"], "citation_publication_date": ["2017/03/01"]}
URL = "https://www.sciencedirect.com/science/article/pii/S0960148116309430"


def down(*a, **k):
    raise urllib.error.URLError("NetworkError")


def test_the_pages_own_details_are_used_when_the_lookup_fails(monkeypatch):
    monkeypatch.setattr(library.core, "http_json", down)
    monkeypatch.setattr(library.core.urllib.request, "urlopen", down)
    rec = library.resolve_clip(URL, "ScienceDirect", META)
    c = rec["csl"]
    assert c["title"].startswith("Sustainable decommissioning") and c["DOI"] == "10.1016/j.renene.2016.10.066"
    assert [a["family"] for a in c["author"]] == ["Topham", "McMillan"] and c["container-title"] == "Renewable Energy"
    assert rec["reliability"] != "verified"  # nobody confirmed it: never shown as checked
    print(rec["reliability"], rec["checks"])


def test_a_page_without_citation_details_gives_no_made_up_title(monkeypatch):
    monkeypatch.setattr(library.core, "http_json", down)
    monkeypatch.setattr(library.core.urllib.request, "urlopen", down)
    assert not library.resolve_clip("https://doi.org/10.1016/j.renene.2016.10.066", "Just a moment...", {})["csl"].get("title")
