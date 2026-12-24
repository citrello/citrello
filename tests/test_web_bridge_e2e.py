"""End to end: the web app (in Chromium and WebKit) signs in to a local bridge and answers ChatGPT/Claude from the
browser tab. An OAuth client (standing in for ChatGPT) searches the library, adds a reference and makes a Word file.

Run the bridge (see bridge/README.md) and serve the site, then:
  CITRELLO_BRIDGE_E2E=1 CITRELLO_BRIDGE=http://localhost:8787 CITRELLO_WEB_CHECK=http://localhost:8099 \
    pytest tests/test_web_bridge_e2e.py
"""
import json
import os
import sys
import re
import time
import urllib.parse
import urllib.request
import zipfile

import pytest

pytestmark = pytest.mark.skipif(os.environ.get("CITRELLO_BRIDGE_E2E") != "1" or not os.environ.get("CITRELLO_WEB_CHECK"),
                                reason="needs a running bridge and the site served locally")

import saved_lookups  # noqa: E402
import test_bridge_e2e as B  # noqa: E402  (its OAuth helpers)
from test_web_app import skip_welcome, BROWSERS, LOAD, bridge_blip, LATEX_BIB  # noqa: E402

BASE = os.environ.get("CITRELLO_WEB_CHECK", "").rstrip("/")


def access_token(email):
    """Sign in like ChatGPT does (OAuth with an emailed code) and return an access token."""
    B.EMAIL = email
    client, p, verifier = B.oauth_sign_in()
    _, _, html = B.call("POST", "/authorize", {**p, "step": "send", "email": email}, form=True)
    code = re.search(r"your code is (\d{6})", html).group(1)
    _, h, _ = B.allow(p, email, code)
    q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(h["Location"]).query))
    st, _, raw = B.call("POST", "/token", {"grant_type": "authorization_code", "code": q["code"],
                                           "redirect_uri": p["redirect_uri"], "client_id": client["client_id"],
                                           "code_verifier": verifier}, form=True)
    assert st == 200
    return json.loads(raw)["access_token"]


def tool(token, name, args):
    st, _, raw = saved_lookups.while_answering(lambda: B.rpc(token, "tools/call", {"name": name, "arguments": args}))
    assert st == 200, raw
    return json.loads(raw)["result"]


@pytest.mark.parametrize("browser_name", BROWSERS)
def test_browser_tab_is_the_device(browser_name, tmp_path):
    from playwright.sync_api import expect, sync_playwright
    email = f"web-{browser_name}-{int(time.time())}@example.com"
    shots = os.environ.get("CITRELLO_E2E_SHOTS") or str(tmp_path)
    bib = tmp_path / "refs.bib"
    bib.write_text(LATEX_BIB, encoding="utf-8")
    with sync_playwright() as pw:
        b = getattr(pw, browser_name).launch()
        ctx = b.new_context(viewport={"width": 1280, "height": 900}, accept_downloads=True)
        page = ctx.new_page()
        errors = []
        # WebKit reports a cloud-copy request cut off by the reload below as "access control checks" (it never reached
        # the server, which answers every request with the right headers): only that is ignored
        page.on("pageerror", lambda e: None if "/api/cloud due to access control checks" in str(e) else errors.append(str(e)))
        page.on("dialog", lambda d: d.accept())
        page.goto(f"{BASE}/app/?bridge={urllib.parse.quote(B.bc.BRIDGE)}")
        page.wait_for_selector("#webCover", state="detached", timeout=LOAD)
        expect(page.locator("#welcome")).to_contain_text("ChatGPT and Claude")
        skip_welcome(page)
        page.click('.side button.navb[data-tab="library"]')  # a new library opens on Home
        expect(page.locator("#connText")).to_have_text("Web connectors: not signed in")
        page.click("#openImport")
        page.click('[data-guide="imp-file"]')
        page.set_input_files("#importFile", str(bib))
        expect(page.locator("#libRows .ref")).to_have_count(2, timeout=60000)  # the third entry is a duplicate
        page.click("#gNext")

        # sign in with an emailed code (the local bridge hands the latest code to the test)
        page.click("#acctBtn"); page.click("#acctSettings")
        page.fill("#acctEmail", email)
        page.click("#acctSend")
        expect(page.locator("#acctCodeRow")).to_be_visible(timeout=30000)
        code = B.bc.start_sign_in(email)["dev_code"]
        page.fill("#acctCode", code)
        page.click("#acctVerify")
        expect(page.locator("#acctConn")).to_contain_text("Connected to ChatGPT and Claude", timeout=30000)
        expect(page.locator("#connText")).to_have_text("ChatGPT and web: connected", timeout=30000)
        page.locator("#acctIn details").first.click()
        expect(page.locator("#acctDevices")).to_contain_text("(web app)", timeout=30000)
        page.screenshot(path=os.path.join(shots, f"web-connector-{browser_name}.png"), full_page=True)

        # ChatGPT (an OAuth client) uses the library in this browser tab
        token = access_token(email)
        tools = json.loads(B.rpc(token, "tools/list")[2])["result"]["tools"]
        assert "search_references" in {t["name"] for t in tools}
        res = tool(token, "search_references", {"query": "offshore"})
        assert not res["isError"] and "topham2017" in res["content"][0]["text"]
        res = tool(token, "add_reference", {"reference": "Burton, T. and Jenkins, N. (2011). Wind Energy Handbook. "
                                                         "Wiley, Chichester.", "project": "From ChatGPT"})
        assert not res["isError"], res
        expect(page.locator("#projNav")).to_contain_text("From ChatGPT", timeout=30000)  # the page updates itself
        res = tool(token, "create_word_document", {"text": "Costs are high [@topham2017].", "title": "Draft",
                                                   "style": "ieee"})
        assert not res["isError"], res
        res = tool(token, "create_word_document", {"text": "x", "output_path": "/tmp/elsewhere.docx"})
        assert res["isError"]  # the same safeguard as the desktop: only Citrello's Documents folder

        # the Word file ChatGPT made, downloaded from Settings
        page.click('.side button.navb[data-tab="library"]')
        page.click("#acctBtn"); page.click("#acctSettings")
        link = page.locator("#webDocs a", has_text="Draft.docx")
        expect(link).to_be_visible(timeout=30000)
        with page.expect_download() as dl:
            link.click()
        with zipfile.ZipFile(dl.value.path()) as z:
            assert "ADDIN CSL_CITATION" in z.read("word/document.xml").decode("utf-8")

        # what ChatGPT added is still there after a reload, and the tab reconnects by itself
        page.goto(f"{BASE}/app/?bridge={urllib.parse.quote(B.bc.BRIDGE)}")  # a reload loses the test bridge
        page.wait_for_selector("#webCover", state="detached", timeout=LOAD)
        expect(page.locator("#connText")).to_have_text("ChatGPT and web: connected", timeout=30000)
        assert "Wind Energy Handbook" in tool(token, "search_references", {"query": "handbook"})["content"][0]["text"]

        # with the tab closed, ChatGPT is answered from the cloud copy (bridge/src/offline.js) ...
        page.close()
        time.sleep(1.5)
        res = tool(token, "search_references", {"query": "offshore"})
        assert not res["isError"] and "cloud copy" in res["content"][0]["text"]
        # ... and told to open Citrello for what needs it
        res = tool(token, "verify_references", {})
        assert res["isError"] and "citrello.app/app" in res["content"][0]["text"]

        # signing out stops the connection
        page = ctx.new_page()
        page.goto(f"{BASE}/app/?bridge={urllib.parse.quote(B.bc.BRIDGE)}")
        page.wait_for_selector("#webCover", state="detached", timeout=LOAD)
        page.click("#acctBtn"); page.click("#acctSettings")
        page.click("#acctSignOut")
        expect(page.locator("#connText")).to_have_text("Web connectors: not signed in", timeout=30000)
        time.sleep(1.5)
        # ChatGPT's own sign-in still works: no tab answers, the cloud copy does
        assert "cloud copy" in tool(token, "search_references", {"query": "offshore"})["content"][0]["text"]
        assert not errors, errors
        b.close()


