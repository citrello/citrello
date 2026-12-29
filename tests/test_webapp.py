"""The web app's request handler (webapp.py), run here in ordinary Python instead of the browser.

In the browser the same code runs in Pyodide; tests/test_web_app.py drives that end to end in Chromium and WebKit.
"""
import json
import urllib.error
import urllib.parse
import os

import pytest

import library


@pytest.fixture
def web(monkeypatch, tmp_path):
    import app
    import webapp
    monkeypatch.setattr(app, "USER_CONFIG", str(tmp_path / "app.json"))
    monkeypatch.setattr(webapp, "BACKUP_FILE", str(tmp_path / "web.json"))
    saved = library.load()  # the tests share one throw-away library: empty for this test, put back afterwards
    with library.editing() as data:  # (which other tests ran before depends on how they're spread over processes)
        data.update(items=[], projects=[])
    yield webapp
    with library.editing() as data:
        data.clear()
        data.update(saved)


def call(webapp, method, path, body=None, headers=None):
    if isinstance(body, (dict, list)):
        body = json.dumps(body).encode()
    status, ctype, hdrs, out = webapp.handle(method, path, headers or {}, body)
    return status, (json.loads(out) if ctype == "application/json" and out else out), hdrs


BIB = b"""@article{Topham2017,
  author = {Topham, Eva and McMillan, David},
  title = {Sustainable decommissioning of an offshore wind farm},
  journal = {Renewable Energy}, year = {2017}, volume = {102}, pages = {470--480},
  doi = {10.1016/j.renene.2016.10.066}}
"""


def test_status_says_web_and_hides_desktop_parts(web):
    st, out, _ = call(web, "GET", "/api/status")
    assert st == 200 and out["web"] is True
    # the anonymous feature counts: on unless switched off (Settings → Account), as on the desktop
    assert out["usage_stats"] is True
    call(web, "POST", "/api/config", {"usage_stats": "off"})
    assert call(web, "GET", "/api/status")[1]["usage_stats"] is False
    call(web, "POST", "/api/config", {"usage_stats": "on"})
    assert call(web, "GET", "/api/update")[1]["available"] is False
    for path in ("/api/claude/connect", "/api/word/install", "/api/library/import-zotero-local", "/api/quit",
                 "/api/bibexports/add", "/api/update/install"):
        st, out, _ = call(web, "POST", path, {})
        assert st == 400 and "Citrello for desktop" in out["error"], path


def test_import_search_and_export_through_the_handler(web):
    with library.editing() as data:
        data.update(items=[], projects=[])
    st, out, _ = call(web, "POST", "/api/library/import", BIB, {"X-Filename": "refs.bib", "X-Project": "Thesis"})
    assert st == 200 and out["added"] == 1
    st, out, _ = call(web, "GET", "/api/library?q=decommissioning&project=Thesis")
    assert [it["key"] for it in out["items"]] == ["Topham2017"]
    st, out, hdrs = call(web, "GET", "/api/library/export?fmt=bib&project=Thesis")
    assert st == 200 and b"Topham2017" in out and "citrello_Thesis.bib" in hdrs["Content-Disposition"]
    st, out, _ = call(web, "GET", "/api/library/item?key=Topham2017")
    assert "Topham" in out["formatted"]["reference"]


def test_backup_and_restore(web):
    with library.editing() as data:
        data.update(items=[], projects=[])
    call(web, "POST", "/api/library/import", BIB, {"X-Filename": "refs.bib", "X-Project": "Thesis"})
    assert call(web, "GET", "/api/web/state")[1]["last_backup"] is None
    st, backup, hdrs = call(web, "GET", "/api/web/backup")
    assert st == 200 and hdrs["Content-Disposition"].startswith("attachment; filename=citrello-library-")
    assert call(web, "GET", "/api/web/state")[1]["backup_count"] == 1
    call(web, "POST", "/api/library/delete", {"keys": ["Topham2017"]})
    assert library.load()["items"] == []
    st, out, _ = call(web, "POST", "/api/web/restore", backup)
    assert st == 200 and out["items"] == 1
    data = library.load()
    assert data["items"][0]["key"] == "Topham2017" and data["items"][0]["projects"] == ["Thesis"]
    assert "Thesis" in data["projects"]


