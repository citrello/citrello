"""Importing the open Zotero (read by the browser extension through Zotero 7's local API, the same format as
api.zotero.org): references, collections as projects, and the keys the PDFs' text goes to."""
import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


@pytest.fixture
def lib(monkeypatch):
    monkeypatch.setenv("CITRELLO_NO_USAGE", "1")
    import library
    saved = library.load()
    with library.editing() as data:
        data.update(items=[], projects=[])
    yield library
    with library.editing() as data:
        data.clear()
        data.update(saved)


def entry(key, title, doi="", collections=(), item_type="journalArticle"):
    csl = {"id": f"1/{key}", "type": "article-journal", "title": title, "author": [{"family": "Lens", "given": "Ana"}],
           "issued": {"date-parts": [[2021]]}}
    if doi:
        csl["DOI"] = doi
    return {"key": key, "data": {"key": key, "itemType": item_type, "collections": list(collections)}, "csljson": csl}


COLLECTIONS = [{"key": "C1", "data": {"key": "C1", "name": "Thesis", "parentCollection": False}},
               {"key": "C2", "data": {"key": "C2", "name": "Chapter 2", "parentCollection": "C1"}}]


def test_open_zotero_with_collections(lib):
    entries = [entry("AAA1", "Metalens concentrators", "10.1/a", ["C1"]),
               entry("BBB2", "Achromatic metalens arrays", "10.1/b", ["C2"]),
               entry("NOTE", "a note", item_type="note"), entry("PDF1", "paper.pdf", item_type="attachment")]
    r = lib.import_zotero_entries(entries, COLLECTIONS)
    assert (r["added"], r["skipped"], r["collections"]) == (2, 0, 2)
    items = {it["zotero_key"]: it for it in lib.load()["items"]}
    assert set(items) == {"AAA1", "BBB2"}
    assert items["AAA1"]["projects"] == ["Thesis"] and items["BBB2"]["projects"] == ["Thesis / Chapter 2"]
    assert r["keys"] == {"AAA1": items["AAA1"]["key"], "BBB2": items["BBB2"]["key"]}
    assert "Thesis / Chapter 2" in lib.load()["projects"]


def test_again_and_papers_already_there(lib):
    """Importing again adds nothing; a paper already in the library (same DOI) is found, so its PDF text can go to it."""
    with lib.editing() as data:
        lib.add_csl(data, {"type": "article-journal", "title": "Metalens concentrators", "DOI": "10.1/a"}, None, "test")
    r = lib.import_zotero_entries([entry("AAA1", "Metalens concentrators", "10.1/a")], [])
    assert (r["added"], r["skipped"]) == (0, 1)
    assert r["keys"]["AAA1"] == lib.load()["items"][0]["key"]
    again = lib.import_zotero_entries([entry("AAA1", "Metalens concentrators", "10.1/a")], [])
    assert again["added"] == 0 and len(lib.load()["items"]) == 1


def test_endpoint(lib, monkeypatch):
    import webapp
    body = json.dumps({"items": [entry("ZZZ9", "Solar tracking optics", "10.1/z", ["C1"])], "collections": COLLECTIONS[:1]})
    st, _, _, out = webapp.handle("POST", "/api/clip/import-zotero", {"Content-Type": "application/json"}, body.encode())
    res = json.loads(out)
    assert st == 200 and res["added"] == 1 and "ZZZ9" in res["keys"]
    st, _, _, out = webapp.handle("POST", "/api/clip/import-zotero", {"Content-Type": "application/json"}, b'{"items": 3}')
    assert st == 400


def test_the_pdf_text_zotero_extracted(lib):
    """Zotero's own text of a PDF (its local API: /items/<attachment>/fulltext) becomes the reference's full text."""
    import webapp
    r = lib.import_zotero_entries([entry("AAA1", "Metalens concentrators", "10.1/a")], [])
    key = r["keys"]["AAA1"]
    text = "\n".join(f"Section {i}. Metalens concentrators focus sunlight onto small high-efficiency cells." for i in range(60))
    st, _, _, out = webapp.handle("POST", "/api/clip/fulltext", {"Content-Type": "application/json", "X-Key": key},
                                  json.dumps({"text": text, "from": "zotero"}).encode())
    assert st == 200 and json.loads(out)["how"] == "pdf"
    it = lib.load()["items"][0]
    assert it["fulltext"]["source"] == "pdf" and it["fulltext"]["words"] > 500


def test_csljson_as_zotero_7_sends_it(lib):
    """The open Zotero's local API sends csljson as text (its export: a JSON list of one item), not an object."""
    e = entry("TXT1", "Planar optics for solar energy", "10.1/t")
    e["csljson"] = json.dumps([e["csljson"]])
    bad = entry("BAD1", "broken", "10.1/x")
    bad["csljson"] = "not json"
    r = lib.import_zotero_entries([e, bad], [])
    assert r["added"] == 1 and lib.load()["items"][0]["csl"]["title"] == "Planar optics for solar energy"