@pytest.mark.parametrize("browser_name", BROWSERS)
def test_find_free_full_texts_in_the_browser(browser_name, tmp_path):
    """Free full texts arrive by themselves in the web app, against the real services: a paper free in Europe PMC (read
    by the browser), one free in a university repository (its PDF through the bridge's /api/oa-pdf), one behind a
    paywall. Full texts offers the browser extension for the rest (no "get the free ones" button any more)."""
    from playwright.sync_api import expect, sync_playwright
    bib = tmp_path / "three.bib"
    bib.write_text("""@article{plos2007, title={Organismal complexity and the evolution of gene regulation}, year={2007},
  doi={10.1371/journal.pone.0000217}}
@article{vetters2024, title={Sailing through end-of-life challenges}, year={2024}, doi={10.1016/j.rser.2024.114486}}
@article{lecun2015, title={Deep learning}, year={2015}, doi={10.1038/nature14539}}
""", encoding="utf-8")
    with sync_playwright() as pw:
        b = getattr(pw, browser_name).launch()
        page = b.new_context(viewport={"width": 1280, "height": 900}).new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(f"{BASE}/app/?bridge={urllib.parse.quote(B.bc.BRIDGE)}")
        page.wait_for_selector("#webCover", state="detached", timeout=LOAD)
        skip_welcome(page)
        page.click('.side button.navb[data-tab="library"]')  # a new library opens on Home
        page.click("#openImport")
        page.click('[data-guide="imp-file"]')
        page.set_input_files("#importFile", str(bib))
        expect(page.locator("#libRows .ref")).to_have_count(3, timeout=60000)
        page.click("#gNext")
        page.click('.side button.navb[data-tab="papers"]')
        expect(page.locator("#ftExt")).to_be_visible(timeout=60000)  # the tab draws once the library is read
        expect(page.locator("#ftExt")).to_have_attribute("href", re.compile(r"chromewebstore\.google\.com|citrello\.app/extension"))
        expect(page.locator("#ftGet")).to_have_count(0)
        # the background search (off on localhost unless asked for), while nobody clicks
        page.evaluate("localStorage.setItem('citrelloAutoFree', '1'); userActiveAt = 0; bgFreeSoon()")
        # the paywalled one may gain a free copy over time (Unpaywall found one for lecun2015 in Dec 2026): 2 or 3 of 3
        expect(page.locator("#ftSumText")).to_contain_text(re.compile(r"\b[23] of 3\b"), timeout=240000)
        page.wait_for_timeout(8000)  # the third one, if it is free now
        paywalled = "2 of 3" in page.locator("#ftSumText").inner_text()
        page.click('.side button.navb[data-tab="library"]')
        expect(page.locator('#libRows .ref[data-sel="vetters2024"] .ftmark')).to_be_visible(timeout=40000)  # (still looking for the third one)
        expect(page.locator('#libRows .ref[data-sel="plos2007"] .ftmark')).to_be_visible()
        expect(page.locator('#libRows .ref[data-sel="lecun2015"] .ftmark')).to_have_count(0 if paywalled else 1)
        assert not errors, errors
        b.close()


