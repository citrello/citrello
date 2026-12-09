"""Anonymous feature counts (usage.py, bridge/src/features.js): only feature names and totals, never who."""
import http.server
import json
import os
import re
import threading

import pytest

import usage

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture
def server(tmp_path, monkeypatch):
    got = []

    class H(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            got.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"{}")

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setattr(usage, "INSTALL_FILE", str(tmp_path / "install.json"))
    monkeypatch.delenv("CITRELLO_NO_USAGE", raising=False)
    yield f"http://127.0.0.1:{srv.server_port}", got
    srv.shutdown()


def _yesterday(monkeypatch):
    d = usage._load()
    d["features"]["day"] = "2026-01-01"
    usage._save(d)


def test_counts_are_kept_here_and_sent_the_next_day_without_the_install_id(server, monkeypatch):
    url, got = server
    for name in ("doc_check", "doc_check", "app_open", "not_a_feature"):
        usage.note(name, url, "web")
    assert got == []  # today's counts stay on this computer
    assert usage._load()["features"]["n"] == {"doc_check": 2, "app_open": 1}
    _yesterday(monkeypatch)
    assert usage.flush(url, "web")
    path, body = got[0]
    assert path == "/api/usage/features"
    assert set(body) == {"where", "version", "features"} and "install_id" not in json.dumps(body)
    assert body["where"] == "web" and body["features"] == {"doc_check": 2, "app_open": 1}
    assert not usage.flush(url)  # nothing left to send
    # a note on a new day sends the earlier day's counts first
    usage.note("word_cite", url, "word")
    _yesterday(monkeypatch)
    usage.note("word_open", url, "word")
    assert got[-1][1]["features"] == {"word_cite": 1} and usage._load()["features"]["n"] == {"word_open": 1}


def test_switched_off_counts_nothing(server, monkeypatch):
    url, got = server
    monkeypatch.setenv("CITRELLO_NO_USAGE", "1")
    assert not usage.note("doc_check", url)
    assert "features" not in usage._load()


def test_requests_of_the_app_are_its_features():
    assert usage.feature_for("POST", "/api/doccheck") == "doc_check"
    assert usage.feature_for("POST", "/api/doccheck/ab12/fix") == "doc_fix"
    assert usage.feature_for("GET", "/api/doccheck/ab12/fixed.docx") == "doc_fixed_download"
    assert usage.feature_for("POST", "/api/web/import-zotero-file") == "import_zotero"
    assert usage.feature_for("GET", "/api/library") is None and usage.feature_for("POST", "/api/library/add2") is None
    assert all(name in usage.FEATURES for _, name in usage.REQUESTS)


def test_the_dashboard_knows_every_feature_the_app_counts():
    js = open(os.path.join(ROOT, "bridge", "src", "features.js"), encoding="utf-8").read()
    names = set(re.findall(r"\b([a-z_]+): \"", js))
    assert names == set(usage.FEATURES)


def test_page_counts_use_known_names():
    for f in ("ui.html", os.path.join("site", "public", "word", "taskpane.js")):
        text = open(os.path.join(ROOT, f), encoding="utf-8").read()
        used = set(re.findall(r"track\(\"([a-z_]+)\"\)", text))
        assert used and used <= set(usage.FEATURES), (f, used - set(usage.FEATURES))


def test_the_app_counts_a_page_feature(monkeypatch, tmp_path):
    import app
    monkeypatch.setattr(usage, "INSTALL_FILE", str(tmp_path / "install.json"))
    monkeypatch.delenv("CITRELLO_NO_USAGE", raising=False)
    monkeypatch.setattr(app, "usage_enabled", lambda: True)
    monkeypatch.setattr(app.sys, "platform", "emscripten")  # counts right away (no thread), as in the web app
    app.count_use("tour_start")
    app.count_use(usage.feature_for("POST", "/api/latex/check"))
    assert usage._load()["features"]["n"] == {"tour_start": 1, "latex_check": 1}
    monkeypatch.setattr(app, "usage_enabled", lambda: False)
    app.count_use("tour_start")
    assert usage._load()["features"]["n"]["tour_start"] == 1
