"""Where sign-ups come from (site/public/from.js, one word per sign-up): what each address or link is called, that the
page and the server know the same words, and (with a local bridge) that only a total is kept."""
import json
import os
import re
import shutil
import subprocess
import sys
import time

import pytest

ROOT = os.path.join(os.path.dirname(__file__), "..")
sys.path.insert(0, ROOT)
FROM_JS = os.path.join(ROOT, "site", "public", "from.js")


def places(visits):
    """What from.js answers for (referrer, query) visits, each in a new tab; a list of visits = one tab, page by page."""
    code = """
      const src = require("fs").readFileSync(process.argv[1], "utf8"), out = [];
      for (const tab of JSON.parse(process.argv[2])) {
        const kept = {}, sessionStorage = { getItem: (k) => kept[k] || null, setItem: (k, v) => { kept[k] = v; } };
        let w;
        for (const [ref, q] of tab) { w = {}; new Function("window", "document", "location", "sessionStorage", src)(w, { referrer: ref }, { search: q, hostname: "citrello.app" }, sessionStorage); }
        out.push(w.citrelloFrom());
      }
      console.log(JSON.stringify(out));"""
    return json.loads(subprocess.run(["node", "-e", code, FROM_JS, json.dumps(visits)], capture_output=True, text=True, check=True).stdout)


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_what_each_place_is_called():
    want = {
        ("", ""): "direct", ("https://www.google.co.uk/", ""): "google", ("https://scholar.google.com/x", ""): "google",
        ("https://www.linkedin.com/", ""): "linkedin", ("https://lnkd.in/abc", ""): "linkedin", ("android-app://com.linkedin.android/", ""): "linkedin",
        ("https://t.co/abc", ""): "x", ("https://netflix.com/", ""): "other_site", ("https://l.instagram.com/", ""): "instagram",
        ("https://chatgpt.com/", ""): "chatgpt", ("", "?utm_source=chatgpt.com"): "chatgpt", ("https://claude.ai/chat/1", "?import"): "claude",
        ("https://gemini.google.com/", ""): "other_ai", ("https://mail.google.com/", ""): "email", ("https://www.bing.com/", ""): "other_search",
        ("https://www.google.com/", "?ref=tiktok"): "tiktok", ("", "?ref=LinkedIn"): "linkedin", ("", "?ref=my-talk"): "other_link",
        ("", "?from=extension"): "extension", ("https://accounts.google.com/", ""): "direct", ("https://citrello.app/check", ""): "direct",
        ("https://blog.example.org/tools", ""): "other_site",
    }
    got = places([[list(v)] for v in want])
    assert dict(zip(want, got)) == want


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_the_first_place_is_kept_through_the_visit():
    assert places([[["https://www.linkedin.com/", ""], ["https://citrello.app/", ""], ["https://www.google.com/", ""]],
                   [["", ""], ["https://www.reddit.com/", ""]]]) == ["linkedin", "reddit"]


def test_the_page_and_the_server_know_the_same_words():
    page = open(FROM_JS, encoding="utf-8").read()
    words = set(re.findall(r'\["([a-z_]+)", /', page)) | {"direct", "other_link", "other_site"}
    server = re.search(r"SIGNUP_SOURCES = \[(.*?)\]", open(os.path.join(ROOT, "bridge", "src", "activity.js"), encoding="utf-8").read(), re.S)[1]
    assert words | {"connect_claude", "connect_chatgpt"} == set(re.findall(r'"([a-z_]+)"', server))


def test_not_sent_when_the_counts_are_off(monkeypatch):
    """The app passes the word on with a sign-up, unless the anonymous counts are switched off."""
    import app
    import bridge_client
    sent = []
    monkeypatch.setattr(bridge_client, "finish_sign_in", lambda *a: sent.append(a[-1]))

    class H:
        json_body = staticmethod(lambda: {"email": "a@example.com", "code": "1", "from": "linkedin"})
        send = staticmethod(lambda *a: None)
    for on in (True, False):
        monkeypatch.setattr(app, "usage_enabled", lambda on=on: on)
        try:
            app.Handler.account_post(H, "verify")
        except AttributeError:
            pass  # what it answers afterwards isn't tested here
    assert sent == ["linkedin", ""]


@pytest.mark.skipif(os.environ.get("CITRELLO_BRIDGE_E2E") != "1", reason="needs a running bridge")
def test_the_server_keeps_only_a_total(tmp_path, monkeypatch):
    import urllib.request
    import bridge_client as bc
    monkeypatch.setattr(bc, "ACCOUNT_FILE", str(tmp_path / "account.json"), raising=False)

    def totals():
        r = urllib.request.Request(bc.BRIDGE + "/admin/stats", headers={"Authorization": "Bearer testadmin"})
        rows = json.load(urllib.request.urlopen(r))["signup_sources"]
        return {k: sum(x["n"] for x in rows if x["source"] == k) for k in ("linkedin", "unknown")}

    def sign_in(email, found):
        code = bc.api("POST", "/api/auth/start", {"email": email})["dev_code"]
        bc.finish_sign_in(email, code, found=found)
    before, email = totals(), f"src{int(time.time() * 1000)}@example.org"
    sign_in(email, "linkedin")
    sign_in(email, "linkedin")  # the same account again: not a new sign-up
    sign_in("b" + email, "<b>anything else</b>")
    after = totals()
    assert after == {"linkedin": before["linkedin"] + 1, "unknown": before["unknown"] + 1}
    assert "linkedin" not in json.dumps(bc.account_info())
    bc.sign_out()