@pytest.mark.parametrize("bad", [b"not json", b"[]", b'{"items": [{"title": "x"}]}', BIB])
def test_restore_refuses_other_files(web, bad):
    before = library.load()
    st, out, _ = call(web, "POST", "/api/web/restore", bad)
    assert st == 400 and "isn't a Citrello backup" in out["error"]
    assert library.load() == before


def test_an_error_in_the_handler_becomes_an_answer(web, monkeypatch):
    import app
    monkeypatch.setattr(app.library, "search", lambda *a, **k: 1 / 0)
    st, out, _ = call(web, "GET", "/api/library")
    assert st == 500 and "division by zero" in out["error"]


def test_jobs_run_to_the_end_without_threads(web, monkeypatch):
    """In the browser, starting a job finishes it before the request returns (no threads in Pyodide)."""
    import threading
    monkeypatch.setattr(threading, "Thread", web._InlineThread)
    with library.editing() as data:
        data.update(items=[], projects=[])
    call(web, "POST", "/api/library/import", BIB, {"X-Filename": "refs.bib"})
    st, out, _ = call(web, "POST", "/api/library/verify", {"q": "", "project": "*"})
    assert st == 200
    st, state, _ = call(web, "GET", f"/api/verify/{out['id']}")
    assert state["done"] is True  # the lookup itself fails offline; what matters is that it already ran


def test_built_page_is_the_desktop_page_plus_web_js(tmp_path):
    """The build makes /app from ui.html without changing it, apart from loading web.js."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    ui = open(os.path.join(root, "ui.html"), encoding="utf-8").read()
    assert 'class="card desktop-only" id="latexCard"' in ui and 'id="webBackup"' in ui
    assert "html.web .desktop-only" in ui
    web_js = open(os.path.join(root, "site", "public", "app", "web.js"), encoding="utf-8").read()
    assert 'classList.add("web")' in web_js


def test_jobs_report_progress_while_they_run(web, monkeypatch, tmp_path):
    """In the browser a job runs after its request has been answered; meanwhile its progress goes to the page,
    which answers its own progress polls with it, until the job says it's finished ("")."""
    import sys
    import threading
    import doccheck
    sys.path.insert(0, os.path.dirname(__file__))
    import test_doccheck as T
    import docx
    monkeypatch.setattr(threading, "Thread", web._LaterThread)
    monkeypatch.setattr(doccheck, "check", web._with_progress(doccheck.check))
    sent = []
    monkeypatch.setattr(web, "PUBLISH", lambda path, body: sent.append((path, json.loads(body) if body else None)))
    monkeypatch.setattr(web, "_last_publish", 0.0)
    monkeypatch.setattr(web, "PROGRESS_EVERY", 0)
    d = docx.Document()
    T.add_field(d.add_paragraph("Costly "), T.csl_field([T.TOPHAM, T.VETTERS], zotero=True))
    path = tmp_path / "paper.docx"
    d.save(path)
    st, out, _ = call(web, "POST", "/api/doccheck", path.read_bytes(), {"X-Filename": "paper.docx"})
    assert st == 200 and web.has_pending()
    poll = "/api/doccheck/" + out["id"]
    assert sent and sent[0][0] == poll  # the first progress went out with the answer
    assert call(web, "GET", poll)[1]["state"] == "checking"  # not run yet: the answer went back first
    web.run_pending()
    assert not web.has_pending()
    steps = [body for p, body in sent if p == poll]
    assert steps[0]["state"] == "checking" and len(steps) >= 3  # the start, and steps while it ran
    assert steps[-1] is None  # finished: the page asks Python again
    final = call(web, "GET", poll)[1]
    assert final["state"] == "done" and final["report"]["references"] == 2


@pytest.fixture
def web_conn(web, monkeypatch, tmp_path):
    """The web app's stand-in for the desktop's bridge connection (the WebSocket itself is in worker.js)."""
    import bridge_client
    monkeypatch.setattr(bridge_client, "ACCOUNT_FILE", str(tmp_path / "account.json"))
    monkeypatch.setattr(bridge_client, "CONNECTION", bridge_client.CONNECTION)
    monkeypatch.setattr(bridge_client, "platform", bridge_client.platform)
    conn = web.WebConnection()
    monkeypatch.setattr(web, "CONNECTION", conn)
    web.use_web_connection("Safari on Mac (web app)")
    return conn


