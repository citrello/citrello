"""Claude and ChatGPT with no Citrello open anywhere: the bridge answers from the account's cloud copy (bridge/src/offline.js).

Needs the local bridge (see test_bridge_e2e.py), started with DOI_ORG_BASE=http://127.0.0.1:8797 (the pretend doi.org below).
"""
import contextlib
import gzip
import http.server
import json
import re
import threading
import time
import urllib.parse

import pytest

from test_bridge_e2e import call, rpc, pytestmark  # noqa: F401  (same skip rule)

import citeformat
import fulltext
import mcp_server

DOI_PORT = 8797
CSL = {"10.1016/j.renene.2017.01.001": {
    "type": "article-journal", "title": ["A pretend paper about wind"], "DOI": "10.1016/j.renene.2017.01.001",
    "author": [{"family": "Østergaard", "given": "Poul"}, {"family": "Lund", "given": "Henrik"}],
    "issued": {"date-parts": [[2017, 3]]}, "container-title": ["Renewable Energy"], "volume": 105, "reference-count": 40}}


class _DoiOrg(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self):
        doi = urllib.parse.unquote(self.path.lstrip("/")).lower()
        body = json.dumps(CSL[doi]).encode() if doi in CSL else b"not found"
        self.send_response(200 if doi in CSL else 404)
        self.send_header("Content-Type", "application/vnd.citationstyles.csl+json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *a):
        pass


@contextlib.contextmanager
def pretend_doi_org():
    """The pretend doi.org on DOI_PORT (the bridge's DOI_ORG_BASE), unless another test process already runs it."""
    try:
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", DOI_PORT), _DoiOrg)
    except OSError:  # already running
        yield
        return
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield
    finally:
        srv.shutdown()
        srv.server_close()


@pytest.fixture(scope="module", autouse=True)
def doi_org():
    with pretend_doi_org():
        yield


def _account(device_name="Chrome on Mac (web app)"):
    """A new account: a device token (as the web app gets) and a connector token (as Claude gets)."""
    email = f"offline{time.time_ns()}@example.com"
    code = json.loads(call("POST", "/api/auth/start", {"email": email})[2])["dev_code"]
    device = json.loads(call("POST", "/api/auth/verify", {"email": email, "code": code, "device_name": device_name,
                                                          "platform": "Web app"})[2])["token"]
    from test_bridge_e2e import oauth_sign_in
    import test_bridge_e2e as e2e
    old, e2e.EMAIL = e2e.EMAIL, email
    try:
        client, p, verifier = oauth_sign_in()
    finally:
        e2e.EMAIL = old
    _, _, html = call("POST", "/authorize", {**p, "step": "send", "email": email}, form=True)
    c = re.search(r"your code is (\d{6})", html).group(1)
    _, h, _ = e2e.allow(p, email, c)
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(h["Location"]).query))
    tok = json.loads(call("POST", "/token", {"grant_type": "authorization_code", "code": q["code"], "redirect_uri": p["redirect_uri"],
                                             "client_id": client["client_id"], "code_verifier": verifier}, form=True)[2])
    return email, device, tok["access_token"]


def _tool(token, name, args=None):
    st, _, raw = rpc(token, "tools/call", {"name": name, "arguments": args or {}})
    assert st == 200, raw
    res = json.loads(raw)["result"]
    text = res["content"][0]["text"]
    return res["isError"], (json.loads(text) if not res["isError"] else text)


def _put_cloud(device, bundle):
    import http.client
    import test_bridge_e2e as e2e
    c = http.client.HTTPConnection(e2e.U.hostname, e2e.U.port or 80, timeout=30)
    body = gzip.compress(json.dumps(bundle).encode())
    c.request("PUT", "/api/cloud", body, {"Authorization": "Bearer " + device, "Content-Type": "application/gzip",
                                          "X-Items": str(len(bundle["library"]["items"])), "X-Device": "d_test"})
    r = c.getresponse()
    r.read()
    assert r.status == 200


def _get_cloud(device):
    import http.client
    import test_bridge_e2e as e2e
    c = http.client.HTTPConnection(e2e.U.hostname, e2e.U.port or 80, timeout=30)
    c.request("GET", "/api/cloud/data", headers={"Authorization": "Bearer " + device})
    r = c.getresponse()
    return json.loads(gzip.decompress(r.read()))


