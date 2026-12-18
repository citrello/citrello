"""Cite in Overleaf (extension/overleaf.js): the Cite panel's requests to Citrello (/api/clip/search, cite-add, cited,
biblink) and the counts they add to. The panel itself is tested in a real browser in test_web_extension.py."""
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
        library.add_csl(data, {"type": "article-journal", "title": "Sustainable decommissioning of an offshore wind farm",
                               "author": [{"family": "Topham", "given": "Eva"}, {"family": "McMillan", "given": "David"}],
                               "container-title": "Renewable Energy", "issued": {"date-parts": [[2017]]}}, "Thesis", "test")
        library.add_csl(data, {"type": "article-journal", "title": "Deep learning",
                               "author": [{"family": "LeCun", "given": "Yann"}, {"family": "Bengio", "given": "Yoshua"},
                                          {"family": "Hinton", "given": "Geoffrey"}],
                               "container-title": "Nature", "issued": {"date-parts": [[2015]]}}, None, "test")
    yield library
    with library.editing() as data:
        data.clear()
        data.update(saved)


def post(path, body):
    import webapp
    st, _, _, out = webapp.handle("POST", path, {"Content-Type": "application/json"}, json.dumps(body).encode())
    return st, json.loads(out)


def test_search_gives_labels_and_keys(lib):
    st, d = post("/api/clip/search", {"q": "wind decommissioning"})
    assert st == 200 and d["total"] == 2
    assert [(i["label"], i["container"]) for i in d["items"]] == [("Topham & McMillan 2017", "Renewable Energy")]
    key = d["items"][0]["key"]
    assert lib.get(lib.load(), key)["csl"]["title"].startswith("Sustainable")
    st, d = post("/api/clip/search", {"q": ""})  # nothing typed: the latest ones
    assert sorted(i["label"] for i in d["items"]) == ["LeCun et al. 2015", "Topham & McMillan 2017"]
    st, d = post("/api/clip/search", {"q": "", "project": "Thesis"})  # one project
    assert [i["label"] for i in d["items"]] == ["Topham & McMillan 2017"]
    st, d = post("/api/clip/search", {"q": "", "project": "No such project"})  # an unknown one: everything
    assert len(d["items"]) == 2


def test_cite_add_needs_something_and_says_why_it_failed(lib, monkeypatch):
    st, d = post("/api/clip/cite-add", {"text": "  "})
    assert st == 400 and "Paste a DOI" in d["error"]

    def not_found(text, offline=False, email=None):
        return {"csl": {}, "checks": [], "reliability": "check", "source": "typed"}
    monkeypatch.setattr(lib, "resolve", not_found)
    st, d = post("/api/clip/cite-add", {"text": "10.1234/nothing.here"})
    assert st == 400 and "Could not find this reference" in d["error"]


def test_cite_add_adds_and_returns_the_key(lib, monkeypatch):
    def found(text, offline=False, email=None):
        return {"csl": {"type": "article-journal", "title": "Attention is all you need", "DOI": "10.5555/attention",
                        "author": [{"family": "Vaswani", "given": "Ashish"}], "issued": {"date-parts": [[2017]]}},
                "checks": [], "reliability": "verified", "source": "crossref-doi"}
    monkeypatch.setattr(lib, "resolve", found)
    st, d = post("/api/clip/cite-add", {"text": "https://doi.org/10.5555/attention"})
    assert st == 200 and d["created"] and d["label"] == "Vaswani 2017"
    assert lib.get(lib.load(), d["key"])["csl"]["DOI"] == "10.5555/attention"
    st, again = post("/api/clip/cite-add", {"text": "10.5555/attention"})  # a second time: the same reference
    assert st == 200 and not again["created"] and again["key"] == d["key"]


def test_biblink_and_cited(lib):
    import bridge_client
    if not bridge_client.load_account():  # not signed in: no link (signed in, see the desktop test below)
        assert post("/api/clip/biblink", {"make": True}) == (200, {"on": False, "signed_in": False})
    assert post("/api/clip/cited", {}) == (200, {"ok": True})