def test_signing_in_tells_the_worker_to_connect(web, web_conn, monkeypatch):
    import bridge_client
    sent = {}

    def fake_api(method, path, body=None, token=None, timeout=25):
        sent[path] = body
        if path == "/api/auth/verify":
            return {"token": "cdt_secret", "device_id": "d_1", "user": {"id": "u1", "email": "a@b.org", "newsletter": False}}
        if path == "/api/me":
            return {"user": {"email": "a@b.org", "newsletter": False}, "devices": [], "connector_url": "x/mcp"}
        return {"ok": True}
    monkeypatch.setattr(bridge_client, "api", fake_api)
    plan = json.loads(web_conn.plan())
    assert plan["token"] is None and plan["url"].endswith("/device/connect")
    st, out, _ = call(web, "POST", "/api/account/verify", {"email": "a@b.org", "code": "123456"})
    assert st == 200 and out["signed_in"] and out["web"]
    # the server is told this is a browser, not "emscripten"
    assert sent["/api/auth/verify"]["device_name"] == "Safari on Mac (web app)"
    assert sent["/api/auth/verify"]["platform"] == "Web app"
    new = json.loads(web_conn.plan())
    assert new["token"] == "cdt_secret" and new["generation"] > plan["generation"]
    web_conn.set_state("online")
    st, out, _ = call(web, "GET", "/api/account")
    assert out["state"] == "online" and out["email"] == "a@b.org"
    assert call(web, "GET", "/api/status")[1]["signed_in"] is True
    st, out, _ = call(web, "POST", "/api/account/signout", {})
    assert st == 200 and not out["signed_in"]
    assert json.loads(web_conn.plan())["token"] is None


def test_the_tab_answers_the_connector_like_the_desktop(web, web_conn):
    hello = json.loads(web.hello())
    assert hello["type"] == "hello" and any(t["name"] == "search_references" for t in hello["tools"])
    with library.editing() as data:
        data.update(items=[], projects=[])
    call(web, "POST", "/api/library/import", BIB, {"X-Filename": "refs.bib"})
    frame = {"type": "rpc", "id": "r1", "msg": {"jsonrpc": "2.0", "id": 7, "method": "tools/call",
                                                 "params": {"name": "search_references", "arguments": {"query": "offshore"}}}}
    reply = json.loads(web.answer_rpc(json.dumps(frame)))
    assert reply["type"] == "reply" and reply["id"] == "r1" and reply["msg"]["id"] == 7
    assert "Topham2017" in reply["msg"]["result"]["content"][0]["text"]
    # the same safeguard as on the desktop: a web request can't write outside Citrello's Documents folder
    frame["msg"]["params"] = {"name": "create_word_document", "arguments": {
        "text": "Costs [@Topham2017].", "output_path": "/tmp/elsewhere.docx"}}
    reply = json.loads(web.answer_rpc(json.dumps(frame)))
    saved = json.loads(reply["msg"]["result"]["content"][0]["text"])["saved_to"]
    assert os.path.dirname(os.path.realpath(saved)) == os.path.realpath(os.path.join(library.HOME, "Documents"))
    assert os.path.basename(saved).startswith("elsewhere") and not os.path.exists("/tmp/elsewhere.docx")
    frame["msg"]["params"] = {"name": "create_word_document", "arguments": {"text": "Costs [@Topham2017].", "title": "Draft"}}
    reply = json.loads(web.answer_rpc(json.dumps(frame)))
    assert not reply["msg"]["result"].get("isError"), reply
    docs = call(web, "GET", "/api/web/documents")[1]["documents"]
    assert docs[0]["name"] == "Draft.docx"  # newest first (other tests save files there too)
    st, data, hdrs = call(web, "GET", "/api/web/documents/Draft.docx")
    assert st == 200 and data[:2] == b"PK" and "Draft.docx" in hdrs["Content-Disposition"]
    assert call(web, "GET", "/api/web/documents/..%2Flibrary.json")[0] == 404
    assert web.answer_rpc("not json") == ""


def test_import_zotero_file_in_the_browser(web, tmp_path):
    """"From Zotero on this computer" in the web app: the person picks zotero.sqlite."""
    import sys
    sys.path.insert(0, os.path.dirname(__file__))
    import test_zotero_local as Z
    with library.editing() as data:
        data.update(items=[], projects=[])
    db = tmp_path / "zotero.sqlite"
    Z.make_db(str(db))
    st, out, _ = call(web, "POST", "/api/web/import-zotero-file", db.read_bytes(), {"X-Project": "Old%20Zotero"})
    assert st == 200 and out["added"] >= 1 and out["collections"] >= 1 and "database" not in out
    data = library.load()
    assert all("Old Zotero" in it["projects"] for it in data["items"])
    st, out, _ = call(web, "POST", "/api/web/import-zotero-file", b"PK\x03\x04 not sqlite", {})
    assert st == 400 and "zotero.sqlite" in out["error"]