PAPER = ("Abstract\n\nOffshore wind farms reach the end of their life after about 25 years.\n\n" +
         "Introduction text about many things. " * 40 + "\n\n" +
         "Decommissioning costs are often underestimated by developers, the study finds, because removal of the "
         "foundations takes longer than planned.\n\n" + "Other material. " * 60)


def test_new_user_with_nothing_open_gets_started_in_the_chat():
    """Someone who connected Claude but never opened Citrello: searching says how to start; adding by DOI works and
    is kept in the cloud copy (the web app brings it back when it opens); the rest asks for Citrello to be opened."""
    email, device, token = _account()
    err, out = _tool(token, "search_references", {"query": "wind"})
    assert not err and out["total_in_library"] == 0 and "citrello.app/app/?import" in out["next_step"]
    err, out = _tool(token, "add_reference", {"reference": "https://doi.org/10.1016/j.renene.2017.01.001", "project": "My thesis"})
    assert not err and out["status"] == "added" and out["key"] == "Ostergaard2017" and out["projects"] == ["My thesis"]
    assert "cloud library" in out["saved_to"]
    err, out = _tool(token, "add_reference", {"reference": "doi:10.1016/J.RENENE.2017.01.001"})
    assert not err and out["status"].startswith("already in the library")
    err, out = _tool(token, "add_reference", {"reference": "Smith J (2020) A paper without a DOI. Some Journal."})
    assert err and "DOI" in out
    err, out = _tool(token, "add_reference", {"reference": "10.1234/does-not-exist"})
    assert err and "doesn't exist" in out
    err, out = _tool(token, "search_references", {"query": "wind 2017"})
    assert not err and out["matches"] == 1 and out["references"][0]["citation_marker"] == "[@Ostergaard2017]"
    assert out["references"][0]["reference"] == "Østergaard & Lund (2017) A pretend paper about wind"
    err, out = _tool(token, "get_reference", {"key": "@Ostergaard2017", "style": "apa"})
    assert not err and out["details"]["volume"] == "105" and "reference-count" not in out["details"]
    assert out["formatted_citation"] == "(Østergaard & Lund, 2017)" and "Renewable Energy, 105" in out["formatted_reference"]
    err, out = _tool(token, "format_references", {"keys": ["Ostergaard2017"]})
    assert not err and out["bibliography"][0].startswith("Østergaard, P., & Lund, H. (2017). A pretend paper about wind.")
    err, out = _tool(token, "verify_references", {"keys": ["Ostergaard2017"]})
    assert err and "needs Citrello open" in out and "Open https://citrello.app/app in a new browser tab" in out and email in out
    # a Word document (what a new ChatGPT user asked for first): says why, and what to tell the user
    err, out = _tool(token, "create_word_document", {"text": "Wind [@Ostergaard2017]."})
    assert err and "Word document needs Citrello open" in out and "keep that tab open, then ask me again" in out
    # the web app restores this cloud copy: same shape as webapp.cloud_bundle()
    bundle = _get_cloud(device)
    assert bundle["citrello_cloud"] == 1 and bundle["library"]["projects"] == ["My thesis"]
    it = bundle["library"]["items"][0]
    assert {"id", "key", "csl", "projects", "tags", "added", "source"} <= set(it) and it["csl"]["title"] == "A pretend paper about wind"
    st, _, raw = call("GET", "/api/cloud", headers={"Authorization": "Bearer " + device})
    info = json.loads(raw)
    assert info["items"] == 1 and info["device"] == "connector"  # another "browser" saved it: the web app takes it