@pytest.mark.parametrize("browser_name", BROWSERS)
def test_claude_checks_what_my_sources_say(browser_name, tmp_path):
    """Claude's decision for each citation (through the bridge, with a pretend Claude API): signing in in a window,
    what the credits cover (the rest blurred, never sent), the exact words in "More details", the Plans window, and
    with more credits finding support in the library."""
    from playwright.sync_api import expect, sync_playwright
    import docx
    import anthropic_mock
    import stripe_mock
    from test_bridge_ai_e2e import sign_in as api_sign_in
    from test_sources import PAPER
    srv, pay = anthropic_mock.start(), stripe_mock.start()
    anthropic_mock.SEEN.clear()
    email = f"ai-{browser_name}-{int(time.time())}@example.com"
    admin = {"Authorization": "Bearer testadmin"}
    me = api_sign_in(email)                                                                # the account exists...
    assert B.call("POST", "/admin/credits", {"email": email, "credits": -91}, headers=admin)[0] == 200  # ...with 9 credits
    bib = tmp_path / "two.bib"
    bib.write_text("@article{topham2017, title={Sustainable decommissioning of an offshore wind farm}, author={Topham, Eva}, year={2017}}\n"
                   "@article{lee2021, title={Export cable recovery costs}, author={Lee, Ann}, year={2021}}\n", encoding="utf-8")
    d = docx.Document()
    d.add_paragraph("Removing the export cables was the largest share of the decommissioning cost [@topham2017]. "
                    "Leaving the cables buried doubled the cost [@topham2017]. "
                    "Vessel day rates were the largest uncertainty in the cost model [@topham2017]. "
                    "The farm had thirty turbines with foundations and cables [@topham2017].")
    doc = tmp_path / "claims.docx"
    d.save(str(doc))
    lee = ("Export cable recovery costs.\n\n" + " ".join(
        f"Part {i}. In every farm studied, leaving the export cables buried in place doubled the cost of later works." for i in range(15)))
    try:
        with sync_playwright() as pw:
            b = getattr(pw, browser_name).launch()
            page = b.new_context(viewport={"width": 1280, "height": 900}).new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(f"{BASE}/app/?bridge={urllib.parse.quote(B.bc.BRIDGE)}")
            page.wait_for_selector("#webCover", state="detached", timeout=LOAD)
            skip_welcome(page)
            page.click('.side button.navb[data-tab="library"]')
            page.click("#openImport")
            page.click('[data-guide="imp-file"]')
            page.set_input_files("#importFile", str(bib))
            expect(page.locator("#gResult")).to_contain_text("2 added", timeout=60000)
            page.keyboard.press("Escape")
            for key, text in (("topham2017", PAPER), ("lee2021", lee)):
                assert page.evaluate("""async ([key, text]) => (await fetch('/api/clip/fulltext', {method: 'POST',
                    headers: {'Content-Type': 'application/json', 'X-Key': key}, body: JSON.stringify({text})})).status""", [key, text]) == 200
            page.click('.side button.navb[data-tab="home"]')
            page.set_input_files("#chkFile", str(doc))
            src = page.locator("#chkSrc .src")
            # the claims show by themselves; nothing goes to Claude until a claim's Check is clicked
            expect(src).to_have_count(4, timeout=120000)
            expect(src.nth(0).locator("[data-check]")).to_have_text("Check · 3 credits")
            src.nth(0).locator("[data-check]").click()
            # the first claim check: a word about access (university network, VPN or library login), once
            expect(page.locator("#ftAccess")).to_be_visible()
            expect(page.locator("#ftAccessGo")).to_have_text("I have access: check my claims")
            page.click("#ftAccessGo")
            expect(page.locator("#signinDlg")).to_be_visible()  # not signed in: signing in happens in a window, right here
            page.fill("#siEmail", email)
            page.click("#siSend")
            expect(page.locator("#siStep2")).to_be_visible(timeout=30000)
            page.fill("#siCode", B.bc.start_sign_in(email)["dev_code"])
            page.click("#siVerify")
            expect(page.locator("#signinDlg")).to_be_hidden(timeout=30000)
            # straight on to Claude for that one claim (no second question)
            expect(src.nth(0)).to_contain_text("Supports this", timeout=60000)
            expect(src.nth(0)).to_contain_text("✓ Checked")
            expect(src.nth(1).locator("[data-check]")).to_be_visible()  # the others wait for their own click
            src.nth(1).locator("[data-check]").click()
            expect(src.nth(1)).to_contain_text("Seems to contradict this", timeout=60000)
            src.nth(2).locator("[data-check]").click()
            expect(src.nth(2)).to_contain_text("✓ Checked", timeout=60000)
            expect(page.locator("#srcAi")).to_contain_text("0 credits left")
            src.nth(3).locator("[data-check]").click()  # 9 credits covered 3 claims: the 4th opens the plans
            expect(page.locator("#proDlg")).to_be_visible(timeout=30000)
            page.click("#proClose")
            expect(src.nth(0).locator(".src-cite")).to_have_text("[@topham2017]")  # the citation as in the paper
            assert not any("thirty turbines" in json.dumps(r["body"]) for r in anthropic_mock.SEEN)  # the 4th was never sent
            # More details: the paper, Claude's reason and the exact words, highlighted
            src.nth(1).locator("[data-src-more]").click()
            expect(src.nth(1).locator("mark")).to_contain_text("halved that cost")
            expect(src.nth(1)).to_contain_text("The paper says it halved the cost.")
            # no credits left: finding support opens the Plans window, with Stripe's prices
            src.nth(1).locator('[data-src-find="library"]').click()
            expect(page.locator("#proDlg")).to_be_visible()
            expect(page.locator("#proLead")).to_contain_text("needs 8 credits and 0 are left")
            expect(page.locator("#planList .plan-card", has_text="Researcher")).to_contain_text("£18")
            page.check("#planEvery input[value=year]")
            expect(page.locator("#planList .plan-card", has_text="Researcher")).to_contain_text("£150")
            page.click("#proLater")
            # more credits (given by the admin here; a plan in real life): a better source from the library
            assert B.call("POST", "/admin/credits", {"email": email, "credits": 100}, headers=admin)[0] == 200
            src.nth(1).locator('[data-src-find="library"]').click()
            expect(src.nth(1).locator(".src-found")).to_contain_text("In your library, from the full text", timeout=60000)
            assert src.nth(1).locator('[data-src-find="web"]').count() == 0          # no web search (switched off)
            # use it instead: it goes into the fixed copy (and can be undone)
            src.nth(1).locator('.src-found [data-use]:not([data-keep])').first.click()
            expect(src.nth(1).locator(".src-rep")).to_contain_text("Replaced by")
            expect(page.locator("#chkFixPanel")).to_contain_text("1 better source from your claims")
            page.locator("#chkSrcPanel").screenshot(path=os.path.join(os.environ.get("CITRELLO_E2E_SHOTS") or str(tmp_path), f"web-bridge-{browser_name}-claims.png"))
            page.click("#chkFix")
            expect(page.locator("#chkFixPanel")).to_contain_text("1 better source.", timeout=60000)
            with page.expect_download() as dl:
                page.click("#chkFixed")
            assert dl.value.suggested_filename == "claims-citrello.docx"
            fixed = "\n".join(p.text for p in docx.Document(dl.value.path()).paragraphs)
            assert "Lee" in fixed and "Export cable recovery costs" in fixed  # the better source, cited and listed
            # Check all: only the claim not checked yet goes to Claude
            n = len(anthropic_mock.SEEN)
            page.click("#srcAll")
            expect(src.nth(3).locator(".tag")).to_contain_text("Supports this", timeout=60000)
            expect(page.locator("#srcAll")).to_have_count(0)  # everything checked
            expect(page.locator("#srcAi")).to_contain_text("89 credits left")
            assert len(anthropic_mock.SEEN) == n + 1
            # the account at the bottom of the sidebar: name from the email, credits left; its menu opens the plans
            expect(page.locator("#acctCred")).to_contain_text("89", timeout=30000)
            expect(page.locator("#acctName")).to_have_text(f"Ai {browser_name.title()}")  # ai-<browser>-<digits>@...
            expect(page.locator("#acctSub")).to_have_text("Free plan")
            page.click("#acctBtn")
            expect(page.locator("#amWho")).to_have_text(email)
            page.screenshot(path=os.path.join(os.environ.get("CITRELLO_E2E_SHOTS") or str(tmp_path), f"web-bridge-{browser_name}-account-menu.png"))
            page.click("#amUp")
            expect(page.locator("#planList .plan-card", has_text="Student")).to_be_visible(timeout=30000)
            page.click("#proClose")
            # a plan (paid on Stripe's page in real life), then cancelled and resumed in Settings, without Stripe's page
            st, _, raw = B.call("POST", "/api/billing/checkout", {"plan": "student", "interval": "month"}, headers=me)
            sid = json.loads(raw)["url"].rsplit("/", 1)[1]
            assert B.call("POST", "/api/stripe/webhook", {"type": "checkout.session.completed", "data": {"object": {"id": sid}}})[0] == 200
            page.click("#acctBtn")
            page.click("#amBilling")
            bill = page.locator("#billCard")
            expect(bill).to_contain_text("Student plan", timeout=30000)
            expect(bill).to_contain_text("Renews on")
            expect(page.locator("#acctSub")).to_have_text("Student plan")
            page.once("dialog", lambda d: d.accept())
            page.click("#billCancel")
            expect(bill).to_contain_text("Cancelled: ends on", timeout=30000)
            assert stripe_mock.STATE["subs"][stripe_mock.STATE["sessions"][sid]["subscription"]]["cancel_at_period_end"] is True
            page.screenshot(path=os.path.join(os.environ.get("CITRELLO_E2E_SHOTS") or str(tmp_path), f"web-bridge-{browser_name}-billing.png"))
            page.click("#billResume")
            expect(bill).to_contain_text("Renews on", timeout=30000)
            assert stripe_mock.STATE["subs"][stripe_mock.STATE["sessions"][sid]["subscription"]]["cancel_at_period_end"] is False
            page.click('.side button.navb[data-tab="home"]')
            page.locator("#chkSrcPanel").scroll_into_view_if_needed()
            page.screenshot(path=os.path.join(os.environ.get("CITRELLO_E2E_SHOTS") or str(tmp_path), f"web-bridge-{browser_name}-claude.png"))
            assert not errors, errors
            b.close()
    finally:
        srv.stop()
        pay.stop()