def test_import_mendeley_with_a_token_from_the_browser(web, monkeypatch, tmp_path):
    """"Import my Mendeley library" in the web app: the page passes Mendeley's sign-in token; nothing is kept."""
    import sys
    import citrello_core as core
    sys.path.insert(0, os.path.dirname(__file__))
    import mendeley_mock
    base, srv = mendeley_mock.start()
    monkeypatch.setattr(core, "API", base)
    monkeypatch.setattr(core, "TOKEN_FILE", str(tmp_path / "mendeley.json"))  # never a real login file
    try:
        with library.editing() as data:
            data.update(items=[], projects=[])
        st, out, _ = call(web, "POST", "/api/web/import-mendeley", {"token": mendeley_mock.TOKEN, "project": "Mendeley"})
        assert st == 200 and out == {"added": 2, "skipped": 0}  # both pages
        assert all(it["projects"] == ["Mendeley"] for it in library.load()["items"])
        assert not os.path.exists(core.TOKEN_FILE)  # the token isn't kept
        st, out, _ = call(web, "POST", "/api/web/import-mendeley", {"token": "expired"})
        assert st == 400 and "expired" in out["error"] and not os.path.exists(core.TOKEN_FILE)
        assert call(web, "POST", "/api/web/import-mendeley", {})[0] == 400
    finally:
        srv.shutdown()


def test_cloud_copy_bundle_and_restore(web):
    """The cloud copy: the library and the papers' text in one gzip file; restoring it replaces both."""
    import fulltext
    import gzip
    with library.editing() as data:
        data.update(items=[], projects=[])
    call(web, "POST", "/api/library/import", BIB, {"X-Filename": "refs.bib", "X-Project": "Thesis"})
    fulltext.attach("Topham2017", "Cable removal was the largest cost. " * 100, "pdf")
    st1 = call(web, "GET", "/api/web/state")[1]
    assert st1["stamp"] and st1["cloud_device"].startswith("browser-")
    assert call(web, "GET", "/api/web/state")[1]["cloud_device"] == st1["cloud_device"]  # the same browser every time
    st, body, hdrs = call(web, "GET", "/api/web/cloud-bundle")
    assert st == 200 and body[:2] == b"\x1f\x8b" and hdrs["X-Items"] == "1" and int(hdrs["X-Texts"]) >= 1
    bundle = json.loads(gzip.decompress(body))
    assert bundle["library"]["items"][0]["key"] == "Topham2017"
    assert any("largest cost" in t for t in bundle["fulltext"].values())
    assert call(web, "POST", "/api/web/cloud-saved", {"stamp": hdrs["X-Stamp"]})[0] == 200
    assert call(web, "GET", "/api/web/state")[1]["cloud_stamp"] == st1["stamp"]  # nothing changed since
    # another browser: empty library, the cloud copy comes back with the paper's text
    call(web, "POST", "/api/library/delete", {"keys": ["Topham2017"]})
    assert library.load()["items"] == []
    st, out, _ = call(web, "POST", "/api/web/cloud-restore", body)
    assert st == 200 and out["items"] == 1
    it = library.get(library.load(), "Topham2017")
    assert it and "largest cost" in fulltext.read(it)
    assert call(web, "POST", "/api/web/cloud-restore", b"not gzip")[0] == 400



def test_deleting_every_reference_is_not_a_new_browser(web):
    """Deleting every reference in a browser that already saves a cloud copy is the person's choice: the page must
    save the empty library, not bring the cloud copy back (it used to, six seconds later). A browser that never
    saved one (a new or private window) still gets its library back."""
    import webapp
    with library.editing() as data:
        data.update(items=[], projects=[])
    webapp._save_web_state(cloud_at=None)
    assert call(web, "GET", "/api/web/state")[1]["emptied_here"] is False  # new browser: restore
    call(web, "POST", "/api/library/import", BIB, {"X-Filename": "refs.bib"})
    _, _, hdrs = call(web, "GET", "/api/web/cloud-bundle")
    call(web, "POST", "/api/web/cloud-saved", {"stamp": hdrs["X-Stamp"]})
    assert call(web, "GET", "/api/web/state")[1]["emptied_here"] is False  # it has references
    call(web, "POST", "/api/library/delete", {"keys": [it["key"] for it in library.load()["items"]]})
    st = call(web, "GET", "/api/web/state")[1]
    assert st["items"] == 0 and st["emptied_here"] is True and st["stamp"] != st["cloud_stamp"]  # save it