def test_library_answers_from_the_cloud_copy():
    """A web-app user's saved library: search, details, projects and the papers' text, as the open app answers."""
    email, device, token = _account()
    items = [{"id": "11111111-aaaa", "key": "Topham2017", "projects": ["Wind review"], "tags": [], "added": "2025-01-02T00:00:00+00:00",
              "csl": {"type": "article-journal", "title": "Sustainable decommissioning of an offshore wind farm",
                      "author": [{"family": "Topham"}, {"family": "McMillan"}, {"family": "Bradley"}],
                      "issued": {"date-parts": [[2017]]}, "container-title": "Renewable Energy", "DOI": "10.1016/j.renene.2016.11.047"},
              "fulltext": {"source": "pdf", "words": 300}, "reliability": "verified"},
             {"id": "22222222-bbbb", "key": "Burton2011", "projects": [], "tags": [], "added": "2025-01-01T00:00:00+00:00",
              "csl": {"type": "book", "title": "Wind energy handbook", "author": [{"family": "Burton"}], "issued": {"date-parts": [[2011]]}}}]
    _put_cloud(device, {"citrello_cloud": 1, "library": {"items": items, "projects": ["Wind review"]},
                        "fulltext": {"11111111-aaaa.txt": PAPER}})
    err, out = _tool(token, "search_references", {"query": "wind"})
    assert not err and [r["key"] for r in out["references"]] == ["Topham2017", "Burton2011"]  # newest first
    assert out["references"][0]["reference"] == "Topham et al. (2017) Sustainable decommissioning of an offshore wind farm"
    assert out["references"][0]["full_text"] is True and out["references"][0]["reliability"] == "verified"
    assert "cloud copy" in out["answered_from"] and "next_step" not in out
    err, out = _tool(token, "list_projects")
    assert out["projects"] == [{"name": "Wind review", "references": 1}] and out["references_without_project"] == 1
    # read_paper: the same passages as the desktop app's Python finds
    q = "decommissioning costs underestimated"
    err, out = _tool(token, "read_paper", {"key": "Topham2017", "query": q})
    assert not err and out["passages"] == fulltext.passages(PAPER, q, n=5)
    assert "underestimated" in out["passages"][0]["text"]
    err, out = _tool(token, "read_paper", {"key": "Topham2017", "max_chars": 2500})
    assert out["text"] == PAPER[:2500] and out["truncated"] is True
    err, out = _tool(token, "read_paper", {"key": "Burton2011"})
    assert out["full_text"] is False and "citrello.app/extension" in out["message"]
    err, out = _tool(token, "find_in_papers", {"query": "foundations removal takes longer"})
    assert out["searched"] == 1 and out["without_full_text"] == 1 and out["results"][0]["key"] == "Topham2017"
    err, out = _tool(token, "add_to_project", {"keys": ["Burton2011"], "project": "Wind review"})
    assert not err and out["added"] == ["Burton2011"]
    bundle = _get_cloud(device)
    assert bundle["fulltext"]["11111111-aaaa.txt"] == PAPER  # the papers' text is kept when the copy is changed
    assert bundle["library"]["items"][1]["projects"] == ["Wind review"]


def test_desktop_users_without_a_cloud_copy_still_need_the_app():
    """The desktop app keeps the library on the computer: with it closed, there's nothing to answer from."""
    email, device, token = _account(device_name="Armins-Laptop")
    err, out = _tool(token, "search_references", {"query": "wind"})
    assert err and "isn't open" in out
    s = json.loads(call("GET", "/admin/stats", headers={"Authorization": "Bearer testadmin"})[2])
    assert any(r["outcome"] == "closed_desktop" and r["tool"] == "search_references" for r in s["tools_30d"])  # told apart


def test_correcting_and_deleting_from_the_cloud_copy():
    """Claude fixes a reference and deletes another while no Citrello is open: saved in the cloud copy, in the same
    shape as library.edit_item, for the web app to bring in (webapp.cloud_merge)."""
    email, device, token = _account()
    items = [{"id": "33333333-cccc", "key": "Ndao2017", "projects": [], "tags": [], "added": "2025-01-02T00:00:00+00:00",
              "csl": {"type": "article-journal", "title": "Broadband achromatic metalens", "DOI": "10.1364/oe.25.000001",
                      "author": [{"family": "Ndao", "given": "Abdoulaye"}, {"family": "Hsu", "given": "Liyi"}],
                      "issued": {"date-parts": [[2017]]}, "container-title": "Optics Express"},
              "reliability": "check", "checks": [{"level": "check", "text": "Authors differ"}]},
             {"id": "44444444-dddd", "key": "Old2010", "projects": [], "tags": [], "added": "2025-01-01T00:00:00+00:00",
              "csl": {"type": "book", "title": "An old book", "issued": {"date-parts": [[2010]]}}}]
    _put_cloud(device, {"citrello_cloud": 1, "library": {"items": items, "projects": []},
                        "fulltext": {"44444444-dddd.txt": "text"}})
    err, out = _tool(token, "update_reference", {"key": "Ndao2017", "changes": {
        "authors": ["Hsu, Liyi", "Ndao, Abdoulaye", "{Lawrence Berkeley National Laboratory}"],
        "journal_short": "Opt. Express", "doi": "", "year": "2017-03"}})
    assert not err, out
    assert out["key"] == "Ndao2017" and out["changed"][0] == ("author: Ndao, Abdoulaye; Hsu, Liyi → Hsu, Liyi; "
                                                              "Ndao, Abdoulaye; Lawrence Berkeley National Laboratory")
    err, out = _tool(token, "update_reference", {"key": "Ndao2017", "changes": {"year": "soon"}})
    assert err and "YYYY" in out
    err, out = _tool(token, "delete_references", {"keys": ["Old2010"]})
    assert not err and out["deleted"][0]["key"] == "Old2010"
    bundle = _get_cloud(device)
    it = bundle["library"]["items"][0]
    assert len(bundle["library"]["items"]) == 1 and bundle["library"]["connector_deleted"] == ["44444444-dddd"]
    assert "44444444-dddd.txt" not in bundle["fulltext"]
    c = it["csl"]
    assert c["author"][0] == {"family": "Hsu", "given": "Liyi"} and "DOI" not in c
    assert c["issued"] == {"date-parts": [[2017, 3]]} and c["container-title-short"] == "Opt. Express"
    assert it["hand_fields"] == ["DOI", "author", "container-title-short", "issued"] and it["edited"]
    assert it["was"] == [{"title": "Broadband achromatic metalens", "DOI": "10.1364/oe.25.000001"}]
    assert it["reliability"] == "complete" and it["checks"] == []


