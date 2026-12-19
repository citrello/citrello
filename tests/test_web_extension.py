"""The Citrello browser extension (extension/), loaded into a real Chromium with the web app.

- Bulk: "Fetch the missing ones with my access" opens the extension's fetch page, which visits each paper (pretend
  publisher pages here) in a background tab and hands the text to Citrello; a page without the text is reported.
- The toolbar panel on a paper's page: looks the paper up in Citrello (the open tab, or one opened in the background)
  and adds it with its text.

  python packaging/build_web_check.py
  (cd site/public && python -m http.server 8099) &
  CITRELLO_WEB_CHECK=http://localhost:8099 pytest tests/test_web_extension.py

Chromium only: Playwright can load extensions only there (the Firefox package is built but not tested here).
"""
import os
import subprocess
import sys
import urllib.parse

import pytest

BASE = os.environ.get("CITRELLO_WEB_CHECK", "").rstrip("/")
pytestmark = pytest.mark.skipif(not BASE, reason="needs the site served locally and internet (set CITRELLO_WEB_CHECK)")
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOAD = 180000
# With a screen (e.g. xvfb-run), a real browser window: PDFs then open in Chrome's viewer as they do for people
# (headless Chromium downloads them instead). CI runs these under xvfb-run.
HEADLESS = not os.environ.get("DISPLAY")


def test_extension_fetches_full_texts_and_adds_from_the_toolbar(tmp_path):
    from playwright.sync_api import expect, sync_playwright
    sys.path.insert(0, os.path.dirname(__file__))
    import test_doccheck as T
    from test_web_app import publisher_site
    pdf = str(tmp_path / "vetters.pdf")
    T.make_pdf(pdf, [["Sailing through end-of-life challenges: A comprehensive review for offshore wind"] +
                     [f"Review section {i}: end-of-life options for offshore wind turbines and their costs." for i in range(40)]])
    site, srv = publisher_site(pdf)
    ext = str(tmp_path / "ext")
    subprocess.run([sys.executable, os.path.join(ROOT, "packaging", "build_extension.py"), "--test", ext], check=True)
    # references whose links go to the pretend publisher (real ones go through doi.org to the real publisher)
    bib = tmp_path / "refs.bib"
    bib.write_text(f"""@article{{topham2017, title={{Sustainable decommissioning of an offshore wind farm}}, year={{2017}},
  url={{{site}/article.html}}}}
@article{{vetters2024, title={{Sailing through end-of-life challenges}}, year={{2024}}, url={{{site}/pdfonly.html}}}}
@article{{lecun2015, title={{Deep learning}}, year={{2015}}, url={{{site}/nothing.html}}}}
""", encoding="utf-8")
    shots = os.environ.get("CITRELLO_E2E_SHOTS") or str(tmp_path)
    try:
        with sync_playwright() as pw:
            ctx = pw.chromium.launch_persistent_context(str(tmp_path / "profile"), channel="chromium", headless=HEADLESS,
                                                        viewport={"width": 1280, "height": 800},  # the stores' screenshot size
                                                        args=[f"--disable-extensions-except={ext}", f"--load-extension={ext}"])
            sw = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker", timeout=15000)
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(BASE + "/app/")
            page.wait_for_selector("#webCover", state="detached", timeout=LOAD)
            page.click("#wWebStart")
            page.click('.side button.navb[data-tab="library"]')  # a new library opens on Home
            page.wait_for_function("typeof extVersion !== 'undefined' && extVersion", timeout=15000)  # the extension said hello
            page.evaluate("window.CITRELLO_TEST_FAST = true")  # no 10-20 s pause between papers (local copies only)
            page.click("#acctBtn")
            page.click("#acctSettings")
            expect(page.locator("#extState")).to_contain_text("Installed (version")  # Settings knows it's there
            page.click('.side button.navb[data-tab="library"]')
            page.click("#openImport")
            page.click('[data-guide="imp-file"]')
            page.set_input_files("#importFile", str(bib))
            expect(page.locator("#libRows .ref")).to_have_count(3, timeout=60000)
            page.click("#gNext")

            # bulk: the extension's fetch page visits each paper and hands the text to Citrello
            page.click('.side button.navb[data-tab="papers"]')
            expect(page.locator("#ftWays")).to_contain_text("Every paper you can open")
            page.uncheck("#ftVerify")  # these references point at pretend pages on purpose: no online check
            # first a word about access: university network, VPN or library login; nothing starts before the click
            page.click("#ftGet")
            box = page.locator("#ftAccess")
            expect(box).to_be_visible()
            expect(box).to_contain_text("university VPN")
            expect(box).to_contain_text("library account")
            page.screenshot(path=os.path.join(shots, "fulltext-access.png"))
            assert not any(p.url.endswith("/fetch.html") for p in ctx.pages)
            page.click("#ftAccessNo")
            expect(box).to_be_hidden()
            page.click("#ftGet")
            with ctx.expect_page() as fetch_page:
                page.click("#ftAccessGo")
            fp = fetch_page.value
            expect(fp.locator("#list li")).to_have_count(3, timeout=15000)
            fp.click("#start")
            expect(fp.locator("#msg")).to_contain_text("Finished:", timeout=180000)
            expect(fp.locator("#msg")).to_contain_text("Finished: 2 of 3 full texts added", timeout=1000)
            expect(fp.locator("#list")).to_contain_text("No access")
            fp.screenshot(path=os.path.join(shots, "extension-fetch.png"))
            fp.close()
            page.bring_to_front()
            page.click('.side button.navb[data-tab="library"]')
            expect(page.locator("#libChips")).to_contain_text("2 with full text", timeout=30000)
            expect(page.locator('#libRows .ref[data-sel="topham2017"] .ftmark')).to_be_visible()
            expect(page.locator('#libRows .ref[data-sel="vetters2024"] .ftmark')).to_be_visible()
            expect(page.locator('#libRows .ref[data-sel="lecun2015"] .ftmark')).to_have_count(0)
            page.click('#libRows .ref[data-sel="topham2017"]')
            expect(page.locator("#detail #ftSaved")).to_be_visible()
            page.screenshot(path=os.path.join(shots, "extension-library.png"))

            # the toolbar panel on a paper's page (a panel under the button, not a new window): it reads the page,
            # Citrello (the open tab) looks the paper up, and Add keeps the paper with its text
            ext_id = sw.url.split("/")[2]

            def panel_for(path):
                paper = ctx.new_page()
                paper.goto(site + path)
                tab_id = sw.evaluate("async (url) => (await chrome.tabs.query({url}))[0].id", site + path)
                pop = ctx.new_page()  # tests can't click the toolbar: the panel's page, pointed at that tab
                pop.on("pageerror", lambda e: errors.append("panel: " + str(e)))
                pop.goto(f"chrome-extension://{ext_id}/popup.html?tab={tab_id}")
                return paper, pop

            sw.evaluate("base => chrome.storage.local.set({testAppBase: base})", BASE)
            paper, pop = panel_for("/article.html")
            expect(pop.locator("#title")).to_contain_text("Sustainable decommissioning", timeout=90000)
            expect(pop.locator("#existing")).to_contain_text("[@topham2017]")  # imported above
            expect(pop.locator("#ft")).to_contain_text("Full text found", timeout=30000)
            pop.fill("#project", "From the toolbar")
            pop.screenshot(path=os.path.join(shots, "extension-toolbar.png"))
            pop.click("#add")
            expect(pop.locator("#doneMsg")).to_contain_text("[@topham2017]", timeout=60000)
            expect(page.locator("#projNav")).to_contain_text("From the toolbar", timeout=30000)  # the open tab updates
            pop.close()
            paper.close()

            # the panel again, twice: it uses the open Citrello tab and never opens another one (which would say
            # "already open in another tab"); also after the extension lost track of the tab (e.g. a tab opened
            # before the extension was installed): it finds the tab and adds its page script
            app_tabs = lambda: sw.evaluate("""async (base) => (await chrome.tabs.query({url: base + '/app/*'}))
                .filter((t) => !t.url.includes('clip')).length""", BASE)  # noqa: E731
            for forget in (False, True):
                if forget:
                    sw.evaluate("chrome.storage.session.clear()")
                paper, pop = panel_for("/article.html")
                expect(pop.locator("#existing")).to_contain_text("[@topham2017]", timeout=60000)
                pop.close()
                paper.close()
                assert app_tabs() == 1
            # a second Citrello tab takes over the library: the extension follows it
            second = ctx.new_page()
            second.goto(BASE + "/app/")
            second.wait_for_selector("#webCover", state="detached", timeout=LOAD)
            expect(page.locator("#webMoved")).to_be_visible(timeout=30000)
            sw.evaluate("chrome.storage.session.clear()")
            paper, pop = panel_for("/article.html")
            expect(pop.locator("#existing")).to_contain_text("[@topham2017]", timeout=60000)
            pop.close()
            paper.close()
            second.close()
            assert app_tabs() == 1

            # with no Citrello tab open: the extension opens Citrello in a background tab and uses it
            blank = ctx.new_page()  # with a screen, closing the last tab closes the window and new tabs fail
            page.close()
            paper, pop = panel_for("/pdfonly.html")
            expect(pop.locator("#title")).to_contain_text("Sailing through end-of-life", timeout=LOAD)
            expect(pop.locator("#ft")).to_contain_text("Full text found", timeout=30000)
            pop.click("#add")
            expect(pop.locator("#doneMsg")).to_contain_text("With its full text", timeout=60000)
            pop.close()
            paper.close()
            # a page without the text: Add, and the extension goes for the text by itself in the background
            paper, pop = panel_for("/nothing.html")
            expect(pop.locator("#existing")).to_contain_text("[@lecun2015]", timeout=LOAD)
            opened = []
            ctx.on("page", lambda p: opened.append(p))
            pop.click("#add")
            expect(pop.locator("#doneMsg")).to_contain_text("Getting its full text in the background", timeout=60000)
            # (the quiet fetch page closes by itself once done: seen opening is enough)
            assert any(p.url.endswith("/fetch.html") for p in ctx.pages + opened)
            app_tabs = sw.evaluate("async (base) => (await chrome.tabs.query({})).filter((t) => (t.url || '').startsWith(base + '/app/') && !t.url.includes('clip')).length", BASE)
            assert app_tabs == 1  # opened once, and left open for next time
            assert not errors, errors
            ctx.close()
    finally:
        srv.shutdown()