def test_cloud_copy_from_the_connector_is_merged(web):
    """Claude added references to the cloud copy while no tab was open (bridge/src/offline.js): this browser keeps its
    own changes and gains Claude's, and the projects Claude put them in; a reference it already has isn't doubled."""
    import gzip
    with library.editing() as data:
        data.update(items=[], projects=[])
    call(web, "POST", "/api/library/import", BIB, {"X-Filename": "refs.bib"})
    mine = library.get(library.load(), "Topham2017")
    theirs = {"citrello_cloud": 1, "fulltext": {}, "library": {"projects": ["Thesis"], "items": [
        dict(mine, projects=["Thesis"]),  # same reference, now in a project
        {"id": "c-1", "key": "Topham2017", "projects": ["Thesis"], "tags": [], "added": "2026-12-06T10:00:00+00:00",
         "source": "connector", "csl": {"type": "article-journal", "title": "Sustainable decommissioning of an offshore wind farm",
                                        "DOI": "10.1016/J.RENENE.2016.10.066", "author": [{"family": "Topham"}], "issued": {"date-parts": [[2017]]}}},
        {"id": "c-2", "key": "Ostergaard2017", "projects": ["Thesis"], "tags": [], "added": "2026-12-06T10:00:00+00:00",
         "source": "connector", "csl": {"type": "article-journal", "title": "A pretend paper about wind", "DOI": "10.1/x",
                                        "author": [{"family": "Østergaard"}], "issued": {"date-parts": [[2017]]}}}]}}
    call(web, "POST", "/api/library/import", WANG, {"X-Filename": "more.bib"})  # this browser's own unsaved work
    st, out, _ = call(web, "POST", "/api/web/cloud-merge", gzip.compress(json.dumps(theirs).encode()))
    assert st == 200 and out["added"] == 1
    data = library.load()
    keys = sorted(it["key"] for it in data["items"])
    assert keys == ["Li2019", "Ostergaard2017", "Topham2017", "Wang2018", "Wang2020"]
    assert library.get(data, "Topham2017")["projects"] == ["Thesis"] and "Thesis" in data["projects"]
    assert library.get(data, "Ostergaard2017")["source"] == "connector"
    assert call(web, "POST", "/api/web/cloud-merge", b"nope")[0] == 400


WANG = b"""@article{Wang2020,
  author = {Wang, Li and Chen, Hao and Zhou, Mei}, title = {Blade recycling at scale},
  journal = {Wind Energy}, year = {2020}}
@article{Wang2018,
  author = {Wang, Li and Li, Qiang}, title = {Composite waste from wind turbines},
  journal = {Waste Management}, year = {2018}}
@article{Li2019,
  author = {Li, Qiang and Wang, Li}, title = {Not by Wang first}, journal = {Energy}, year = {2019}}
"""


NAMES = """@article{b1, author = {van der Berg, Jan and Müller, Eva}, title = {Tidal sites}, journal = {Energy}, year = {2015}}
@article{o1, author = {Østergaard, Poul and Li, Qiang}, title = {Grid balance}, journal = {Energy}, year = {2016}}
@article{y1, author = {Yang, Bo}, title = {Short names}, journal = {Energy}, year = {2014}}
"""