@pytest.mark.parametrize("browser_name", BROWSERS)
def test_cloud_copy_keeps_the_library(browser_name, tmp_path):
    """Signed out, the Library says to sign in so the library isn't lost; signing in (in a window) saves a cloud copy;
    in another browser, signing in brings the library back with the papers' text; Settings can turn it off."""
    from playwright.sync_api import expect, sync_playwright
    from test_sources import PAPER
    email = f"cloud-{browser_name}-{int(time.time())}@example.com"
    bib = tmp_path / "two.bib"
    bib.write_text("@article{topham2017, title={Sustainable decommissioning of an offshore wind farm}, author={Topham, Eva}, year={2017}}\n"
                   "@article{lee2021, title={Export cable recovery costs}, author={Lee, Ann}, year={2021}}\n", encoding="utf-8")
    url = f"{BASE}/app/?bridge={urllib.parse.quote(B.bc.BRIDGE)}"

    def open_app(ctx):
        page = ctx.new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(url)
        page.wait_for_selector("#webCover", state="detached", timeout=LOAD)
        skip_welcome(page)
        return page

    def sign_in(page):
        expect(page.locator("#signinDlg")).to_be_visible()
        page.fill("#siEmail", email)
        page.click("#siSend")
        expect(page.locator("#siStep2")).to_be_visible(timeout=30000)
        page.fill("#siCode", B.bc.start_sign_in(email)["dev_code"])
        page.click("#siVerify")
        expect(page.locator("#signinDlg")).to_be_hidden(timeout=30000)

    errors = []
    with sync_playwright() as pw:
        b = getattr(pw, browser_name).launch()
        # browser A: a library, then the reminder: sign in so you don't lose it
        a = open_app(b.new_context(viewport={"width": 1280, "height": 900}))
        a.click('.side button.navb[data-tab="library"]')
        a.click("#openImport")
        a.click('[data-guide="imp-file"]')
        a.set_input_files("#importFile", str(bib))
        expect(a.locator("#gResult")).to_contain_text("2 added", timeout=60000)
        a.keyboard.press("Escape")
        assert a.evaluate("""async (text) => (await fetch('/api/clip/fulltext', {method: 'POST',
            headers: {'Content-Type': 'application/json', 'X-Key': 'topham2017'}, body: JSON.stringify({text})})).status""", PAPER) == 200
        a.click("#acctBtn"); a.click("#acctSettings")
        a.click('.side button.navb[data-tab="library"]')
        nag = a.locator("#webBackupNag")
        expect(nag).to_contain_text("Sign in so you don't lose it", timeout=30000)
        a.click("#webNagSignIn")
        sign_in(a)
        a.click("#acctBtn"); a.click("#acctSettings")
        expect(a.locator("#webCloudInfo")).to_contain_text("2 references and 1 papers' text", timeout=60000)
        a.click('.side button.navb[data-tab="library"]')
        expect(nag).to_be_hidden()  # signed in, with the cloud copy: no reminder
        # browser B: empty; signing in brings the library back, with the paper's text
        bb = open_app(b.new_context(viewport={"width": 1280, "height": 900}))
        bb.click("#acctBtn"); bb.click("#acctSettings")
        bb.fill("#acctEmail", email)
        bb.click("#acctSend")
        expect(bb.locator("#acctCodeRow")).to_be_visible(timeout=30000)
        bb.fill("#acctCode", B.bc.start_sign_in(email)["dev_code"])
        bb.click("#acctVerify")
        bb.click('.side button.navb[data-tab="library"]')
        expect(bb.locator("#libRows .ref")).to_have_count(2, timeout=60000)
        expect(bb.locator("#libChips")).to_contain_text("1 with full text")
        # deleting every reference is a choice: it doesn't come back (it did, a few seconds later), and the
        # cloud copy follows, so browser A empties too
        bb.on("dialog", lambda d: d.accept())
        bb.check("#selAll")
        bb.click("#selDelete")
        expect(bb.locator("#libEmpty")).to_be_visible()
        bb.wait_for_timeout(12000)  # the save comes 6 s after a change
        expect(bb.locator("#libEmpty")).to_be_visible()
        bb.click("#acctBtn"); bb.click("#acctSettings")
        expect(bb.locator("#webCloudInfo")).to_contain_text("0 references", timeout=30000)
        a.goto(url)  # (a reload loses the test bridge)
        a.wait_for_selector("#webCover", state="detached", timeout=LOAD)
        a.click('.side button.navb[data-tab="library"]')
        expect(a.locator("#libEmpty")).to_be_visible(timeout=60000)
        # Settings: turn it off (and delete it from the server)
        bb.click("#acctBtn"); bb.click("#acctSettings")
        bb.click("#webCloudOff")
        expect(bb.locator("#webCloudInfo")).to_contain_text("The cloud copy is off", timeout=30000)
        assert not errors, errors
        b.close()


@pytest.mark.parametrize("browser_name", BROWSERS)
def test_other_account_in_the_same_browser(browser_name, tmp_path):
    """Signing out takes the library with the account: it's saved to the account's cloud copy, then this browser
    forgets it (references and their text), so the next person (or account) sees an empty library. Signing in again
    brings it back. With the cloud copy switched off, Citrello asks before signing out (Cancel: still signed in)."""
    from playwright.sync_api import expect, sync_playwright
    t = int(time.time())
    first, second = f"first-{browser_name}-{t}@example.com", f"second-{browser_name}-{t}@example.com"
    bib = tmp_path / "two.bib"
    bib.write_text("@article{topham2017, title={Sustainable decommissioning of an offshore wind farm}, author={Topham, Eva}, year={2017}}\n"
                   "@article{lee2021, title={Export cable recovery costs}, author={Lee, Ann}, year={2021}}\n", encoding="utf-8")
    errors, dialogs, answer = [], [], {"accept": False}

    def on_dialog(d):
        dialogs.append(d.message)
        d.accept() if answer["accept"] else d.dismiss()

    def open_app(page):
        page.goto(f"{BASE}/app/?bridge={urllib.parse.quote(B.bc.BRIDGE)}")
        page.wait_for_selector("#webCover", state="detached", timeout=LOAD)
        if page.locator("#wWebStart").is_visible():
            skip_welcome(page)

    def sign_in(page, email):
        page.click("#acctBtn"); page.click("#acctSettings")
        page.fill("#acctEmail", email)
        page.click("#acctSend")
        expect(page.locator("#acctCodeRow")).to_be_visible(timeout=30000)
        page.wait_for_timeout(1500)  # the page's own code request first: only the latest code works
        page.fill("#acctCode", B.bc.start_sign_in(email)["dev_code"])
        page.click("#acctVerify")
        expect(page.locator("#acctSignOut")).to_be_visible(timeout=30000)

    def sign_out(page):
        page.click("#acctBtn"); page.click("#acctSettings")
        page.click("#acctSignOut")

    def library_count(page):
        page.click('.side button.navb[data-tab="library"]')
        return page.locator("#libRows .ref")

    def cloud_items(page, email):  # what the account's cloud copy holds, asked with that account's token
        return page.evaluate("""async ([bridge, token]) => (await (await fetch(bridge + '/api/cloud',
            {headers: {Authorization: 'Bearer ' + token}})).json())""", [B.bc.BRIDGE, token_of(email)])

    def token_of(email):
        return json.loads(B.call("POST", "/api/auth/verify", {"email": email, "code": B.bc.start_sign_in(email)["dev_code"]})[2])["token"]

    with sync_playwright() as pw:
        b = getattr(pw, browser_name).launch()
        page = b.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.on("pageerror", lambda e: None if bridge_blip(e) else errors.append(str(e)))
        page.on("dialog", on_dialog)
        open_app(page)
        page.click('.side button.navb[data-tab="library"]')
        page.click("#openImport")
        page.click('[data-guide="imp-file"]')
        page.set_input_files("#importFile", str(bib))
        expect(page.locator("#gResult")).to_contain_text("2 added", timeout=60000)
        page.keyboard.press("Escape")
        sign_in(page, first)
        expect(page.locator("#webCloudInfo")).to_contain_text("2 references", timeout=60000)

        # signing out: saved to the account, then gone from this browser
        with page.expect_navigation(timeout=60000):  # it saves, empties this browser and reloads
            sign_out(page)
        page.wait_for_selector("#webCover", state="detached", timeout=LOAD)  # (leaving mid-load is an error in WebKit)
        open_app(page)  # (again with the local server: the page's own reload goes to the real one)
        expect(library_count(page)).to_have_count(0, timeout=30000)
        assert cloud_items(page, first)["items"] == 2

        # the next account sees an empty library, not the first one's (and isn't asked about it)
        sign_in(page, second)
        page.wait_for_timeout(3000)
        expect(library_count(page)).to_have_count(0)
        assert not dialogs, dialogs
        with page.expect_navigation(timeout=60000):  # it saves, empties this browser and reloads
            sign_out(page)
        page.wait_for_selector("#webCover", state="detached", timeout=LOAD)  # (leaving mid-load is an error in WebKit)
        open_app(page)  # (again with the local server: the page's own reload goes to the real one)

        # the first account again: its library comes back, also when a sync that began before the sign-in (and saw
        # nobody signed in) is still running: held here for 12 seconds
        page.evaluate("""() => { const f = window.fetch; let hold = true;
            window.fetch = async (u, o) => { const mine = hold && String(u).includes('/api/ai/session'); if (mine) hold = false;
                const r = await f(u, o); if (mine) await new Promise((ok) => setTimeout(ok, 12000)); return r; };
            window.citrelloWeb.cloudSync(); }""")
        sign_in(page, first)
        expect(library_count(page)).to_have_count(2, timeout=20000)

        # with the cloud copy switched off: asked first; Cancel keeps you signed in with your library
        page.evaluate("localStorage.setItem('citrelloCloudOff', '1')")
        sign_out(page)
        for _ in range(40):
            if dialogs:
                break
            page.wait_for_timeout(250)
        assert dialogs and "Save your library" in dialogs[-1], dialogs
        expect(page.locator("#acctSignOut")).to_be_visible()
        expect(library_count(page)).to_have_count(2)
        assert not errors, errors
        b.close()