def test_counted_as_features():
    import usage
    names = {name for rx, name in usage.REQUESTS if rx.search("POST /api/clip/cited")}
    assert names == {"overleaf_cite"}
    assert {name for rx, name in usage.REQUESTS if rx.search("POST /api/clip/cite-add")} == {"overleaf_add"}
    assert not {name for rx, name in usage.REQUESTS if rx.search("POST /api/clip/search")}  # searching isn't counted
    js = open(os.path.join(ROOT, "bridge", "src", "features.js"), encoding="utf-8").read()
    assert "overleaf_cite:" in js and "overleaf_add:" in js


def test_overleaf_script_is_packaged_and_off_by_default():
    sys.path.insert(0, os.path.join(ROOT, "packaging"))
    import build_extension as B
    assert "overleaf.js" in B.FILES
    man = json.load(open(os.path.join(ROOT, "extension", "manifest.json"), encoding="utf-8"))
    # never at install: no Overleaf content script or host access in the manifest (registered when turned on)
    assert not any("overleaf" in m for cs in man["content_scripts"] for m in cs["matches"])
    assert not any("overleaf" in h for h in man["host_permissions"])
    bg = open(os.path.join(ROOT, "extension", "background.js"), encoding="utf-8").read()
    assert 'world: "MAIN"' in bg and "registerContentScripts" in bg


def test_titles_without_html(lib):
    """Crossref titles carry HTML (CsPbI<sub>3</sub>): the Cite panel shows plain text."""
    with lib.editing() as data:
        lib.add_csl(data, {"type": "article-journal", "title": "Sequential Ligand Exchange of All-Inorganic CsPbI<sub>3</sub> Perovskite Quantum Dots",
                           "author": [{"family": "Cheng", "given": "X"}], "issued": {"date-parts": [[2024]]}}, None, "test")
    st, d = post("/api/clip/search", {"q": "ligand exchange"})
    assert d["items"][0]["title"] == "Sequential Ligand Exchange of All-Inorganic CsPbI3 Perovskite Quantum Dots"


def test_desktop_app_keeps_the_bib_link_up_to_date(lib, monkeypatch):
    """Papers added in the desktop app reach Overleaf too: after a change, the app sends the .bib to the account's
    link when it's on (and never when it's off or nobody is signed in)."""
    import app
    import bridge_client
    calls = []
    state = {"on": True}

    def api(method, path, body=None, token=None, timeout=25):
        calls.append((method, path))
        if method == "POST":
            state["on"] = True
        return {"on": state["on"], "url": "https://mcp.citrello.app/bib/x.bib", "entries": 2}

    def put_text(path, text, token, timeout=60):
        calls.append(("PUT", path, text))
        return {"on": True, "url": "https://mcp.citrello.app/bib/x.bib", "entries": text.count("@article")}
    monkeypatch.setattr(bridge_client, "api", api)
    monkeypatch.setattr(bridge_client, "put_text", put_text)
    monkeypatch.setattr(bridge_client, "load_account", lambda: {"token": "cdt_test"})
    app.BIBLINK.update(on=None, checked=0)
    assert app.biblink_push()["entries"] == 2
    put = [c for c in calls if c[0] == "PUT"][-1]
    assert put[1] == "/api/biblink/bib" and "Topham" in put[2] and "LeCun" in put[2]
    # off: nothing sent
    calls.clear(); state["on"] = False; app.BIBLINK.update(on=None, checked=0)
    assert app.biblink_push() is None and not [c for c in calls if c[0] == "PUT"]
    # the Cite panel's "Get my .bib link" from the desktop app: switches it on and sends the .bib at once
    info = app.biblink_info(make=True)
    assert info["on"] and info["signed_in"] and info["url"].endswith(".bib") and [c for c in calls if c[0] == "PUT"]
    # nobody signed in
    monkeypatch.setattr(bridge_client, "load_account", lambda: None)
    assert app.biblink_push() is None and app.biblink_info() == {"on": False, "signed_in": False}


def test_library_saves_call_the_listeners(lib):
    seen = []
    lib.ON_SAVE.append(lambda data: seen.append(len(data["items"])))
    try:
        with lib.editing():
            pass
    finally:
        lib.ON_SAVE.pop()
    assert seen == [2]


def test_cite_entries_say_when_and_whether_they_have_text(lib):
    st, d = post("/api/clip/search", {"q": "deep"})
    it = d["items"][0]
    assert it["added"] and it["fulltext"] is False and it["type"] == "article-journal"