def test_word_addin_suggests_close_names(web):
    """Names half typed, misspelt, with small words, and co-authors: offered under the exact ones, spelt right."""
    call(web, "POST", "/api/library/import", BIB + WANG + NAMES.encode(), {"X-Filename": "refs.bib"})

    def ask(**q):
        d = call(web, "GET", "/api/word-addin/suggest?" + urllib.parse.urlencode(q))[1]
        return [it["title"] for it in d["items"]], [(it["title"], it.get("correct", [""])[0] or ("coauthor" if it.get("coauthor") else "")) for it in d["close"]]

    top = lambda name: ask(first=name)[1]  # noqa: E731
    assert [c for _, c in top("Tophm")] == ["Topham"] and [c for _, c in top("Tohpam")] == ["Topham"]    # a slip
    assert ask(first="Toph", typing=1)[1][0][1] == "Topham"
    assert ask(first="Toph") == ([], [])                                                   # finished: not half a name
    assert ask(first="Tophm", guess=0) == ([], [])
    exact, close = ask(first="Wang")
    assert exact == ["Blade recycling at scale", "Composite waste from wind turbines"]     # as before, and first
    assert close == [("Not by Wang first", "coauthor")]                                    # not Yang
    assert ask(first="Wag") == ([], []) and ask(first="Yan", typing=1)[1] == [("Short names", "Yang")]
    for name in ("van der Berg", "Van der Berg", "Berg"):
        assert ask(first=name)[0] == ["Tidal sites"]
    assert ask(first="Muller")[1] == [("Tidal sites", "coauthor")]
    assert ask(first="Ostergaard")[0] == ask(first="Østergaard")[0] and "Grid balance" in ask(first="Ostergaard")[0]
    assert ask(first="Wang", second="Chn") == ([], []) and ask(first="Li", second="Wang")[0] == ["Not by Wang first"]


def test_word_addin_suggest_items_and_render(web):
    """The Word add-in: papers by the first author typed, a citation's stored details, formatted citations."""
    call(web, "POST", "/api/library/import", BIB + WANG, {"X-Filename": "refs.bib"})
    _, d, _ = call(web, "GET", "/api/word-addin/suggest?first=Wang")
    assert [it["title"] for it in d["items"]] == ["Blade recycling at scale", "Composite waste from wind turbines"]
    _, d, _ = call(web, "GET", "/api/word-addin/suggest?first=wang&second=Li")           # "Wang and Li"
    assert [it["year"] for it in d["items"]] == ["2018"]
    _, d, _ = call(web, "GET", "/api/word-addin/suggest?first=Wang&year=2018")          # the year typed comes first
    assert d["items"][0]["year"] == "2018"
    assert call(web, "GET", "/api/word-addin/suggest?first=Nobody")[1] == {"items": [], "close": []}

    keys = {it["title"][:5]: it["key"] for it in call(web, "GET", "/api/library?project=*")[1]["items"]}
    _, d, _ = call(web, "POST", "/api/word-addin/items", {"keys": [keys["Blade"], "missing"]})
    assert len(d["items"]) == 1 and d["items"][0]["csl"]["title"] == "Blade recycling at scale"
    csl = d["items"][0]["csl"]

    cits = [{"items": [{"key": keys["Susta"]}]},
            {"items": [{"key": keys["Susta"]}, {"key": keys["Blade"], "csl": csl}]},
            {"items": [{"key": keys["Blade"], "suppress": True}]},                   # "Wang et al. (2020)"
            {"items": [{"key": "gone-from-library", "csl": dict(csl, id="x", title="Kept in the document")}]}]
    _, d, _ = call(web, "POST", "/api/word-addin/render", {"style": "apa", "citations": cits})
    assert d["citations"][0] == "(Topham &amp; McMillan, 2017)"
    # two different Wang et al. 2020 papers (the 4th citation's is another work): newer citeproc-py adds a/b
    assert "Wang et al., 2020" in d["citations"][1] and d["citations"][2] in ("(2020)", "(2020a)")
    assert len(d["bibliography"]) == 3 and any("Kept in the document" in b for b in d["bibliography"])
    _, d, _ = call(web, "POST", "/api/word-addin/render", {"style": "ieee", "citations": cits})
    assert d["citations"][:2] == ["[1]", "[1], [2]"]


def test_extension_list_of_papers_without_text(web):
    """The extension notices a paper you open that's in the library without its text: Citrello gives it the list."""
    import fulltext
    text = "Sustainable decommissioning of an offshore wind farm. " + " ".join(f"Part {i}: removing the export cables costs {i} million." for i in range(60))
    call(web, "POST", "/api/library/import", BIB + WANG, {"X-Filename": "refs.bib"})
    keys = {it["title"][:5]: it["key"] for it in call(web, "GET", "/api/library?project=*")[1]["items"]}
    fulltext.attach(keys["Blade"], text, "pdf")
    _, d, _ = call(web, "POST", "/api/clip/missing", {})
    got = {m["key"]: m for m in d["missing"]}
    assert keys["Blade"] not in got and keys["Susta"] in got                     # the one with text isn't listed
    assert got[keys["Susta"]]["doi"] == "10.1016/j.renene.2016.10.066"
    assert got[keys["Susta"]]["title"] == "sustainable decommissioning of an offshore wind farm"