@pytest.mark.parametrize("browser_name", BROWSERS)
def test_bib_link_in_the_web_app(browser_name, tmp_path):
    """Settings → "A .bib link for Overleaf": the link serves the library's .bib (Citrello's keys), and it follows the
    library when references are added."""
    import http.client
    from playwright.sync_api import expect, sync_playwright
    email = f"biblink-{browser_name}-{int(time.time())}@example.com"
    bib = tmp_path / "two.bib"
    bib.write_text("@article{topham2017, title={Sustainable decommissioning of an offshore wind farm}, author={Topham, Eva}, year={2017}}\n",
                   encoding="utf-8")

    def fetch(url):
        u = urllib.parse.urlsplit(url)
        c = http.client.HTTPConnection(u.hostname, u.port or 80, timeout=30)
        c.request("GET", u.path)
        r = c.getresponse()
        return r.status, r.read().decode()

    errors = []
    with sync_playwright() as pw:
        b = getattr(pw, browser_name).launch()
        page = b.new_context(viewport={"width": 1280, "height": 900}).new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("dialog", lambda d: d.accept())
        page.goto(f"{BASE}/app/?bridge={urllib.parse.quote(B.bc.BRIDGE)}")
        page.wait_for_selector("#webCover", state="detached", timeout=LOAD)
        skip_welcome(page)
        page.click('.side button.navb[data-tab="library"]')
        page.click("#openImport")
        page.click('[data-guide="imp-file"]')
        page.set_input_files("#importFile", str(bib))
        expect(page.locator("#gResult")).to_contain_text("1 added", timeout=60000)
        page.keyboard.press("Escape")
        page.click("#acctBtn"); page.click("#acctSettings")
        page.fill("#acctEmail", email)
        page.click("#acctSend")
        expect(page.locator("#acctCodeRow")).to_be_visible(timeout=30000)
        page.fill("#acctCode", B.bc.start_sign_in(email)["dev_code"])
        page.click("#acctVerify")
        expect(page.locator("#acctSignOut")).to_be_visible(timeout=30000)
        page.click("#bibLinkOn")
        expect(page.locator("#bibLinkUrl")).to_contain_text("/bib/", timeout=30000)
        expect(page.locator("#bibLinkState")).to_contain_text("1 references", timeout=30000)
        url = page.locator("#bibLinkUrl").text_content()
        st, text = fetch(url)
        assert st == 200 and "{topham2017," in text.lower()  # the key from the imported .bib, kept
        # a new reference: the cloud copy saves, and the .bib link follows
        page.click('.side button.navb[data-tab="library"]')
        page.click("#openAdd")
        page.fill("#addText", "Burton, T., Jenkins, N., Sharpe, D., Bossanyi, E. (2011). Wind Energy Handbook. Wiley.")
        page.click("#addGo")
        expect(page.locator("#addResults")).to_contain_text("Added", timeout=60000)
        for _ in range(40):
            if "Burton" in fetch(url)[1]:
                break
            time.sleep(1)
        assert "Burton" in fetch(url)[1]
        assert not errors, errors
        b.close()


@pytest.mark.parametrize("browser_name", BROWSERS)
def test_fix_a_paper_signed_in(browser_name, tmp_path):
    """Documents → Fix and format asks to sign in; signed in, it fixes the paper (Zotero citations become live ones,
    duplicates merged) and the fixed Word file downloads."""
    import zipfile
    import docx
    from playwright.sync_api import expect, sync_playwright
    sys.path.insert(0, os.path.dirname(__file__))
    import test_doccheck as T
    email = f"fix-{browser_name}-{int(time.time())}@example.com"
    d = docx.Document()
    p = d.add_paragraph("Decommissioning is costly ")
    T.add_field(p, T.csl_field([T.TOPHAM], zotero=True))
    p = d.add_paragraph("and reviewed ")
    T.add_field(p, T.csl_field([T.VETTERS, dict(T.TOPHAM, id="t2")], zotero=True))
    paper = str(tmp_path / "paper.docx")
    d.save(paper)
    errors = []
    with sync_playwright() as pw:
        b = getattr(pw, browser_name).launch()
        page = b.new_context(viewport={"width": 1280, "height": 900}, accept_downloads=True).new_page()
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(f"{BASE}/app/?bridge={urllib.parse.quote(B.bc.BRIDGE)}")
        page.wait_for_selector("#webCover", state="detached", timeout=LOAD)
        skip_welcome(page)
        page.click('.side button.navb[data-tab="home"]')
        page.set_input_files("#chkFile", paper)
        res = page.locator("#chkResult")
        expect(res).to_contain_text("listed more than once", timeout=LOAD)
        page.select_option("#chkStyle", "ieee")
        page.click("#chkFix")
        expect(page.locator("#signinDlg")).to_be_visible()
        page.fill("#siEmail", email)
        page.click("#siSend")
        expect(page.locator("#siStep2")).to_be_visible(timeout=30000)
        page.fill("#siCode", B.bc.start_sign_in(email)["dev_code"])
        page.click("#siVerify")  # signed in: the fix carries on by itself
        expect(res).to_contain_text("Merged:", timeout=LOAD)
        with page.expect_download() as dl:
            page.click("#chkResult a.btn.primary")
        with zipfile.ZipFile(dl.value.path()) as z:
            xml = z.read("word/document.xml").decode("utf-8")
        assert "ZOTERO_ITEM" not in xml and "ADDIN CSL_CITATION" in xml and "CSL_BIBLIOGRAPHY" in xml
        assert not errors, errors
        b.close()