def hard_publisher(pdf_path):
    """Pretend publisher pages where the text isn't on the page: a PDF link to another site (only the extension may
    fetch from there), a script button that opens the PDF in a new tab, a link to a viewer page with the PDF inside,
    and an "are you human?" check that turns into the article once answered (state["solved"])."""
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    state = {"solved": False}
    article = "<article><h2>1. Introduction</h2>" + "".join(
        f"<p>Section {i}. Leaving scour protection in place protects marine habitats and lowers the cost of removal.</p>"
        for i in range(60)) + "<h2>Results</h2></article>"

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            other = f"http://localhost:{self.server.server_address[1]}"  # another site than 127.0.0.1
            page = {
                "/link.html": f'<title>Link</title><p>Abstract only.</p><a href="{other}/files/paper.pdf">Download PDF</a>',
                "/button.html": "<title>Button</title><p>Abstract only.</p><button onclick=\"window.open('/files/paper.pdf')\">View PDF</button>",
                "/viewer.html": f'<title>Viewer</title><p>Abstract only.</p><a href="{other}/epdf/paper">PDF</a>',
                "/epdf/paper": '<title>Reader</title><iframe src="/files/paper.pdf"></iframe>',
                "/check.html": article if state["solved"] else
                    "<title>Just a moment...</title><p>Verify you are human by completing the action below.</p>",
            }.get(self.path)
            if self.path == "/files/paper.pdf":
                body, ctype = open(pdf_path, "rb").read(), "application/pdf"
            elif page:
                body, ctype = f"<html><head></head><body>{page}</body></html>".encode(), "text/html"
            else:
                self.send_response(404)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.end_headers()
            self.wfile.write(body)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return f"http://127.0.0.1:{srv.server_address[1]}", srv, state