def test_online_requests_in_the_browser_keep_their_time_limit():
    """pyodide_http ignores urlopen's timeout: a server that never answers would freeze the web app."""
    import types
    import webapp
    seen = []

    class JsException(Exception):
        name = "TimeoutError"

    def send(request, stream=False):
        seen.append(request.timeout)
        if "slow" in request.url:
            raise JsException("the operation timed out")
        return "ok"
    part = types.SimpleNamespace(send=send)
    part.urlopen = lambda url, *a, **k: part.send(types.SimpleNamespace(url=url, body=None, timeout=0))
    req = types.SimpleNamespace(OpenerDirector=type("OpenerDirector", (), {}))
    webapp.use_time_limits(part, req)
    assert req.urlopen("https://x.org/a", timeout=8) == "ok" and seen[-1] == 8
    assert req.OpenerDirector().open("https://x.org/a", timeout=20) == "ok" and seen[-1] == 20
    req.urlopen("https://x.org/a")
    assert seen[-1] == 60                                     # never without a limit
    req.urlopen("https://mcp.citrello.app/api/cloud/data", timeout=25)
    assert seen[-1] == 115                                    # a whole library on a slow connection
    with pytest.raises(TimeoutError):
        req.urlopen("https://x.org/slow", timeout=8)

    # it also hands over a "404: Not Found" page as an ordinary answer: an error, as in Python
    part.send = lambda request, stream=False: types.SimpleNamespace(status=404, headers={}, read=lambda: b"404: Not Found", close=lambda: None)
    part.urlopen = lambda url, *a, **k: part.send(types.SimpleNamespace(url=url, body=None, timeout=0))
    webapp.use_time_limits(part, req)
    with pytest.raises(urllib.error.HTTPError) as e:
        req.urlopen("https://x.org/none.csl")
    assert e.value.code == 404


def test_a_journal_that_uses_another_ones_style(monkeypatch, tmp_path):
    """Most journals' styles are a line saying whose rules they follow, kept in a folder of their own: the first address
    says "404: Not Found". The browser version once kept that page as the style: such a file is fetched again."""
    import io
    import citeformat
    monkeypatch.setattr(library, "HOME", str(tmp_path))
    alias = (b'<?xml version="1.0"?><style xmlns="http://purl.org/net/xbiblio/csl"><info><title>Journal of Tests</title>'
             b'<link href="http://www.zotero.org/styles/ieee" rel="independent-parent"/></info></style>')
    asked = []

    def urlopen(req, timeout=None):
        asked.append(req.full_url)
        return io.BytesIO(alias if "/dependent/" in req.full_url else b"404: Not Found")
    monkeypatch.setattr(citeformat.urllib.request, "urlopen", urlopen)
    (tmp_path / "styles").mkdir()
    kept = tmp_path / "styles" / "journal-of-tests.csl"
    kept.write_bytes(b"404: Not Found")
    assert "journal-of-tests" not in [s["id"] for s in citeformat.list_styles()]
    info = citeformat.install_style("journal-of-tests")
    assert info["title"] == "Journal of Tests" and kept.read_bytes() == alias and len(asked) == 2
    assert citeformat.style_path("journal-of-tests").endswith("ieee.csl") and len(asked) == 2  # kept from now on


def test_one_key_for_two_papers_in_a_document():
    """A document's own papers can have the keys of other papers in this library: each citation keeps its paper."""
    import app as citrello
    csl = lambda t, doi, y=2020: {"type": "article-journal", "title": t, "DOI": doi, "author": [{"family": "Li", "given": "A"}],  # noqa: E731
                                  "issued": {"date-parts": [[y]]}}
    one = {"key": "Li2020", "csl": csl("Parks at night", "10.5555/a")}
    two = {"key": "Li2020", "csl": csl("Rivers by day", "10.5555/b")}
    r = citrello.word_render("ieee", [{"items": [one]}, {"items": [two]}, {"items": [one, two]}])
    assert r["citations"][:2] == ["[1]", "[2]"] and len(r["bibliography"]) == 2
    assert "Parks at night" in r["bibliography"][0] and "Rivers by day" in r["bibliography"][1]
    edited = {"key": "Li2020", "csl": csl("Parks at night, corrected", "10.5555/a")}  # the same paper, edited
    assert len(citrello.word_render("ieee", [{"items": [one]}, {"items": [edited]}])["bibliography"]) == 1