@pytest.mark.parametrize("browser_name", BROWSERS)
def test_claude_adds_while_no_tab_is_open(browser_name, tmp_path):
    """No Citrello tab open: Claude adds a paper by DOI to the cloud copy (bridge/src/offline.js). Opening the web app
    again brings it in, both for someone who already has a library and for a new user who never opened Citrello."""
    from playwright.sync_api import expect, sync_playwright
    import test_bridge_offline_e2e as OFF
    t = time.time_ns()
    old, new = f"tabless-{browser_name}-{t}@example.com", f"tabless-new-{browser_name}-{t}@example.com"
    doi = "10.1016/j.renene.2017.01.001"
    bib = tmp_path / "two.bib"
    bib.write_text("@article{topham2017, title={Sustainable decommissioning of an offshore wind farm}, author={Topham, Eva}, year={2017}}\n"
                   "@article{lee2021, title={Export cable recovery costs}, author={Lee, Ann}, year={2021}}\n", encoding="utf-8")
    errors = []
    with OFF.pretend_doi_org(), sync_playwright() as pw:
        b = getattr(pw, browser_name).launch()

        def open_app(ctx):
            page = ctx.new_page()
            page.on("pageerror", lambda e: None if "access control checks" in str(e) else errors.append(str(e)))
            page.on("dialog", lambda d: (errors.append("asked: " + d.message), d.dismiss()))  # merged, never asked
            page.goto(f"{BASE}/app/?bridge={urllib.parse.quote(B.bc.BRIDGE)}")
            page.wait_for_selector("#webCover", state="detached", timeout=LOAD)
            return page

        def sign_in(page, email):
            page.click("#acctBtn"); page.click("#acctSettings")
            page.fill("#acctEmail", email)
            page.click("#acctSend")
            expect(page.locator("#acctCodeRow")).to_be_visible(timeout=30000)
            page.fill("#acctCode", B.bc.start_sign_in(email)["dev_code"])
            page.click("#acctVerify")
            expect(page.locator("#acctSignOut")).to_be_visible(timeout=30000)

        # someone with a library in the web app, saved to the cloud copy; then the tab is closed
        ctx = b.new_context(viewport={"width": 1280, "height": 900})
        page = open_app(ctx)
        skip_welcome(page)
        page.click('.side button.navb[data-tab="library"]')
        page.click("#openImport")
        page.click('[data-guide="imp-file"]')
        page.set_input_files("#importFile", str(bib))
        expect(page.locator("#gResult")).to_contain_text("2 added", timeout=60000)
        page.keyboard.press("Escape")
        sign_in(page, old)
        expect(page.locator("#webCloudInfo")).to_contain_text("2 references", timeout=60000)
        page.close()
        token = access_token(old)
        for _ in range(20):  # the tab's connection is gone
            res = tool(token, "search_references", {"query": "decommissioning"})
            if "cloud copy" in res["content"][0]["text"]:
                break
            time.sleep(0.5)
        assert json.loads(res["content"][0]["text"])["matches"] == 1
        res = tool(token, "add_reference", {"reference": doi})
        assert not res["isError"] and json.loads(res["content"][0]["text"])["status"] == "added"
        # the tab opens again: the paper Claude added is there, and Claude talks to the tab again
        page = open_app(ctx)
        page.click('.side button.navb[data-tab="library"]')
        expect(page.locator("#libRows .ref")).to_have_count(3, timeout=60000)
        expect(page.locator("#libRows")).to_contain_text("A pretend paper about wind")
        page.wait_for_timeout(1000)
        expect(page.locator("#libRows .ref")).to_have_count(3)
        for _ in range(40):
            res = tool(token, "search_references", {"query": "wind"})
            if "cloud copy" not in res["content"][0]["text"]:
                break
            time.sleep(0.5)
        out = json.loads(res["content"][0]["text"])
        assert out["matches"] == 2 and "answered_from" not in out  # from the open tab

        # a new user: connected Claude, never opened Citrello; Claude adds a paper; then they open the web app
        token = access_token(new)
        out = json.loads(tool(token, "search_references", {"query": ""})["content"][0]["text"])
        assert out["total_in_library"] == 0 and "next_step" in out
        assert not tool(token, "add_reference", {"reference": f"https://doi.org/{doi}"})["isError"]
        page = open_app(b.new_context(viewport={"width": 1280, "height": 900}))
        skip_welcome(page)
        sign_in(page, new)
        page.click('.side button.navb[data-tab="library"]')
        expect(page.locator("#libRows .ref")).to_have_count(1, timeout=60000)
        expect(page.locator("#libRows")).to_contain_text("A pretend paper about wind")
        assert not errors, errors
        b.close()