FORMAT = {
    "Watson1953": {"type": "article-journal", "title": "Molecular structure of nucleic acids", "volume": "171", "issue": "4356",
                   "author": [{"family": "Watson", "given": "J. D."}, {"family": "Crick", "given": "F. H. C."}],
                   "issued": {"date-parts": [[1953, 4, 25]]}, "container-title": "Nature", "page": "737-738", "DOI": "10.1038/171737a0"},
    "Vetters2024": {"type": "article-journal", "title": "Wind & solar: <i>in situ</i> tests", "volume": "197", "page": "114486",
                    "author": [{"family": "Vetters", "given": "Jan"}, {"family": "Kim", "given": "Kyung-il"}, {"family": "Lund", "given": "Henrik"}],
                    "issued": {"date-parts": [[2024, 3]]}, "container-title": "Energy Reviews", "DOI": "10.1016/j.rser.2024.114486"},
    "Burton2011": {"type": "book", "title": "Wind energy handbook", "author": [{"family": "Burton", "given": "Tony"}, {"family": "van der Berg", "given": "Ann"}],
                   "issued": {"date-parts": [[2011]]}, "publisher": "Wiley", "edition": "2"},
    "Smith2020": {"type": "article-journal", "title": "First paper", "author": [{"family": "Smith", "given": "Jane"}],
                  "issued": {"date-parts": [[2020]]}, "container-title": "Examples", "volume": "1"},
    "Smith2020a": {"type": "article-journal", "title": "Second paper", "author": [{"family": "Smith", "given": "Jane"}],
                   "issued": {"date-parts": [[2020]]}, "container-title": "Examples", "volume": "2"},
    "Annual2020": {"type": "report", "title": "Annual report on energy", "issued": {"date-parts": [[2020]]}, "publisher": "IEA"},
}


def _format_account():
    email, device, token = _account()
    _put_cloud(device, {"citrello_cloud": 1, "library": {"projects": ["Paper"], "items": [
        {"id": f"id-{k}", "key": k, "csl": c, "projects": ["Paper"] if k != "Burton2011" else [], "tags": [], "added": "2025-01-01T00:00:00+00:00"}
        for k, c in FORMAT.items()]}, "fulltext": {}})
    return token


def _app_formats(style):
    """What the open app answers (mcp_server.t_format)."""
    r = citeformat.Renderer(style, FORMAT)
    cites = {k: r.add([{"key": k}]) for k in FORMAT}
    return {"style": r.info["title"], "in_text": {k: mcp_server._plain(r.render(i)) for k, i in cites.items()},
            "bibliography": [mcp_server._plain(e) for e in r.bibliography()]}


@pytest.mark.parametrize("style", ["apa", "american-chemical-society", "elsevier-harvard", "elsevier-with-titles", "ieee", "nature",
                                   "springer-basic-author-date", "vancouver", "harvard-cite-them-right", "chicago-author-date",
                                   "modern-language-association"])