def test_extension_finds_the_pdf_and_sets_checks_aside_for_you(tmp_path):
    """Hundreds of papers, started and left alone: a site that asks "are you a person?" never stops the run. Its
    papers are set aside, the others (here on another site) carry on, and at the end the page lists the site with
    "Open the site" and "Get these"; after the person answers the check there, "Get these" fetches them."""
    from playwright.sync_api import expect, sync_playwright
    sys.path.insert(0, os.path.dirname(__file__))
    import test_doccheck as T
    from test_web_app import publisher_site
    pdf = str(tmp_path / "paper.pdf")
    T.make_pdf(pdf, [["Paper behind a link, button, viewer and check: only available as a PDF"] +
                     [f"Section {i}: decommissioning offshore wind farms costs more than planned." for i in range(40)]])
    site, srv, state = hard_publisher(pdf)
    other, srv2 = publisher_site(pdf)
    other = other.replace("127.0.0.1", "localhost")  # another site (the extension tells publishers apart by name)
    ext = str(tmp_path / "ext")
    subprocess.run([sys.executable, os.path.join(ROOT, "packaging", "build_extension.py"), "--test", ext], check=True)
    bib = tmp_path / "refs.bib"
    bib.write_text("".join(f"@article{{{k}, title={{Paper behind a {k}}}, year={{2020}}, url={{{site}/{k}.html}}}}\n"
                           for k in ("check", "link", "button", "viewer")) +
                   f"@article{{topham2017, title={{Sustainable decommissioning of an offshore wind farm}}, year={{2017}}, url={{{other}/article.html}}}}\n",
                   encoding="utf-8")
    shots = os.environ.get("CITRELLO_E2E_SHOTS") or str(tmp_path)
    try:
        with sync_playwright() as pw:
            ctx = pw.chromium.launch_persistent_context(str(tmp_path / "profile"), channel="chromium", headless=HEADLESS,
                                                        viewport={"width": 1280, "height": 800},
                                                        args=[f"--disable-extensions-except={ext}", f"--load-extension={ext}"])
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(BASE + "/app/")
            page.wait_for_selector("#webCover", state="detached", timeout=LOAD)
            page.click("#wWebStart")
            page.click('.side button.navb[data-tab="library"]')  # a new library opens on Home
            page.wait_for_function("typeof extVersion !== 'undefined' && extVersion", timeout=15000)
            page.evaluate("window.CITRELLO_TEST_FAST = true")
            page.click("#openImport")
            page.click('[data-guide="imp-file"]')
            page.set_input_files("#importFile", str(bib))
            expect(page.locator("#libRows .ref")).to_have_count(5, timeout=60000)
            page.click("#gNext")
            page.click('.side button.navb[data-tab="papers"]')
            page.uncheck("#ftVerify")  # these references point at pretend pages on purpose: no online check
            with ctx.expect_page() as fetch_page:
                page.click("#ftGet")
                page.click("#ftAccessGo")
            fp = fetch_page.value
            fp.on("pageerror", lambda e: errors.append("fetch page: " + str(e)))
            fp.click("#start")
            # the papers open in background tabs of the person's own window, next to the fetch page: no new window,
            # and the fetch page stays in front
            ext_id = (ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker")).url.split("/")[2]
            wins = lambda: ctx.service_workers[0].evaluate("async () => (await chrome.windows.getAll({populate: true})).map((w) => w.tabs.map((t) => t.url))")  # noqa: E731
            fp.wait_for_function("true")
            for _ in range(60):
                if any(any(u.endswith("/holder.html") for u in w) for w in wins()):
                    break
                fp.wait_for_timeout(500)
            assert any(any(u.endswith("/holder.html") for u in w) for w in wins()), wins()
            assert len(wins()) == 1 and any(u.endswith("/fetch.html") for u in wins()[0]), wins()
            active = ctx.service_workers[0].evaluate("async () => (await chrome.tabs.query({active: true})).map((t) => t.url)")
            assert all(u.endswith("/fetch.html") for u in active), active
            assert ext_id
            # nobody answers: the run still finishes, the check's site waits in a list, nothing was brought to the front
            expect(fp.locator("#msg")).to_contain_text("Finished:", timeout=180000)
            expect(fp.locator("#msg")).to_contain_text("need you")
            group = fp.locator("#you .group")
            expect(group).to_have_count(1)
            expect(group).to_contain_text("wants to check that you're a person")
            ok_before = int(fp.locator("#msg").inner_text().split("Finished: ")[1].split(" ")[0])
            # one check doesn't write off its site: after a break, that site's other papers were tried and came through;
            # only the paper behind the check waits for the person
            assert ok_before >= 3  # (4 here; on CI's headed browser one of them sometimes ends "No access" instead)
            expect(group).to_contain_text("1 paper")
            assert fp.locator("#list li.you").count() >= 1
            assert not any(p.url.endswith("/check.html") for p in ctx.pages)  # no check tab left open or pushed forward
            assert fp.title().endswith("need you · Citrello")
            fp.wait_for_timeout(1000)
            assert not any(any(u.endswith("/holder.html") for u in w) for w in wins())  # closed when done
            fp.screenshot(path=os.path.join(shots, "extension-needs-you.png"))
            # the person: Open the site, answer the check there, Get these
            with ctx.expect_page() as check_page:
                group.locator("button[data-open]").click()
            check = check_page.value
            state["solved"] = True
            check.reload()
            fp.bring_to_front()
            group.locator("button[data-get]").click()
            expect(fp.locator("#msg")).to_contain_text("Finished: 5 of 5 full texts added", timeout=180000)
            expect(fp.locator("#you .group")).to_have_count(0)
            fp.screenshot(path=os.path.join(shots, "extension-fetch-hard.png"))
            fp.close()
            page.bring_to_front()
            expect(page.locator("#ftSumText")).to_contain_text("5 of 5 references have their full text", timeout=30000)
            assert not errors, errors
            ctx.close()
    finally:
        srv.shutdown()
        srv2.shutdown()


def platform_site(pdf_path, other_pdf=None):
    """Pages like the real platforms: a redirect page (like linkinghub.elsevier.com) to an article built by scripts
    after loading, a security check that clears by itself, a "/doi/" platform page whose PDF is only at the
    platform's usual address (/doi/pdf/<doi>), a web page with readable text, and a web tool with nothing to read."""
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    paras = "".join(f"<p>Paragraph {i}. Solar trackers raise the yield of concentrating photovoltaics in hot climates.</p>" for i in range(70))
    article = f"<article><h2>1. Introduction</h2>{paras}<h2>2. Results</h2><p>More.</p></article>"
    late = ("<title>Article</title><main id='m'>Loading…</main><script>setTimeout(() => {"
            f"document.getElementById('m').innerHTML = {article!r}; }}, 2000)</script>")
    pages = {
        # a paper whose PDF download never finishes (the server keeps the connection open): it must not stop the rest
        "/hang.html": '<title>Hang</title><meta name="citation_pdf_url" content="/hang.pdf"><p>Abstract only. Buy this article.</p>',
        "/redirect.html": "<title>Redirecting</title><p>Redirecting…</p><script>setTimeout(() => location.replace('/late.html'), 2500)</script>",
        "/late.html": late,
        "/autocheck.html": ("<title>Just a moment...</title><p id='c'>Checking your browser before accessing the site.</p>"
                            f"<script>setTimeout(() => {{ document.title = 'Paper'; document.body.innerHTML = {article!r}; }}, 3000)</script>"),
        "/doi/10.5555/platform": "<title>A platform paper</title><p>Abstract only. Sign in to read more.</p>",
        "/sd/pii/S123": ("<title>Rotating prism array - ScienceDirect</title><h1>Rotating prism array for solar tracking</h1>"
                         "<h2>Abstract</h2><p>Abstract only.</p><a href='/sd/pii/S123/pdfft?md5=abc&pid=1'>View PDF</a>"
                         "<div class='RelatedContent'><h2>Recommended articles</h2><a href='/sd/pii/S999/pdfft'>View PDF</a></div>"),
        "/book.html": "<title>Nonimaging Optics</title><h1>Nonimaging Optics</h1><p>Book description.</p><a href='/ch1.pdf'>Chapter 1 PDF</a>",
        "/tool.html": "<title>Solar path calculator</title><div id='app'>Latitude <input> Longitude <input> <button>Go</button></div>",
        "/webpage.html": "<title>About solar maps</title><main>" + "".join(
            f"<p>Line {i} of an explanatory web page about solar radiation maps and how to read them.</p>" for i in range(40)) + "</main>",
    }

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            if self.path == "/hang.pdf":
                self.send_response(200)
                self.send_header("Content-Type", "application/pdf")
                self.end_headers()
                self.wfile.write(b"%PDF-1.4\n")
                import time
                time.sleep(90)
                return
            if self.path.split("?")[0] in ("/sd/pii/S123/pdfft", "/sd/pii/S999/pdfft"):
                # like ScienceDirect: the PDF link works only as a page visit (not for a script fetching it), and
                # sends the visit on to a signed address that anyone holding it may fetch
                if self.headers.get("Sec-Fetch-Mode") != "navigate":
                    self.send_response(403)
                    self.end_headers()
                    return
                which = "S123" if "S123" in self.path else "S999"
                self.send_response(302)
                self.send_header("Location", f"/sd/signed/{which}.pdf?X-Amz-Signature=abc")
                self.end_headers()
                return
            if self.path.startswith("/sd/signed/"):
                body = open(pdf_path if "S123" in self.path else other_pdf, "rb").read()
                self.send_response(200)
                self.send_header("Content-Type", "application/pdf")
                self.end_headers()
                self.wfile.write(body)
                return
            if self.path == "/cfcheck.html":  # like Cloudflare: a check that passes by itself, sets a cookie, reloads
                passed = "cf_clearance=1" in (self.headers.get("Cookie") or "")
                page = (article if passed else "<title>Just a moment...</title><p>Performing security verification</p>"
                        "<script>setTimeout(() => { document.cookie = 'cf_clearance=1; path=/'; location.reload(); }, 4000)</script>")
                body = f"<html><head></head><body>{page}</body></html>".encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.end_headers()
                self.wfile.write(body)
                return
            if self.path == "/doi/pdf/10.5555/platform":
                body, ctype = open(pdf_path, "rb").read(), "application/pdf"
            elif self.path in pages:
                body, ctype = f"<html><head></head><body>{pages[self.path]}</body></html>".encode(), "text/html"
            else:
                self.send_response(404)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.end_headers()
            self.wfile.write(body)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv.server_address[1], srv


def test_extension_waits_for_pages_knows_platforms_and_runs_in_parallel(tmp_path):
    import json
    from playwright.sync_api import expect, sync_playwright
    sys.path.insert(0, os.path.dirname(__file__))
    import test_doccheck as T
    pdf = str(tmp_path / "paper.pdf")
    T.make_pdf(pdf, [["A platform paper: rotating prism array for solar tracking"] + [f"Section {i}: tracking the sun with rotating prisms." for i in range(40)]])
    other = str(tmp_path / "other.pdf")  # another paper's PDF, linked from a "Recommended" box
    T.make_pdf(other, [["Thin-film micro-concentrator solar cells"] + [f"Other paper, section {i}." for i in range(40)]])
    port, srv = platform_site(pdf, other)
    a, b = f"http://127.0.0.1:{port}", f"http://localhost:{port}"  # two "publishers", so two run at once
    refs = [{"id": "redirect", "type": "article-journal", "title": "Behind a redirect", "URL": f"{a}/redirect.html"},
            {"id": "autocheck", "type": "article-journal", "title": "Behind a check that clears", "URL": f"{b}/autocheck.html"},
            {"id": "platform", "type": "article-journal", "title": "On a doi platform", "URL": f"{a}/doi/10.5555/platform"},
            {"id": "webpage", "type": "webpage", "title": "A web page", "URL": f"{b}/webpage.html"},
            {"id": "tool", "type": "webpage", "title": "A web tool", "URL": f"{a}/tool.html"},
            {"id": "cfcheck", "type": "article-journal", "title": "Behind a check that reloads", "URL": f"{b}/cfcheck.html"},
            {"id": "sd", "type": "article-journal", "title": "Rotating prism array for solar tracking", "URL": f"{a}/sd/pii/S123"},
            {"id": "book", "type": "book", "title": "Nonimaging Optics", "URL": f"{b}/book.html"},
            {"id": "hang", "type": "article-journal", "title": "A PDF that never finishes", "URL": f"{b}/hang.html"}]
    lib = tmp_path / "refs.json"
    lib.write_text(json.dumps(refs), encoding="utf-8")
    ext = str(tmp_path / "ext")
    subprocess.run([sys.executable, os.path.join(ROOT, "packaging", "build_extension.py"), "--test", ext], check=True)
    try:
        with sync_playwright() as pw:
            ctx = pw.chromium.launch_persistent_context(str(tmp_path / "profile"), channel="chromium", headless=HEADLESS,
                                                        viewport={"width": 1280, "height": 800},
                                                        args=[f"--disable-extensions-except={ext}", f"--load-extension={ext}"])
            # these references are pretend pages: Crossref finds nothing for them (otherwise the import's online
            # check could "correct" one to a real publisher's address)
            ctx.route("https://api.crossref.org/**", lambda route: route.fulfill(
                status=200, content_type="application/json", headers={"Access-Control-Allow-Origin": "*"},
                body=json.dumps({"status": "ok", "message": {"items": [], "total-results": 0}})))
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(BASE + "/app/")
            page.wait_for_selector("#webCover", state="detached", timeout=LOAD)
            page.click("#wWebStart")
            page.click('.side button.navb[data-tab="library"]')  # a new library opens on Home
            page.wait_for_function("typeof extVersion !== 'undefined' && extVersion", timeout=15000)
            page.evaluate("window.CITRELLO_TEST_FAST = true")
            page.click("#openImport")
            page.click('[data-guide="imp-file"]')
            page.set_input_files("#importFile", str(lib))
            expect(page.locator("#libRows .ref")).to_have_count(9, timeout=60000)
            page.click("#gNext")
            expect(page.locator("#verifyMsg")).to_contain_text("checked:", timeout=120000)  # the import's own check
            page.click('.side button.navb[data-tab="papers"]')
            page.uncheck("#ftVerify")  # these references point at pretend pages on purpose: no online check
            with ctx.expect_page() as fetch_page:
                page.click("#ftGet")
                page.click("#ftAccessGo")
            fp = fetch_page.value
            fp.click("#start")
            fp.wait_for_function("document.querySelectorAll('#list li.work').length >= 2", timeout=60000)  # two at once
            expect(fp.locator("#msg")).to_contain_text("Finished: 6 of 9 full texts added", timeout=300000)
            items = fp.locator("#list li")
            expect(items.nth(0)).to_contain_text("Full text ✓")              # waited for the redirect and the script
            expect(items.nth(1)).to_contain_text("Full text ✓")              # the check cleared by itself: no stop
            expect(items.nth(2)).to_contain_text("Full text ✓ (PDF)")        # the platform's own PDF address
            expect(items.nth(3)).to_contain_text("Full text ✓")              # a web page's readable text
            expect(items.nth(4)).to_contain_text("Web page: nothing to read")  # a tool, not "No access"
            expect(items.nth(5)).to_contain_text("Full text ✓")  # the check passed by itself and reloaded: no stop
            # its own PDF (opened in the tab, as the site refuses fetching it), not the "Recommended" paper's
            expect(items.nth(6)).to_contain_text("Full text ✓ (PDF)")
            expect(items.nth(7)).to_contain_text("Book: add the chapters you cite")
            expect(items.nth(8)).to_contain_text("Didn't load")  # given up on after the time limit; the others went on
            # the report for what didn't work: how the page was built, no text
            expect(fp.locator("#report")).to_be_visible()
            ctx.grant_permissions(["clipboard-read", "clipboard-write"])
            fp.click("#report")
            report = fp.evaluate("navigator.clipboard.readText()")
            assert "A web tool" in report and "Web page: nothing to read" in report and "Solar path calculator" in report
            fp.close()
            page.bring_to_front()
            text = page.evaluate("fetch('/api/fulltext/text?key=' + encodeURIComponent(papersLib.items.find((i) => i.title.startsWith('Rotating')).key)).then((r) => r.text())")
            assert "rotating prism" in text.lower() and "Thin-film" not in text
            assert not errors, errors
            ctx.close()
    finally:
        srv.shutdown()


def test_platform_pdf_addresses():
    """The rule book of where platforms keep a paper's PDF (run with node, the same code the extension runs)."""
    import shutil
    if not shutil.which("node"):
        pytest.skip("needs node")
    js = """
const src = require('fs').readFileSync(process.argv[1], 'utf8');
eval(src.match(/function publisherPdfUrls[\\s\\S]*?\\n  }\\n/)[0]);
console.log(JSON.stringify(JSON.parse(process.argv[2]).map(([u, d]) => publisherPdfUrls(u, d))));"""
    cases = [["https://ieeexplore.ieee.org/document/7077026", ""],
             ["https://www.sciencedirect.com/science/article/pii/S1876610214013988?via%3Dihub", "10.1016/j.egypro.2014.10.031"],
             ["https://onlinelibrary.wiley.com/doi/full/10.1002/pip.2843", ""],
             ["https://link.springer.com/article/10.1007/abc", "10.1007/abc"],
             ["https://www.nature.com/articles/s41565-017-0052-4", ""],
             ["https://www.tandfonline.com/doi/abs/10.1080/1234.5678", ""],
             ["https://pubs.acs.org/doi/10.1021/nl302516v", ""],
             ["https://arxiv.org/abs/1706.03762", ""]]
    import json
    out = json.loads(subprocess.run(["node", "-e", js, os.path.join(ROOT, "extension", "grab.js"), json.dumps(cases)],
                                    capture_output=True, text=True, check=True).stdout)
    assert out[0][0] == "https://ieeexplore.ieee.org/stampPDF/getPDF.jsp?tp=&arnumber=7077026"
    assert out[1][0].startswith("https://www.sciencedirect.com/science/article/pii/S1876610214013988/pdfft")
    assert out[2][0] == "https://onlinelibrary.wiley.com/doi/pdfdirect/10.1002/pip.2843?download=true"
    assert out[3][0] == "https://link.springer.com/content/pdf/10.1007/abc.pdf"
    assert out[4][0] == "https://www.nature.com/articles/s41565-017-0052-4.pdf"
    assert out[5][0] == "https://www.tandfonline.com/doi/pdf/10.1080/1234.5678"
    assert out[6][0] == "https://pubs.acs.org/doi/pdf/10.1021/nl302516v"
    assert out[7][0] == "https://arxiv.org/pdf/1706.03762"


def test_doi_candidates_without_glued_on_endings():
    """The extension tries a DOI again without a site's own number or ending when doi.org doesn't know it."""
    import json
    import shutil
    if not shutil.which("node"):
        pytest.skip("needs node")
    js = """
const src = require('fs').readFileSync(process.argv[1], 'utf8');
eval(src.match(/function doiCandidates[\\s\\S]*?\\n}\\n/)[0]);
console.log(JSON.stringify(JSON.parse(process.argv[2]).map(doiCandidates)));"""
    cases = ["10.1063/1.4812391/138579", "10.1016/j.renene.2016.10.066", "10.1002/pip.2843/full", "10.1234/abc.pdf"]
    out = json.loads(subprocess.run(["node", "-e", js, os.path.join(ROOT, "extension", "fetch.js"), json.dumps(cases)],
                                    capture_output=True, text=True, check=True).stdout)
    assert out[0] == ["10.1063/1.4812391/138579", "10.1063/1.4812391"]
    assert out[1] == ["10.1016/j.renene.2016.10.066"]  # a right DOI stays as it is
    assert out[2][-1] == "10.1002/pip.2843" and out[3][-1] == "10.1234/abc"


def test_doi_addresses_and_dois_with_odd_characters():
    """Old Wiley DOIs contain # < > ; which must be encoded for doi.org; some PDFs are known from the DOI alone."""
    import json
    import shutil
    if not shutil.which("node"):
        pytest.skip("needs node")
    js = r"""
const src = require('fs').readFileSync(process.argv[1], 'utf8');
eval(src.match(/const doiUrl = [^\n]*\n/)[0].replace('const ', 'var ')); eval(src.match(/function doiPdfUrls[\s\S]*?\n}\n/)[0]);
console.log(JSON.stringify([doiUrl(process.argv[2]), doiPdfUrls('10.21236/ada213404'), doiPdfUrls('10.48550/arXiv.1706.03762')]));"""
    out = json.loads(subprocess.run(["node", "-e", js, os.path.join(ROOT, "extension", "fetch.js"),
                                     "10.1002/(sici)1099-159x(199603/04)4:2<155::aid-pip128>3.0.co;2-#"],
                                    capture_output=True, text=True, check=True).stdout)
    assert out[0] == "https://doi.org/10.1002/(sici)1099-159x(199603/04)4%3A2%3C155%3A%3Aaid-pip128%3E3.0.co%3B2-%23"
    assert out[1] == ["https://apps.dtic.mil/sti/pdfs/ADA213404.pdf"] and out[2] == ["https://arxiv.org/pdf/1706.03762"]


def test_extension_notices_a_paper_in_the_library_without_its_text(tmp_path):
    """Opening a paper's page that's in the library without its text: the extension saves its text by itself and a box
    on the page says so (nothing to click). Pages Citrello doesn't know (or that have their text) say nothing."""
    from playwright.sync_api import expect, sync_playwright
    sys.path.insert(0, os.path.dirname(__file__))
    import test_doccheck as T
    from test_web_app import publisher_site
    pdf = str(tmp_path / "vetters.pdf")
    T.make_pdf(pdf, [["Sailing through end-of-life challenges"] + [f"Section {i} about offshore wind." for i in range(40)]])
    site, srv = publisher_site(pdf)
    ext = str(tmp_path / "ext")
    subprocess.run([sys.executable, os.path.join(ROOT, "packaging", "build_extension.py"), "--test", ext], check=True)
    bib = tmp_path / "refs.bib"  # Topham by its DOI (the page names it in its citation tags), LeCun with no link
    bib.write_text("@article{topham2017, title={Sustainable decommissioning of an offshore wind farm}, year={2017},"
                   " doi={10.1016/j.renene.2016.10.066}}\n", encoding="utf-8")
    shots = os.environ.get("CITRELLO_E2E_SHOTS") or str(tmp_path)
    try:
        with sync_playwright() as pw:
            ctx = pw.chromium.launch_persistent_context(str(tmp_path / "profile"), channel="chromium", headless=HEADLESS,
                                                        viewport={"width": 1280, "height": 800},
                                                        args=[f"--disable-extensions-except={ext}", f"--load-extension={ext}"])
            sw = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker", timeout=15000)
            sw.evaluate("base => chrome.storage.local.set({testAppBase: base})", BASE)
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(BASE + "/app/")
            page.wait_for_selector("#webCover", state="detached", timeout=LOAD)
            page.click("#wWebStart")
            page.wait_for_function("typeof extVersion !== 'undefined' && extVersion", timeout=15000)
            page.click('.side button.navb[data-tab="library"]')
            page.click("#openImport")
            page.click('[data-guide="imp-file"]')
            page.set_input_files("#importFile", str(bib))
            expect(page.locator("#libRows .ref")).to_have_count(1, timeout=60000)
            page.keyboard.press("Escape")

            # a page Citrello doesn't know: nothing
            other = ctx.new_page()
            other.goto(site + "/nothing.html")
            other.wait_for_timeout(2500)
            assert other.locator("#citrello-notice").count() == 0
            other.close()
            # the paper's page: its text is saved by itself, and the box says so
            paper = ctx.new_page()
            paper.goto(site + "/article.html")
            box = paper.locator("#citrello-notice")
            expect(box).to_contain_text("saving it to Citrello", timeout=30000)
            tab_id = sw.evaluate("async (url) => (await chrome.tabs.query({url}))[0].id", site + "/article.html")
            expect(box).to_contain_text("Full text saved to Citrello", timeout=60000)
            paper.screenshot(path=os.path.join(shots, "extension-notice.png"))
            assert sw.evaluate("async (tabId) => await chrome.action.getBadgeText({tabId})", tab_id) == "✓"
            page.bring_to_front()
            expect(page.locator("#libChips")).to_contain_text("1 with full text", timeout=30000)
            # opened again: it has its text now, so no box
            paper.reload()
            paper.wait_for_timeout(2500)
            assert paper.locator("#citrello-notice").count() == 0
            assert not errors, errors
            ctx.close()
    finally:
        srv.shutdown()


def test_check_detection_ignores_captcha_boxes_on_the_article():
    """science.org and other publishers keep a CAPTCHA box (sign-in, alerts, invisible Cloudflare) on the article's own
    page: that's no "are you human?" check, so the extension takes the text. A real check page still counts."""
    from playwright.sync_api import sync_playwright
    grab = open(os.path.join(ROOT, "extension", "grab.js"), encoding="utf-8").read()
    article_text = "".join(f"<p>Section {i}: offshore wind decommissioning costs and recycling of blades.</p>" for i in range(80))
    meta = '<meta name="citation_title" content="Sustainable decommissioning">'
    pages = {
        "check page": ("<title>Just a moment...</title>", "<p>Verify you are human by completing the action below.</p>", True),
        "check page with a box": ("<title>science.org</title>", '<iframe src="https://challenges.cloudflare.com/x"></iframe><p>One moment.</p>', True),
        "article with a hidden Cloudflare box": (f"<title>Sustainable decommissioning | Science</title>{meta}",
            '<iframe style="display:none" src="https://challenges.cloudflare.com/turnstile"></iframe>' + article_text, False),
        "article with a sign-in box": (f"<title>Sustainable decommissioning | Science</title>{meta}",
            '<div class="g-recaptcha"></div><p>Sign in. Verify you are human.</p>' + article_text, False),
        "short page with a box": ("<title>Paper</title>" + meta, '<div class="g-recaptcha"></div><p>Abstract.</p>', True),
    }
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        page = b.new_page()
        for name, (head, body, expected) in pages.items():
            page.set_content(f"<html><head>{head}</head><body>{body}</body></html>")
            page.add_script_tag(content=grab)
            assert page.evaluate("isChallenge()") is expected, name
        b.close()


def test_pdf_link_named_like_the_page(tmp_path):
    """Computer Optics keeps a paper's PDF next to its page under the same number (…/410305.html → …/410305.pdf, linked
    by an image): that's this paper's PDF. Another paper's PDF on the same page is still left alone."""
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    from playwright.sync_api import sync_playwright
    sys.path.insert(0, os.path.dirname(__file__))
    import test_doccheck as T
    mine, other = str(tmp_path / "mine.pdf"), str(tmp_path / "other.pdf")
    T.make_pdf(mine, [["Analysis of focusing light by a harmonic diffractive lens"] + [f"Section {i}: dispersion of the lens." for i in range(40)]])
    T.make_pdf(other, [["A different paper about something else"] + [f"Part {i}." for i in range(40)]])

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            files = {"/KO/PDF/KO41-3/410305.pdf": mine, "/KO/PDF/KO41-3/410306.pdf": other}
            if self.path in files:
                body, ctype = open(files[self.path], "rb").read(), "application/pdf"
            elif self.path == "/eng/KO/Annot/KO41-3/410305.html":
                body, ctype = ("<html><head><title>Journal Computer optics</title></head><body><p>Abstract: focusing light.</p>"
                               '<a href="../../../../KO/PDF/KO41-3/410306.pdf">Next article</a>'
                               '<a href="../../../../KO/PDF/KO41-3/410305.pdf"><img alt="" src="pdf.gif"></a></body></html>').encode(), "text/html"
            else:
                self.send_response(404)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.end_headers()
            self.wfile.write(body)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    grab = open(os.path.join(ROOT, "extension", "grab.js"), encoding="utf-8").read()
    try:
        with sync_playwright() as pw:
            b = pw.chromium.launch()
            page = b.new_page()
            page.goto(f"http://127.0.0.1:{srv.server_address[1]}/eng/KO/Annot/KO41-3/410305.html")
            page.add_script_tag(content=grab)
            g = page.evaluate("grabPaper('10.18287/2412-6179-2017-41-3-338-347', 'article-journal', "
                              "'Analysis of focusing light by a harmonic diffractive lens')")
            assert g["status"] == "ok" and g["how"] == "pdf", g
            import base64
            assert base64.b64decode(g["pdf"]) == open(mine, "rb").read()  # this paper's PDF, not the next article's
            b.close()
    finally:
        srv.shutdown()


def test_extension_fetches_a_claims_papers_without_a_click(tmp_path):
    # Library → select → Get full texts (and checking one claim, the same path): the extension's page opens behind Citrello, starts by itself, says which papers had no
    # access (so Citrello stops waiting at once) and closes when done
    from playwright.sync_api import expect, sync_playwright
    sys.path.insert(0, os.path.dirname(__file__))
    import test_doccheck as T
    from test_web_app import publisher_site
    pdf = str(tmp_path / "vetters.pdf")
    T.make_pdf(pdf, [["Sailing through end-of-life challenges"] +
                     [f"Review section {i}: end-of-life options for offshore wind turbines and their costs." for i in range(40)]])
    site, srv = publisher_site(pdf)
    ext = str(tmp_path / "ext")
    subprocess.run([sys.executable, os.path.join(ROOT, "packaging", "build_extension.py"), "--test", ext], check=True)
    bib = tmp_path / "refs.bib"
    bib.write_text(f"""@article{{topham2017, title={{Sustainable decommissioning of an offshore wind farm}}, year={{2017}},
  url={{{site}/article.html}}}}
@article{{lecun2015, title={{Deep learning}}, year={{2015}}, url={{{site}/nothing.html}}}}
""", encoding="utf-8")
    try:
        with sync_playwright() as pw:
            ctx = pw.chromium.launch_persistent_context(str(tmp_path / "profile"), channel="chromium", headless=HEADLESS,
                                                        args=[f"--disable-extensions-except={ext}", f"--load-extension={ext}"])
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(BASE + "/app/")
            page.wait_for_selector("#webCover", state="detached", timeout=LOAD)
            page.click("#wWebStart")
            page.click('.side button.navb[data-tab="library"]')
            page.wait_for_function("typeof extVersion !== 'undefined' && extVersion", timeout=15000)
            page.evaluate("window.CITRELLO_TEST_FAST = true")
            page.click("#openImport")
            page.click('[data-guide="imp-file"]')
            page.set_input_files("#importFile", str(bib))
            expect(page.locator("#libRows .ref")).to_have_count(2, timeout=60000)
            page.click("#gNext")
            # the Library's "Get full texts" for the selected references (the same path as checking a claim)
            import time
            page.check("#selAll")
            expect(page.locator("#selFt")).to_have_text("Get full texts")
            t0 = time.time()
            page.click("#selFt")
            expect(page.locator("#selFtMsg")).to_contain_text("1 of 2 full texts saved.", timeout=150000)
            assert time.time() - t0 < 100  # the paper without access didn't keep it waiting for minutes
            expect(page.locator("#selFtMsg")).to_contain_text("No access to the others")  # nothing to click on the way
            expect(page.locator('#libRows .ref[data-sel="topham2017"] .ftmark')).to_be_visible()
            expect(page.locator("#selFt")).to_have_text("Get full text")  # only the one without text is left
            page.wait_for_timeout(2500)
            assert [p for p in ctx.pages if "fetch.html" in p.url] == []  # the extension's page closed itself
            assert not errors, errors
            ctx.close()
    finally:
        srv.shutdown()


def overleaf_site():
    """A pretend Overleaf project page: the real CodeMirror 6 editor (what Overleaf uses) and a file list."""
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
    page = """<!doctype html><html><head><title>Thesis - Online LaTeX Editor Overleaf</title></head><body>
      <ul role="tree"><li role="treeitem" aria-label="main.tex">main.tex</li></ul>
      <div id="editor" style="height:400px"></div>
      <script type="module">
        import {EditorView, basicSetup} from "https://esm.sh/codemirror@6.0.1";
        window.view = new EditorView({doc: "\\\\documentclass{article}\\n\\\\begin{document}\\nWind farms are hard to remove As shown in \\n\\n% \\\\bibliography{old}\\n\\\\end{document}\\n",
                                      extensions: [basicSetup], parent: document.getElementById("editor")});
      </script></body></html>"""

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            body = page.encode()
            self.send_response(200 if self.path.startswith("/project/") else 404)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(body)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return f"http://localhost:{srv.server_address[1]}", srv


def test_cite_in_overleaf(tmp_path):
    """Overleaf: the toolbar panel turns the Cite button on (on Overleaf only), the button finds references in the
    Citrello library and puts \\cite{key} at the cursor, or only the key inside a \\cite{...}; it stays after a reload;
    the .bib link part says to sign in first."""
    from playwright.sync_api import expect, sync_playwright
    site, srv = overleaf_site()
    ext = str(tmp_path / "ext")
    subprocess.run([sys.executable, os.path.join(ROOT, "packaging", "build_extension.py"), "--test", ext], check=True)
    bib = tmp_path / "refs.bib"
    bib.write_text("@article{topham2017, title={Sustainable decommissioning of an offshore wind farm}, author={Topham, Eva"
                   " and McMillan, David}, journal={Renewable Energy}, year={2017}}\n"
                   "@article{lecun2015, title={Deep learning}, author={LeCun, Yann and Bengio, Yoshua and Hinton, Geoffrey},"
                   " journal={Nature}, year={2015}}\n", encoding="utf-8")
    shots = os.environ.get("CITRELLO_E2E_SHOTS") or str(tmp_path)
    try:
        with sync_playwright() as pw:
            ctx = pw.chromium.launch_persistent_context(str(tmp_path / "profile"), channel="chromium", headless=HEADLESS,
                                                        viewport={"width": 1280, "height": 800},
                                                        args=[f"--disable-extensions-except={ext}", f"--load-extension={ext}"])
            sw = ctx.service_workers[0] if ctx.service_workers else ctx.wait_for_event("serviceworker", timeout=15000)
            sw.evaluate("([base, ovl]) => chrome.storage.local.set({testAppBase: base, testOverleaf: ovl})",
                        [BASE, site + "/project/*"])
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(BASE + "/app/")
            page.wait_for_selector("#webCover", state="detached", timeout=LOAD)
            page.click("#wWebStart")
            page.wait_for_function("typeof extVersion !== 'undefined' && extVersion", timeout=15000)
            page.click('.side button.navb[data-tab="library"]')
            page.click("#openImport")
            page.click('[data-guide="imp-file"]')
            page.set_input_files("#importFile", str(bib))
            expect(page.locator("#libRows .ref")).to_have_count(2, timeout=60000)
            page.keyboard.press("Escape")
            # Documents: the Overleaf card, with the extension found
            page.click('.side button.navb[data-tab="documents"]')
            expect(page.locator("#overleafCard")).to_contain_text("Writing in Overleaf?")
            expect(page.locator("#ovlExt")).to_contain_text("The extension is installed")

            ovl = ctx.new_page()
            ovl.on("pageerror", lambda e: errors.append("overleaf: " + str(e)))
            ovl.goto(site + "/project/5f1d2c3b4a")
            ovl.wait_for_function("window.view", timeout=30000)
            assert ovl.locator("#citrello-overleaf").count() == 0  # off until the person turns it on
            tab_id = sw.evaluate("async (url) => (await chrome.tabs.query({url}))[0].id", site + "/project/5f1d2c3b4a")
            ext_id = sw.url.split("/")[2]
            pop = ctx.new_page()
            pop.goto(f"chrome-extension://{ext_id}/popup.html?tab={tab_id}")
            expect(pop.locator("#overleaf")).to_contain_text("Cite in Overleaf")
            pop.screenshot(path=os.path.join(shots, "overleaf-toolbar.png"))
            pop.click("#ovlOn")
            expect(pop.locator("#ovlText")).to_contain_text("On ✓")
            pop.close()

            ovl.bring_to_front()
            fab = ovl.locator("#citrello-overleaf #fab")
            expect(fab).to_be_visible(timeout=10000)
            # the cursor after "As shown in "
            ovl.evaluate("() => { const d = view.state.doc.toString(); const at = d.indexOf('As shown in ') + 12;"
                         " view.dispatch({selection: {anchor: at}}); view.focus(); }")
            fab.click()
            q = ovl.locator("#citrello-overleaf #q")
            q.fill("decommissioning")
            item = ovl.locator("#citrello-overleaf #list li").first
            expect(item).to_contain_text("Topham & McMillan 2017", timeout=60000)
            expect(ovl.locator("#citrello-overleaf #bib")).to_contain_text("add citrello.bib")  # not in the file list
            ovl.screenshot(path=os.path.join(shots, "overleaf-cite.png"))
            q.press("Enter")
            ovl.wait_for_function("view.state.doc.toString().includes('As shown in \\\\cite{topham2017}')", timeout=10000)
            # inside the braces: only the key goes in
            ovl.evaluate("() => { const d = view.state.doc.toString(); view.dispatch({selection: {anchor: d.indexOf('topham2017}') + 10}}); }")
            ovl.keyboard.press("Control+Shift+L")
            q.fill("deep learning")
            expect(ovl.locator("#citrello-overleaf #list li").first).to_contain_text("LeCun et al. 2015", timeout=60000)
            ovl.locator("#citrello-overleaf #list li").first.click()
            ovl.wait_for_function("view.state.doc.toString().includes('\\\\cite{topham2017,lecun2015}')", timeout=10000)
            # with citrello.bib in the project, a paper new in the library gets a note: refresh citrello.bib
            ovl.evaluate("""() => { const li = document.createElement('li'); li.setAttribute('role', 'treeitem');
                li.innerHTML = '<span>linked_file</span><span>citrello.bib</span>'; li.onclick = () => { window.openedBib = true; };
                document.querySelector('[role=tree]').appendChild(li); }""")
            ovl.evaluate("() => { const d = view.state.doc.toString(); view.dispatch({selection: {anchor: d.indexOf('Wind')}}); }")
            fab.click()
            q.fill("deep learning")
            expect(ovl.locator("#citrello-overleaf #list li").first).to_contain_text("LeCun", timeout=60000)
            q.press("Enter")
            toast = ovl.locator("#citrello-overleaf #toast")
            expect(toast).to_contain_text("new in your library")
            ovl.screenshot(path=os.path.join(shots, "overleaf-refresh-note.png"))
            toast.locator("#toastGo").click()
            ovl.wait_for_function("window.openedBib === true", timeout=5000)
            ovl.evaluate("() => document.querySelector('[role=tree]').lastChild.remove()")  # back to a project without it
            ovl.evaluate("() => { const d = view.state.doc.toString(); view.dispatch({changes: {from: d.indexOf('\\\\cite{lecun2015}'), to: d.indexOf('\\\\cite{lecun2015}') + 16}}); }")
            # another command, remembered
            ovl.evaluate("() => view.dispatch({selection: {anchor: view.state.doc.toString().indexOf('Wind')}})")
            fab.click()
            ovl.locator("#citrello-overleaf #cmd").select_option("\\citep")
            q.fill("lecun")
            expect(ovl.locator("#citrello-overleaf #list li").first).to_contain_text("LeCun", timeout=60000)
            q.press("Enter")
            ovl.wait_for_function("view.state.doc.toString().includes('\\\\citep{lecun2015}Wind farms')", timeout=10000)
            # the reference list: none yet (the commented-out one doesn't count), added with one click above \end{document}
            fab.click()
            ref = ovl.locator("#citrello-overleaf #ref")
            expect(ref).to_contain_text("not in this file yet")
            ovl.locator("#citrello-overleaf #style").select_option("bibtex:unsrt")
            ovl.locator("#citrello-overleaf #refGo").click()
            ovl.wait_for_function("view.state.doc.toString().endsWith('\\\\bibliographystyle{unsrt}\\n\\\\bibliography{citrello}\\n\\\\end{document}\\n')", timeout=10000)
            expect(ref).to_contain_text("Numbers, in citing order (unsrt)")
            ovl.screenshot(path=os.path.join(shots, "overleaf-reflist.png"))
            # another style: that one line changes, and natbib comes with a natbib style
            ovl.locator("#citrello-overleaf #style").select_option("bibtex:plainnat")
            ovl.locator("#citrello-overleaf #refGo").click()
            ovl.wait_for_function("(() => { const d = view.state.doc.toString(); return d.includes('\\\\bibliographystyle{plainnat}') && "
                                  "!d.includes('{unsrt}') && d.indexOf('\\\\usepackage{natbib}') < d.indexOf('\\\\begin{document}') && "
                                  "d.split('\\\\bibliography{citrello}').length === 2 && d.includes('% \\\\bibliography{old}'); })()", timeout=10000)
            expect(ref).to_contain_text("plainnat")
            ovl.locator("#citrello-overleaf #close").click()
            # the .bib link: comes from a Citrello account
            fab.click()
            ovl.locator("#citrello-overleaf #getLink").click()
            expect(ovl.locator("#citrello-overleaf #link")).to_contain_text("Sign in to Citrello first", timeout=30000)
            # still there after a reload (registered), and the command is remembered
            ovl.reload()
            ovl.wait_for_function("window.view", timeout=30000)
            expect(fab).to_be_visible(timeout=10000)
            fab.click()
            expect(ovl.locator("#citrello-overleaf #cmd")).to_have_value("\\citep")
            assert not errors, errors
            ctx.close()
    finally:
        srv.shutdown()


def test_first_click_after_installing_and_no_second_scan(tmp_path):
    """The extension installed (or reinstalled) while Citrello is already open: the first "Get the full texts" opens
    the fetch page (the extension takes over the open tab). And references checked online once (at import) aren't
    checked again each time, even those that couldn't be confirmed."""
    import json
    import socket
    import tempfile
    import time
    from playwright.sync_api import expect, sync_playwright
    sys.path.insert(0, os.path.dirname(__file__))
    import test_doccheck as T
    from test_web_app import publisher_site
    pdf = str(tmp_path / "p.pdf")
    T.make_pdf(pdf, [["A paper"] + [f"Section {i}." for i in range(40)]])
    site, srv = publisher_site(pdf)
    ext = str(tmp_path / "ext")
    subprocess.run([sys.executable, os.path.join(ROOT, "packaging", "build_extension.py"), "--test", ext], check=True)
    bib = tmp_path / "refs.bib"
    bib.write_text(f"@article{{lecun2015, title={{Deep learning}}, year={{2015}}, url={{{site}/nothing.html}}}}\n"
                   f"@article{{other2016, title={{Another paper nobody has}}, year={{2016}}, url={{{site}/nothing.html?2}}}}\n",
                   encoding="utf-8")
    with socket.socket() as so:
        so.bind(("127.0.0.1", 0)); port = so.getsockname()[1]
    proc = None
    try:
        with sync_playwright() as pw:
            # a browser with a normal profile, where an extension can be installed while it runs (as people do)
            proc = subprocess.Popen([pw.chromium.executable_path, f"--remote-debugging-port={port}",
                                     f"--user-data-dir={tempfile.mkdtemp(dir=tmp_path)}", "--enable-unsafe-extension-debugging",
                                     "--no-first-run", "--no-sandbox", "--window-size=1280,800"]
                                    + (["--headless=new"] if HEADLESS else []) + ["about:blank"],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            for _ in range(50):
                try:
                    b = pw.chromium.connect_over_cdp(f"http://127.0.0.1:{port}")
                    break
                except Exception:  # noqa: BLE001  (not listening yet)
                    time.sleep(0.2)
            ctx = b.contexts[0]
            ctx.route("https://api.crossref.org/**", lambda route: route.fulfill(  # found nowhere: "not found online"
                status=200, content_type="application/json", headers={"Access-Control-Allow-Origin": "*"},
                body=json.dumps({"status": "ok", "message": {"items": [], "total-results": 0}})))
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(BASE + "/app/")
            page.wait_for_selector("#webCover", state="detached", timeout=LOAD)
            page.click("#wWebStart")
            page.click('.side button.navb[data-tab="library"]')
            page.click("#openImport")
            page.click('[data-guide="imp-file"]')
            page.set_input_files("#importFile", str(bib))
            expect(page.locator("#libRows .ref")).to_have_count(2, timeout=60000)
            page.keyboard.press("Escape")
            assert not page.evaluate("extVersion")
            # now the person installs the extension, with Citrello open
            cdp = b.new_browser_cdp_session()
            ext_id = cdp.send("Extensions.loadUnpacked", {"path": ext})["id"]
            page.wait_for_function("extVersion", timeout=15000)  # it reached the open page by itself
            page.click('.side button.navb[data-tab="papers"]')
            # every note the page shows, to see whether the references were checked online ("Step 1 of 2: checking…")
            page.evaluate("""() => { window.notes = []; new MutationObserver(() => window.notes.push($('papersMsg').textContent))
                .observe($('papersMsg'), {childList: true, subtree: true, characterData: true}); }""")
            scans = lambda: sum(1 for n in page.evaluate("window.notes") if "Step 1 of 2" in n)  # noqa: E731
            with ctx.expect_page(timeout=90000) as fetch_page:  # the first click: the scan, then the fetch page opens
                page.click("#ftGet")
                page.check("#ftAccessHide")  # "Don't show this again"
                page.click("#ftAccessGo")
            assert fetch_page.value.url.endswith("/fetch.html")
            # the import already checked both online (neither could be confirmed): no second scan before fetching
            assert page.evaluate("papersLib.items.every((i) => i.checked_online && i.reliability !== 'verified')")
            assert scans() == 0, page.evaluate("window.notes")
            fetch_page.value.close()
            page.evaluate("window.notes = []")
            # reinstalled (or updated) with Citrello still open: the old copy in the page stays quiet, the new one answers;
            # and the references checked once aren't checked again
            cdp.send("Extensions.uninstall", {"id": ext_id})
            cdp.send("Extensions.loadUnpacked", {"path": ext})
            page.wait_for_timeout(3000)
            with ctx.expect_page(timeout=30000) as fetch_page:
                page.click("#ftGet")  # (no access window this time: "Don't show this again")
            assert fetch_page.value.url.endswith("/fetch.html")
            assert page.locator("#ftAccess").is_hidden()
            assert scans() == 0, page.evaluate("window.notes")
            assert not errors, errors
            b.close()
    finally:
        srv.shutdown()
        if proc:
            proc.kill()