@pytest.mark.parametrize("browser_name", BROWSERS)
def test_paper_cards(browser_name, tmp_path):
    """A paper card in the reference's details: sign in, agree once, Claude (pretend) writes it for 1 credit; quotes
    that aren't in the paper are dropped; "Cards for all papers with full text" makes the rest."""
    from playwright.sync_api import expect, sync_playwright
    import anthropic_mock
    from test_bridge_ai_e2e import PAPER
    srv = anthropic_mock.start()
    email = f"cards-{browser_name}-{int(time.time())}@example.com"
    bib = tmp_path / "three.bib"
    bib.write_text("@article{topham2017, title={Sustainable decommissioning of an offshore wind farm}, author={Topham, Eva}, year={2017}}\n"
                   "@article{lee2021, title={Export cable recovery costs}, author={Lee, Ann}, year={2021}}\n"
                   "@article{nofull2020, title={No text for this one}, author={Ng, Al}, year={2020}}\n", encoding="utf-8")
    lee = ("Export cable recovery costs. " + " ".join(
        f"Part {i}. In every farm studied, leaving the export cables buried in place doubled the cost of later works." for i in range(15)))
    errors = []
    try:
        with sync_playwright() as pw:
            b = getattr(pw, browser_name).launch()
            page = b.new_context(viewport={"width": 1280, "height": 900}).new_page()
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(f"{BASE}/app/?bridge={urllib.parse.quote(B.bc.BRIDGE)}")
            page.wait_for_selector("#webCover", state="detached", timeout=LOAD)
            skip_welcome(page)
            page.click('.side button.navb[data-tab="library"]')
            page.click("#openImport")
            page.click('[data-guide="imp-file"]')
            page.set_input_files("#importFile", str(bib))
            expect(page.locator("#gResult")).to_contain_text("3 added", timeout=60000)
            page.keyboard.press("Escape")
            for key, text in (("topham2017", PAPER), ("lee2021", lee)):
                assert page.evaluate("""async ([key, text]) => (await fetch('/api/clip/fulltext', {method: 'POST',
                    headers: {'Content-Type': 'application/json', 'X-Key': key}, body: JSON.stringify({text})})).status""", [key, text]) == 200
            page.evaluate("loadLibrary()")
            # no full text: nothing to read yet
            page.click('#libRows .ref[data-sel="nofull2020"]')
            expect(page.locator("#cardBox")).to_contain_text("Add its full text first")
            # not signed in: says so
            page.click('#libRows .ref[data-sel="topham2017"]')
            page.click("[data-card-make]")
            expect(page.locator("#cardMsg")).to_contain_text("Sign in first", timeout=30000)
            page.click("#acctBtn"); page.click("#acctSettings")
            page.fill("#acctEmail", email)
            page.click("#acctSend")
            expect(page.locator("#acctCodeRow")).to_be_visible(timeout=30000)
            page.fill("#acctCode", B.bc.start_sign_in(email)["dev_code"])
            page.click("#acctVerify")
            expect(page.locator("#acctSignOut")).to_be_visible(timeout=30000)
            page.click('.side button.navb[data-tab="library"]')
            page.click('#libRows .ref[data-sel="topham2017"]')
            # one click: the card (no separate "send it to Claude?" question)
            page.click("[data-card-make]")
            card = page.locator("#cardBox .pcard")
            expect(card).to_contain_text("Question:", timeout=60000)
            quotes = card.locator("blockquote")
            expect(quotes).to_have_count(2)  # the pretend Claude's made-up third quote is dropped
            expect(card).to_contain_text("No exact quote found in the text")
            assert "removed at the end of their life" in card.inner_text()
            page.screenshot(path=os.path.join(os.environ.get("CITRELLO_E2E_SHOTS") or str(tmp_path), f"paper-card-{browser_name}.png"))
            # the rest of a project: inside a project, the button covers that project; it says how many and the cost first
            page.evaluate("post('/api/library/projects-bulk', {keys: ['lee2021', 'nofull2020'], add: ['Thesis']}).then(() => loadLibrary())")
            page.click('#projNav [data-proj-nav="Thesis"]')
            page.click('#libRows .ref[data-sel="lee2021"]')
            expect(page.locator("[data-card-all]")).to_have_text('Cards for all of "Thesis"')
            page.click("[data-card-all]")
            expect(page.locator("#cardMsg")).to_contain_text('1 paper in "Thesis" has full text and no card yet: 1 credit')
            page.click("#cardGo")
            expect(page.locator("#cardBox .pcard")).to_contain_text("Question:", timeout=60000)
            page.click('#projNav [data-proj-nav="*"]')
            page.click('#libRows .ref[data-sel="nofull2020"]')
            expect(page.locator("#cardBox")).to_contain_text("Add its full text first")
            assert page.evaluate("fetch('/api/supervisor/cards-needed', {method: 'POST', body: '{}'}).then((r) => r.json())")["n"] == 0
            quota = page.evaluate("aiFetch('GET', '/api/ai/quota')")
            assert quota["credits"] == 98  # 1 credit per card
            assert not errors, errors
            b.close()
    finally:
        srv.stop()


def test_sign_up_with_google():
    """The sign-up screen on first opening: with the server offering Google, "Continue with Google" works at once
    ("By continuing, you agree..." under it) and signs in (Google's own button can't load here, so the test hands the page a token from tests/google_mock.py,
    as Google's button would), keeps the unticked feature emails off, and suggests the browser extension next."""
    from playwright.sync_api import expect, sync_playwright
    google_mock = pytest.importorskip("google_mock")
    google_mock.start()
    email = f"google-{int(time.time())}@example.com"
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        page = b.new_page(viewport={"width": 1280, "height": 900})
        page.route("https://accounts.google.com/**", lambda r: r.fulfill(status=200, content_type="text/javascript",
            body="window.google={accounts:{id:{initialize(o){window.__gsi=o},renderButton(el){el.innerHTML='<button id=gbtn>Continue with Google</button>'}}}}"))
        page.goto(f"{BASE}/pricing.html?ref=tiktok")  # a link in a post, then the app: the sign-up counts for it
        page.goto(f"{BASE}/app/?bridge={urllib.parse.quote(B.bc.BRIDGE)}")
        page.wait_for_selector("#webCover", state="detached", timeout=LOAD)
        expect(page.locator("#welcome")).to_contain_text("100 free credits")
        expect(page.locator("#wGoogleBox")).to_be_visible(timeout=30000)
        expect(page.locator("#wGoogle")).to_contain_text("Continue with Google")  # ready at once; the terms line is under it
        page.evaluate("t => window.__gsi.callback({credential: t})", google_mock.id_token(email))
        expect(page.locator("#wDone")).to_be_visible(timeout=30000)
        expect(page.locator("#wExtStep")).to_be_visible()  # no extension yet: it's the next step
        expect(page.locator("#wExt")).to_have_attribute("href", re.compile("chromewebstore.google.com"))
        page.click("#wFinish")
        expect(page.locator("#welcome")).to_be_hidden()
        expect(page.locator("#acctBtn")).to_contain_text(email.split("@")[0][:6], ignore_case=True, timeout=30000)
        acc = page.evaluate("fetch('/api/account').then(r => r.json())")
        assert acc["signed_in"] and acc["email"] == email
        r = urllib.request.Request(B.bc.BRIDGE + "/admin/stats", headers={"Authorization": "Bearer testadmin"})
        assert any(x["source"] == "tiktok" for x in json.load(urllib.request.urlopen(r))["signup_sources"])
        b.close()


GSI = ("window.google={accounts:{id:{initialize(o){window.__gsi=o},"
       "renderButton(el){el.innerHTML='<button id=gbtn>Continue with Google</button>'}}}}")