def test_formatting_while_citrello_is_closed(style):
    err, out = _tool(_format_account(), "format_references", {"keys": list(FORMAT), "style": style})
    assert not err, out
    app = _app_formats(style)
    assert out["style"] == app["style"] and out["in_text"] == app["in_text"]
    assert len(out["bibliography"]) == len(FORMAT) and not any("<" in e or ". . " in e for e in out["bibliography"])
    if style in ("apa", "elsevier-with-titles", "nature", "springer-basic-author-date"):  # (in the others the two formatters
        assert out["bibliography"] == app["bibliography"]  # differ in details, e.g. the comma inside or outside the quotes)


def test_formatting_a_project_one_reference_and_mistakes():
    token = _format_account()
    err, out = _tool(token, "format_references", {"project": "Paper"})
    assert not err and "7th edition" in out["style"] and len(out["bibliography"]) == 5 and "Burton2011" not in out["in_text"]
    assert out["in_text"]["Smith2020"] == "(Smith, 2020a)"
    err, out = _tool(token, "get_reference", {"key": "Watson1953", "style": "ieee"})
    assert not err and out["formatted_citation"] == "[1]" and out["formatted_reference"].startswith("[1] J. D. Watson and F. H. C. Crick, ")
    err, out = _tool(token, "format_references", {"keys": ["Watson1953", "Nobody1999"]})
    assert err and "Nobody1999" in out
    err, out = _tool(token, "format_references", {"keys": ["Smith2020"] * 201})
    assert err and "200" in out
    err, out = _tool(token, "format_references", {})
    assert err and "keys or a project" in out
    err, out = _tool(token, "list_styles")
    assert not err and {"apa", "ieee", "vancouver"} <= {s["id"] for s in out["styles"]}
    err, out = _tool(token, "list_styles", {"query": "Journal of Cleaner Production"})  # the same list as the app finds
    app = [s for s in citeformat.search_styles("Journal of Cleaner Production", 25) if s["usable"]]
    assert not err and [(s["id"], s["title"], s["format"]) for s in out["styles"]] == [(s["id"], s["title"], s["format"]) for s in app]


def test_a_library_too_big_for_memory_is_still_read():
    """More than 25 MB of papers' texts: searching, reading and formatting work as it streams (bridge/src/bigcopy.js);
    changing it needs Citrello open, and the copy stays as it was."""
    import base64
    import os
    email, device, claude = _account()
    items = [{"id": f"i{i}", "key": f"Berg{i}", "added": "2026-01-01", "projects": ["Big"] if i < 3 else [],
              "csl": {"type": "article-journal", "title": f"Wind paper {i}", "author": [{"family": "Berg", "given": "Jan"}],
                      "issued": {"date-parts": [[2011]]}, "container-title": "Journal of Wind"}, "fulltext": {"words": 9}} for i in range(40)]
    texts = {f"i{i}.txt": base64.b64encode(os.urandom(700_000)).decode() for i in range(39)}  # doesn't compress much
    texts["i39.txt"] = PAPER
    bundle = {"citrello_cloud": 1, "library": {"items": items, "projects": ["Big"]}, "fulltext": texts}
    assert len(gzip.compress(json.dumps(bundle).encode(), 1)) > 26 * 1024 * 1024
    _put_cloud(device, bundle)

    wrong, r = _tool(claude, "search_references", {"query": "wind paper 39"})
    assert not wrong and [x["key"] for x in r["references"]] == ["Berg39"] and r["total_in_library"] == 40, r
    wrong, r = _tool(claude, "list_projects")
    assert not wrong and r["projects"] == [{"name": "Big", "references": 3}]
    wrong, r = _tool(claude, "format_references", {"keys": ["Berg39"], "style": "apa"})
    assert not wrong and "Wind paper 39" in json.dumps(r)
    wrong, r = _tool(claude, "read_paper", {"key": "Berg39", "query": "decommissioning costs underestimated"})
    assert not wrong and "Decommissioning costs are often underestimated" in json.dumps(r["passages"])
    wrong, r = _tool(claude, "find_in_papers", {"query": "decommissioning costs underestimated"})
    assert not wrong and r["results"][0]["key"] == "Berg39" and r["searched"] == 40, r
    wrong, r = _tool(claude, "delete_references", {"keys": ["Berg1"]})
    assert wrong and "too big to be changed" in r
    wrong, r = _tool(claude, "create_word_document", {"text": "x"})
    assert wrong and "Citrello itself writes the .docx" in r
    assert len(_get_cloud(device)["library"]["items"]) == 40