@pytest.mark.parametrize("browser_name", BROWSERS)
def test_connecting_claude_opens_the_app_signed_in(browser_name, tmp_path):
    """Claude's sign-in page: Google (or a code), one button, and both Claude's page and the app are ready."""
    google_mock = pytest.importorskip("google_mock")
    from playwright.sync_api import expect, sync_playwright
    google_mock.start()
    shots = os.environ.get("CITRELLO_E2E_SHOTS") or str(tmp_path)
    email = f"conn-{browser_name}-{int(time.time())}@example.com"
    B.EMAIL = email

    def link():
        _, p, _ = B.oauth_sign_in(BASE + "/privacy.html", "Claude")  # a page here stands in for Claude's
        return os.environ["CITRELLO_BRIDGE"].rstrip("/") + "/authorize?" + urllib.parse.urlencode(p)
    with sync_playwright() as pw:
        b = getattr(pw, browser_name).launch()
        ctx = b.new_context(viewport={"width": 1280, "height": 900})
        ctx.route("https://accounts.google.com/**", lambda r: r.fulfill(status=200, content_type="text/javascript", body=GSI))
        page = ctx.new_page()
        wrong = []
        page.on("console", lambda m: wrong.append(m.text) if m.type == "error" and "Content Security" in m.text else None)
        page.goto(link())
        expect(page.locator("#gbtn")).to_be_visible()
        assert not page.is_checked("#news")
        page.screenshot(path=f"{shots}/connect-1-{browser_name}.png")
        page.check("#news")
        page.evaluate("t => window.__gsi.callback({credential: t})", google_mock.id_token(email))
        expect(page.get_by_role("heading", name="Let Claude use your library?")).to_be_visible()
        expect(page.locator(".card")).to_contain_text(email)
        page.screenshot(path=f"{shots}/connect-2-{browser_name}.png")
        with ctx.expect_page() as opened:
            page.click("#go")
        page.wait_for_url("**/privacy**code=cac_**")                    # Claude's side is finished
        app = opened.value
        expect(app.locator("#connLine")).to_contain_text("Claude is connected", timeout=LOAD)
        expect(app.locator("#connImport")).to_be_visible()
        expect(app.locator("#welcome")).to_be_hidden()                          # no second sign-up
        expect(app.locator("#chkDrop")).to_be_visible()                         # Home as always
        expect(app.locator("#amWho")).to_have_text(email)
        expect(app.locator("#setupCard")).to_contain_text("Claude connected")
        assert "cct_" not in app.url
        app.screenshot(path=f"{shots}/connect-3-{browser_name}.png")
        app.click("#connImport")
        expect(app.locator("#importPanel")).to_be_visible()
        app.close()
        # connecting again, with a code: the browser is signed in already and stays so
        page.goto(link())
        page.fill("#email", email)
        page.get_by_role("button", name="Email me a code").click()
        page.fill("#code", re.search(r"your code is (\d{6})", page.content()).group(1))
        page.get_by_role("button", name="Continue").click()
        with ctx.expect_page() as opened:
            page.click("#go")
        expect(opened.value.locator("#connLine")).to_contain_text("Claude is connected", timeout=LOAD)
        assert not wrong, wrong
        ctx.close()
        # on a phone a second page could take the place of the sign-in: the button only allows
        ctx = b.new_context(**pw.devices["iPhone 13"])
        ctx.route("https://accounts.google.com/**", lambda r: r.fulfill(status=200, content_type="text/javascript", body=GSI))
        page = ctx.new_page()
        page.goto(link())
        expect(page.locator("#gbtn")).to_be_visible()
        page.screenshot(path=f"{shots}/connect-phone-{browser_name}.png")
        page.evaluate("t => window.__gsi.callback({credential: t})", google_mock.id_token(email))
        expect(page.locator("#go")).to_have_text("Allow")
        page.click("#go")
        page.wait_for_url("**/privacy**code=cac_**")
        assert len(ctx.pages) == 1
        b.close()


@pytest.mark.parametrize("browser_name", BROWSERS)
def test_an_open_access_paper_for_my_claim(browser_name, tmp_path):
    """The web app, with nothing in the library that says it: open-access papers are read (two rounds, paid once), the one
    used goes to the library and into the fixed copy. A sentence no paper supports says so, and isn't charged again."""
    from playwright.sync_api import expect, sync_playwright
    import docx
    import anthropic_mock
    import open_papers_mock
    from test_bridge_ai_e2e import sign_in as api_sign_in
    from test_sources import PAPER
    srv = anthropic_mock.start()
    anthropic_mock.SEEN.clear()
    email = f"open-{browser_name}-{int(time.time())}@example.com"
    api_sign_in(email)
    bib = tmp_path / "one.bib"
    bib.write_text("@article{topham2017, title={Sustainable decommissioning of an offshore wind farm}, author={Topham, Eva}, year={2017}}\n", encoding="utf-8")
    d = docx.Document()
    d.add_paragraph("Removing the export cables doubled the decommissioning cost of the largest farm [@topham2017]. "
                    "Zebras photograph quiet melodies underneath marble staircases [@topham2017].")
    doc = tmp_path / "open.docx"
    d.save(str(doc))
    try:
        with sync_playwright() as pw:
            b = getattr(pw, browser_name).launch()
            page = b.new_context(viewport={"width": 1280, "height": 900}).new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            seen = open_papers_mock.install(page, tmp_path)
            page.goto(f"{BASE}/app/?bridge={urllib.parse.quote(B.bc.BRIDGE)}")
            page.wait_for_selector("#webCover", state="detached", timeout=LOAD)
            skip_welcome(page)
            page.click('.side button.navb[data-tab="library"]')
            page.click("#openImport")
            page.click('[data-guide="imp-file"]')
            page.set_input_files("#importFile", str(bib))
            expect(page.locator("#gResult")).to_contain_text("1 added", timeout=60000)
            page.keyboard.press("Escape")
            assert page.evaluate("""async (text) => (await fetch('/api/clip/fulltext', {method: 'POST',
                headers: {'Content-Type': 'application/json', 'X-Key': 'topham2017'}, body: JSON.stringify({text})})).status""", PAPER) == 200
            page.click('.side button.navb[data-tab="home"]')
            page.set_input_files("#chkFile", str(doc))
            src = page.locator("#chkSrc .src")
            expect(src).to_have_count(2, timeout=120000)
            src.nth(0).locator("[data-check]").click()
            page.click("#ftAccessGo")
            page.fill("#siEmail", email)
            page.click("#siSend")
            expect(page.locator("#siStep2")).to_be_visible(timeout=30000)
            page.fill("#siCode", B.bc.start_sign_in(email)["dev_code"])
            page.click("#siVerify")
            expect(src.nth(0)).to_contain_text("Seems to contradict this", timeout=60000)  # 3 credits: 97 left
            src.nth(0).locator("[data-src-find]").click()
            found = src.nth(0).locator(".src-found")
            expect(found).to_contain_text("Porter & Wells 2022", timeout=90000)
            expect(found).to_contain_text("Open access, from the full text")
            assert len(seen["searches"]) == 4
            page.locator("#chkSrcPanel").screenshot(path=os.path.join(os.environ.get("CITRELLO_E2E_SHOTS") or str(tmp_path), f"web-open-{browser_name}.png"))
            found.locator("[data-use]:not([data-keep])").first.click()
            expect(src.nth(0).locator(".src-rep")).to_contain_text("Porter & Wells 2022", timeout=30000)

            src.nth(1).locator("[data-check]").click()                                   # 94 credits... and 8 for the find above: 86
            expect(src.nth(1)).to_contain_text("Doesn't clearly say this", timeout=60000)
            src.nth(1).locator("[data-src-find]").click()
            expect(src.nth(1).locator(".src-found")).to_contain_text("papers Claude read clearly says this", timeout=90000)
            asked = len(anthropic_mock.SEEN)
            src.nth(1).locator("[data-src-find]").click()                                # the same answer, not paid again
            expect(src.nth(1).locator(".src-found")).to_contain_text("papers Claude read clearly says this", timeout=20000)
            page.wait_for_timeout(1500)
            assert len(anthropic_mock.SEEN) == asked
            expect(page.locator("#srcAi")).to_contain_text("78 credits left")            # 100 - 3 - 8 - 3 - 8

            page.click("#chkFix")
            expect(page.locator("#chkFixPanel")).to_contain_text("1 better source.", timeout=60000)
            with page.expect_download() as dl:
                page.click("#chkFixed")
            fixed = "\n".join(p.text for p in docx.Document(dl.value.path()).paragraphs)
            assert "Porter" in fixed and "Costs of clearing an offshore site" in fixed
            assert not errors, errors
            b.close()
    finally:
        srv.stop()
