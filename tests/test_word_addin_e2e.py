"""End to end: Citrello for Word's panel (site/public/word) in Chromium, with a stand-in for Word (tests/office_mock.js).

The panel runs Citrello's engine, signs in to a local bridge, brings the library from the cloud copy, cites, suggests
papers when the writer types "Wang et al.", edits a citation, inserts the reference list and changes the style.
Real Word isn't used: the stand-in plays a document with content controls the way Office.js does.

Run the bridge (see bridge/README.md) and serve the site, then:
  CITRELLO_BRIDGE_E2E=1 CITRELLO_BRIDGE=http://localhost:8787 CITRELLO_WEB_CHECK=http://localhost:8099 \
    pytest tests/test_word_addin_e2e.py
"""
import gzip
import json
import os
import re
import time
import urllib.parse
import urllib.request

import pytest

pytestmark = pytest.mark.skipif(os.environ.get("CITRELLO_BRIDGE_E2E") != "1" or not os.environ.get("CITRELLO_WEB_CHECK"),
                                reason="needs a running bridge and the site served locally")

import test_bridge_e2e as B  # noqa: E402
from test_web_app import skip_welcome, LOAD  # noqa: E402

BASE = os.environ.get("CITRELLO_WEB_CHECK", "").rstrip("/")
MOCK = os.path.join(os.path.dirname(__file__), "office_mock.js")


def item(key, title, authors, year, journal):
    return {"key": key, "id": key, "projects": [], "added": f"2026-01-0{len(key) % 9}T00:00:00+00:00",
            "csl": {"id": key, "type": "article-journal", "title": title, "container-title": journal,
                    "author": [{"family": f, "given": g} for f, g in authors], "issued": {"date-parts": [[year]]}}}


LIBRARY = {"projects": [], "items": [
    item("topham2017", "Sustainable decommissioning of an offshore wind farm", [("Topham", "Eva"), ("McMillan", "David")], 2017, "Renewable Energy"),
    item("wang2020", "Blade recycling at scale", [("Wang", "Li"), ("Chen", "Hao"), ("Zhou", "Mei")], 2020, "Wind Energy"),
    item("wang2018", "Composite waste from wind turbines", [("Wang", "Li"), ("Li", "Qiang")], 2018, "Waste Management"),
]}


def save_cloud_copy(email, lib=None, texts=None):
    """Sign in like another device would and save a cloud copy holding LIBRARY (and papers' text)."""
    code = B.bc.start_sign_in(email)["dev_code"]
    res = B.bc.api("POST", "/api/auth/verify", {"email": email, "code": code, "device_name": "Test", "platform": "test",
                                                "app_version": "test"})
    body = gzip.compress(json.dumps({"citrello_cloud": 1, "library": lib or LIBRARY, "fulltext": texts or {}}).encode())
    req = urllib.request.Request(B.bc.BRIDGE + "/api/cloud", data=body, method="PUT", headers={
        "Authorization": "Bearer " + res["token"], "Content-Type": "application/gzip", "X-Items": "3", "X-Texts": str(len(texts or {})),
        "X-Device": "test-device"})
    with urllib.request.urlopen(req) as r:
        assert r.status == 200
    return res["token"]


def blank_docx(tmp_path):
    import docx
    path = str(tmp_path / "blank.docx")
    docx.Document().save(path)
    return path


def word_document(path):
    """What the stand-in for Word needs: the .docx, and each paragraph's text and XML as Word gives them."""
    import base64
    import docx
    from lxml import etree
    import docconvert
    from test_docconvert import PKG
    paras = docconvert.body_paras(docx.Document(path).element.body)
    return {"file": base64.b64encode(open(path, "rb").read()).decode(),
            "paragraphs": [{"text": docconvert.para_text(p), "xml": PKG.format(etree.tostring(p, encoding="unicode"))}
                           for p in paras]}


def sign_in(page, email):
    from playwright.sync_api import expect
    expect(page.locator("#signin")).to_be_visible(timeout=LOAD)
    page.fill("#siEmail", email)
    page.click("#siSend")
    expect(page.locator("#siStep2")).to_be_visible(timeout=30000)
    page.fill("#siCode", B.bc.start_sign_in(email)["dev_code"])
    page.click("#siVerify")


def payload_of(control):
    import base64
    return json.loads(base64.b64decode(control["tag"][len("CITRELLO_CITATION_v1_"):]))


def cloud_library(token):
    """The library in the account's cloud copy now."""
    req = urllib.request.Request(B.bc.BRIDGE + "/api/cloud/data", headers={"Authorization": "Bearer " + token})
    with urllib.request.urlopen(req) as r:
        return json.loads(gzip.decompress(r.read()))["library"]


def test_word_addin_turns_zotero_citations_into_its_own(tmp_path):
    """A paper written with Zotero: the panel says what it can fix and what needs the person (never which program made
    it). Looking changes nothing. "Fix them", after saying what will happen, converts the citations in place, restyled
    with the reference list, Track Changes on, and leaves the library alone; saving the papers has its own button."""
    import docx
    from playwright.sync_api import expect, sync_playwright
    from test_doccheck import TOPHAM, VETTERS, add_field, csl_field
    email = f"wordconv-{int(time.time())}@example.com"
    shots = os.environ.get("CITRELLO_E2E_SHOTS") or str(tmp_path)
    token = save_cloud_copy(email)
    dup = dict(TOPHAM, id="t2", title=TOPHAM["title"] + ".")  # the same paper saved twice in Zotero
    d = docx.Document()
    p = d.add_paragraph("Decommissioning is costly ")
    add_field(p, csl_field([TOPHAM], zotero=True), "(Topham 2017)")
    p.add_run(" today.")
    p = d.add_paragraph("It was reviewed ")
    add_field(p, csl_field([VETTERS, dup], zotero=True), "(Vetters 2024; Topham 2017)")
    p.add_run(".")
    d.add_heading("References", level=1)
    d.add_paragraph("Topham E (2017) Sustainable decommissioning of an offshore wind farm.")
    d.add_paragraph("Vetters J (2024) Sailing through end-of-life challenges.")
    path = str(tmp_path / "zotero.docx")
    d.save(path)
    errors = []
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        page = b.new_page(viewport={"width": 360, "height": 900}, device_scale_factor=2)
        page.route("https://officeapis.public.onecdn.static.microsoft/**", lambda r: r.fulfill(path=MOCK, content_type="text/javascript"))
        page.on("pageerror", lambda e: errors.append(str(e)))
        controls = lambda: page.evaluate("__doc.controls()")  # noqa: E731
        page.goto(f"{BASE}/word/taskpane.html?bridge={urllib.parse.quote(B.bc.BRIDGE)}")
        page.evaluate("d => __doc.load(d)", {**word_document(path), "url": "https://uni.sharepoint.com/docs/Thesis%20chapter%202.docx?web=1"})
        sign_in(page, email)

        op = page.locator("#opening")
        expect(op).to_contain_text("What Citrello found", timeout=180000)
        expect(op.locator(".canfix")).to_have_text(re.compile(r"^Citrello can fix 3\s*See them\s*Fix them$"))
        expect(op).not_to_contain_text("Nothing is changed")
        expect(op).to_contain_text(re.compile("Add all references to my library.*1 isn't in it yet", re.S))                        # Topham is there already
        assert not re.search("Zotero|Mendeley", page.locator("#main").inner_text())
        expect(page.locator("#homeFind")).to_be_visible()
        tall = page.eval_on_selector_all("#opening .also .line", "els => els.map((e) => e.offsetHeight)")
        assert len(tall) >= 2 and max(tall) < 70, tall                               # one under the other, each on its own line
        page.screenshot(path=os.path.join(shots, "word-found.png"))
        page.click("#opClaim")                                                       # the way to a claim: a citation
        expect(page.locator("#claimCheck")).to_be_visible(timeout=10000)
        page.click("#back")

        # its citations can be clicked: the paper, but no editing
        page.evaluate("__doc.clickText('(Vetters 2024', 4)")
        expect(page.locator("#curList li")).to_have_count(2, timeout=10000)
        expect(page.locator("#foreignBadge")).to_have_text("Not a Citrello citation")
        expect(page.locator("#curList")).to_contain_text("Add to my library")
        expect(page.locator("#curList")).to_contain_text("In your library")
        expect(page.locator("#curList [data-rm]")).to_have_count(0)
        expect(page.locator("#citeFind")).to_be_hidden()
        page.screenshot(path=os.path.join(shots, "word-other-citation.png"))
        page.click("#back")
        page.click("#opFix")                                                          # what will happen, first
        expect(op).not_to_contain_text("stays as it is")
        expect(op).to_contain_text("won't recognise these citations any more")
        page.screenshot(path=os.path.join(shots, "word-before-fixing.png"))
        page.click("#opLater")
        page.click("#opClose")
        expect(op).to_be_hidden()
        expect(page.locator("#tipText")).to_contain_text("Citrello can fix")
        # citing inside it is refused; next to it, fine
        page.fill("#q", "blade recycling")
        expect(page.locator("#results li")).to_have_count(1)
        page.click("#results button:has-text('Cite')")
        expect(page.locator("#status")).to_contain_text("inside a citation that isn't Citrello's")
        assert len(controls()) == 0
        page.evaluate("__doc.clickText('It was reviewed', 5)")                       # ordinary text: the papers page
        page.fill("#q", "")

        # changed their mind, with the cursor in a citation: the document's page offers it, and the result shows
        page.wait_for_timeout(800)                                                    # the panel sees the cursor left it
        page.evaluate("__doc.clickText('(Vetters 2024', 4)")
        expect(page.locator("#foreignBox")).to_be_visible()
        page.click("#back")
        page.click("#gear"); page.click("#openDoc")
        card = page.locator("#doc")
        expect(card).to_contain_text(re.compile("merge 1 duplicate", re.I))
        expect(card.locator(".fixlist")).to_contain_text("listed 2 times")            # what would change, each one
        expect(card).to_contain_text("Add all references to my library")
        page.screenshot(path=os.path.join(shots, "word-document-check.png"))
        page.click("#docFix")
        page.click("#opGo")
        expect(op).to_contain_text("Fixed", timeout=60000)
        expect(op.locator(".will li")).to_have_text(["2 references corrected from the publisher's record", "1 duplicate merged",
                                                     "2 citations can now be edited here", re.compile("^Changes tracked")])
        expect(op).to_contain_text("1 isn't in it yet")
        assert len(cloud_library(token)["items"]) == 3                                # nothing was added
        page.screenshot(path=os.path.join(shots, "word-fixed.png"))
        page.evaluate("__doc.clickText('It was reviewed', 5)")
        page.wait_for_timeout(800)
        page.evaluate("__doc.clickControl(1)")                                       # Citrello's own citation: one by one
        expect(page.locator("#claimCheck")).to_be_visible(timeout=10000)
        expect(page.locator("#curList")).to_contain_text("In your library", timeout=10000)
        expect(page.locator("#curList [data-lib]")).to_have_count(1)
        page.screenshot(path=os.path.join(shots, "word-add-one.png"))
        page.click("#back")
        page.evaluate("__doc.clickText('It was reviewed', 5)")
        page.click("#gear"); page.click("#openDoc")
        page.click("#docSave")                                                       # or all at once
        expect(page.locator("#status")).to_contain_text("1 paper added to your library")
        expect(card).not_to_contain_text("Add all references")
        page.click("#back")
        expect(op).to_contain_text("Changes tracked: accept or reject")
        expect(page.locator("#homeFind")).to_be_visible()
        expect(page.locator("#opTexts")).to_contain_text("of 2 papers", timeout=90000)
        expect(page.locator("#opTextsGo")).to_be_visible(timeout=90000)  # free copies looked for
        page.screenshot(path=os.path.join(shots, "word-brought-in.png"))
        page.click("#gear"); page.click("#openDoc")
        expect(card).not_to_contain_text("listed more than once")
        page.click("#back")
        cits = [c for c in controls() if c["tag"].startswith("CITRELLO_CITATION_v1_")]
        bib = [c for c in controls() if c["tag"] == "CITRELLO_BIBLIOGRAPHY"]
        # APA, the duplicate merged; online, the details come from Crossref (all the authors: "Topham & McMillan")
        t1, t2 = [c["text"] for c in cits]
        assert re.fullmatch(r"\(Topham[^;]*, 2017\)", t1) and re.fullmatch(r"\(Topham[^;]*, 2017; Vetters[^;]*, 2024\)", t2)
        assert len(bib) == 1 and bib[0]["text"].startswith("Topham, E.") and "Vetters, J." in bib[0]["text"]
        assert bib[0]["text"].count("\n") == 1                                     # two entries
        text = page.evaluate("__doc.text()")
        assert text.startswith(f"Decommissioning is costly {t1} today.\nIt was reviewed {t2}.")
        assert page.evaluate("__doc.trackLog") == ["Off", "TrackAll", "Off"]       # restyled with Track Changes on
        # the library in the cloud has the new paper, in a project named after the document
        for _ in range(30):
            saved = cloud_library(token)
            if len(saved["items"]) == 4:
                break
            time.sleep(1)
        new = [i for i in saved["items"] if "end-of-life" in i["csl"]["title"]]
        assert len(new) == 1 and new[0]["projects"] == ["Thesis chapter 2"]
        assert any(ci["id"] == new[0]["key"] for ci in payload_of(cits[1])["citationItems"])  # the same key
        # the converted citations are the add-in's own: click one, its papers are listed
        page.evaluate("__doc.clickControl(1)")
        expect(page.locator("#curList li")).to_have_count(2, timeout=10000)
        expect(page.locator("#curList")).to_be_visible()
        expect(page.locator("#foreignBadge")).to_be_hidden()
        expect(page.locator("#curList [data-rm]")).to_have_count(2)
        assert not errors, errors
        b.close()


def test_word_addin_brings_in_a_document_typed_by_hand(tmp_path):
    """Citations and list typed by hand: matched ones are converted; the one matching no paper is selected in the text
    with "Find it", and the paper picked takes its place. The rest of the text stays."""
    import docx
    from playwright.sync_api import expect, sync_playwright
    email = f"wordtyped-{int(time.time())}@example.com"
    shots = os.environ.get("CITRELLO_E2E_SHOTS") or str(tmp_path)
    save_cloud_copy(email)
    d = docx.Document()
    d.add_paragraph("Decommissioning is costly (Topham and McMillan, 2017).")
    d.add_paragraph("Blades can be recycled (Wang, 2020) at scale.")
    d.add_heading("References", level=1)
    d.add_paragraph("Topham, E. and McMillan, D. (2017). Sustainable decommissioning of an offshore wind farm. "
                    "Renewable Energy, 102, 470-480. https://doi.org/10.1016/j.renene.2016.10.066")
    d.add_paragraph("Vetters, J. (2024). Sailing through end-of-life challenges.")
    path = str(tmp_path / "typed.docx")
    d.save(path)
    errors = []
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        page = b.new_page(viewport={"width": 360, "height": 900}, device_scale_factor=2)
        page.route("https://officeapis.public.onecdn.static.microsoft/**", lambda r: r.fulfill(path=MOCK, content_type="text/javascript"))
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(f"{BASE}/word/taskpane.html?bridge={urllib.parse.quote(B.bc.BRIDGE)}")
        page.evaluate("d => __doc.load(d)", word_document(path))
        sign_in(page, email)
        op = page.locator("#opening")
        expect(op).to_contain_text("What Citrello found", timeout=180000)
        page.locator("#opFix, #opEdit").click()
        page.locator("#opTrack").uncheck()
        page.click("#opGo")
        expect(op).to_contain_text("1 citation needs you", timeout=60000)
        expect(op).to_contain_text("(Wang, 2020)")
        page.screenshot(path=os.path.join(shots, "word-needs-you.png"))
        op.locator("[data-need]").click()
        expect(page.locator("#q")).to_have_value("Wang")
        expect(page.locator("#results li")).to_have_count(2)
        page.locator("#results li", has_text="Blade recycling").locator("button").click()
        page.wait_for_function("__doc.text().includes('Blades can be recycled (Wang et al., 2020) at scale.')", timeout=30000)
        expect(op).to_be_hidden()                                                    # nothing left
        assert page.evaluate("__doc.trackLog").count("TrackAll") == 0
        # text the writer selected is never replaced by a citation
        page.evaluate("__doc.pick('at scale')")
        page.fill("#q", "composite waste")
        expect(page.locator("#results li")).to_have_count(1)
        page.click("#results button:has-text('Cite')")
        page.wait_for_function("/at scale\\s*\\(Wang & Li, 2018\\)/.test(__doc.text())", timeout=30000)
        assert not errors, errors
        b.close()


def test_word_addin_converts_a_long_document_in_groups(tmp_path):
    """34 paragraphs: few trips to Word, every citation converted and the text as it was, also when Word refuses a
    group (then one by one). Meanwhile the panel shows what can be done next."""
    import docx
    from playwright.sync_api import expect, sync_playwright
    shots = os.environ.get("CITRELLO_E2E_SHOTS") or str(tmp_path)
    d = docx.Document()
    for i in range(34):
        d.add_paragraph(f"Statement number {i} about costs " + ("(Topham and McMillan, 2017)." if i % 2 else "(Vetters, 2024)."))
    d.add_heading("References", level=1)
    d.add_paragraph("Topham, E. and McMillan, D. (2017). Sustainable decommissioning of an offshore wind farm. "
                    "Renewable Energy, 102, 470-480. https://doi.org/10.1016/j.renene.2016.10.066")
    d.add_paragraph("Vetters, J. (2024). Sailing through end-of-life challenges.")
    path = str(tmp_path / "long.docx")
    d.save(path)
    errors = []
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        for refuse in (False, True):
            page = b.new_page(viewport={"width": 360, "height": 620})
            page.route("https://officeapis.public.onecdn.static.microsoft/**", lambda r: r.fulfill(path=MOCK, content_type="text/javascript"))
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(f"{BASE}/word/taskpane.html")
            page.evaluate("d => __doc.load(d)", word_document(path))
            page.click("#tryDemo", timeout=90000)
            page.locator("#opFix, #opEdit").click(timeout=120000)
            page.evaluate("window.__syncMs = 150")
            before = page.evaluate("__doc.syncs()")
            if refuse:
                page.evaluate("window.__failSync = () => __doc.syncs() === %d" % (before + 6))
            page.click("#opGo")
            tour = page.locator("#opening .tour")
            expect(tour).to_be_visible()
            if not refuse:
                page.wait_for_function("/\\d+ of 34/.test(document.getElementById('opStep').textContent)", timeout=60000)
                expect(tour).to_have_count(1)                                        # not started again at each step
                page.wait_for_timeout(300)
                page.screenshot(path=os.path.join(shots, "word-bringing-in.png"))
            page.wait_for_selector(".op.done", timeout=60000)
            expect(tour).to_have_count(0)
            expect(page.locator("#opening")).to_contain_text("34 citations can now be edited here")
            text = page.evaluate("__doc.text()")
            for i in range(34):
                who = "(Topham & McMillan, 2017)" if i % 2 else "(Vetters"
                assert f"Statement number {i} about costs {who}" in text, text[:3000]
            trips = page.evaluate("__doc.syncs()") - before
            print("trips to Word:", trips)
            assert trips < (45 if refuse else 30)
            page.close()
        # Word never takes one of the paragraphs: the other 33 are converted all the same
        page = b.new_page(viewport={"width": 360, "height": 620})
        page.route("https://officeapis.public.onecdn.static.microsoft/**", lambda r: r.fulfill(path=MOCK, content_type="text/javascript"))
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(f"{BASE}/word/taskpane.html")
        page.evaluate("d => __doc.load(d)", word_document(path))
        page.click("#tryDemo", timeout=90000)
        page.locator("#opFix, #opEdit").click(timeout=120000)
        page.evaluate("() => { window.__refuseOoxml = (x) => x.includes('Statement number 12 '); }")
        page.click("#opGo")
        page.wait_for_selector(".op.done", timeout=60000)
        expect(page.locator("#opening")).to_contain_text("33 citations can now be edited here")
        text = page.evaluate("__doc.text()")
        assert all(f"Statement number {i} about costs" in text for i in range(34)), text[:3000]
        page.close()
        assert not errors, errors
        b.close()


def test_word_addin_finds_paragraphs_word_shows_differently(tmp_path):
    """Word's text of a paragraph can differ from the file's (an equation in it): the words beside its citation find
    it. What still can't be matched is listed with "Show me", and stays as it was."""
    import docx
    from playwright.sync_api import expect, sync_playwright
    shots = os.environ.get("CITRELLO_E2E_SHOTS") or str(tmp_path)
    d = docx.Document()
    d.add_paragraph("The efficiency follows from the band gap and the temperature of the cell (Topham and McMillan, 2017).")
    d.add_paragraph("A second statement about the costs of turbines and of their blades (Vetters, 2024).")
    d.add_paragraph("Short one (Vetters, 2024).")
    d.add_heading("References", level=1)
    d.add_paragraph("Topham, E. and McMillan, D. (2017). Sustainable decommissioning of an offshore wind farm. "
                    "Renewable Energy, 102, 470-480. https://doi.org/10.1016/j.renene.2016.10.066")
    d.add_paragraph("Vetters, J. (2024). Sailing through end-of-life challenges.")
    path = str(tmp_path / "equation.docx")
    d.save(path)
    word = word_document(path)
    word["paragraphs"][0]["text"] = word["paragraphs"][0]["text"].replace("The efficiency", "The efficiency \U0001d702 = J V F / P")
    word["paragraphs"][2]["text"] = "Quite short one (Vetters, 2024)."
    errors = []
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        page = b.new_page(viewport={"width": 360, "height": 900}, device_scale_factor=2)
        page.route("https://officeapis.public.onecdn.static.microsoft/**", lambda r: r.fulfill(path=MOCK, content_type="text/javascript"))
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(f"{BASE}/word/taskpane.html")
        page.evaluate("d => __doc.load(d)", word)
        page.click("#tryDemo", timeout=90000)
        page.locator("#opFix, #opEdit").click(timeout=120000)
        page.click("#opGo")
        op = page.locator("#opening")
        expect(op).to_contain_text("1 citation wasn't changed", timeout=60000)
        expect(op).to_contain_text("2 citations can now be edited here")
        expect(op.locator("[data-lost]")).to_have_count(1)
        expect(op).to_contain_text("Short one")
        page.screenshot(path=os.path.join(shots, "word-not-changed.png"))
        text = page.evaluate("__doc.text()")
        assert "temperature of the cell (Topham & McMillan, 2017)" in text and "Quite short one (Vetters, 2024)." in text
        assert not errors, errors
        b.close()


def test_word_addin_cites_suggests_and_keeps_the_list(tmp_path):
    from playwright.sync_api import expect, sync_playwright
    email = f"word-{int(time.time())}@example.com"
    shots = os.environ.get("CITRELLO_E2E_SHOTS") or str(tmp_path)
    save_cloud_copy(email)
    errors = []
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        page = b.new_page(viewport={"width": 360, "height": 900}, device_scale_factor=2)
        page.route("https://officeapis.public.onecdn.static.microsoft/**", lambda r: r.fulfill(path=MOCK, content_type="text/javascript"))
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("dialog", lambda d: errors.append("a pop-up (Word blocks them): " + d.message))
        doc = lambda js: page.evaluate(js)  # noqa: E731
        controls = lambda: doc("__doc.controls()")  # noqa: E731
        page.goto(f"{BASE}/word/taskpane.html?bridge={urllib.parse.quote(B.bc.BRIDGE)}")
        page.evaluate("d => __doc.load(d)", word_document(blank_docx(tmp_path)))  # a new, empty document

        # sign in with an emailed code: the library comes from the cloud copy
        expect(page.locator("#signin")).to_be_visible(timeout=LOAD)
        page.fill("#siEmail", email)
        page.click("#siSend")
        expect(page.locator("#siStep2")).to_be_visible(timeout=30000)
        page.fill("#siCode", B.bc.start_sign_in(email)["dev_code"])
        page.click("#siVerify")
        expect(page.locator("#libInfo")).to_contain_text("3 references", timeout=60000)
        expect(page.locator("#results li")).to_have_count(3)
        expect(page.locator("#doc")).to_contain_text("No citations in this document yet", timeout=60000)

        # search and cite
        doc("__doc.type('Decommissioning is costly ')")
        page.fill("#q", "decommissioning")
        expect(page.locator("#results li")).to_have_count(1)
        expect(page.locator("#results li")).to_contain_text("Sustainable decommissioning")
        page.click("#results button:has-text('Cite')")
        page.wait_for_function("__doc.controls().length === 1 && __doc.controls()[0].text.includes('Topham')", timeout=30000)
        assert controls()[0]["text"] == "(Topham & McMillan, 2017)"
        assert controls()[0]["tag"].startswith("CITRELLO_CITATION_v1_") and controls()[0]["title"] == "Citrello citation"

        # typing "Wang et al." offers Wang's papers; Cite gives "Wang et al. (2020)"
        doc("__doc.type('. Later work by Wang et al.')")
        expect(page.locator("#suggest")).to_be_visible(timeout=10000)
        expect(page.locator("#sugTitle")).to_contain_text("Wang et al.")
        expect(page.locator("#sugList li")).to_have_count(2)
        expect(page.locator("#sugList li").first).to_contain_text("Blade recycling")
        page.screenshot(path=os.path.join(shots, "word-suggest.png"))
        page.locator("#sugList button").first.click()
        page.wait_for_function("__doc.text().includes('Wang et al. (2020)')", timeout=30000)
        expect(page.locator("#suggest")).to_be_hidden(timeout=10000)

        # nothing typed: the papers this document cites come first, the last one cited on top, not twice
        expect(page.locator("#q")).to_have_value("")
        expect(page.locator("#docList li")).to_have_count(2, timeout=10000)
        expect(page.locator("#docList li").first).to_contain_text("Blade recycling")
        expect(page.locator("#results li")).to_have_count(1)
        # the line offers the reference list (it can be hidden)
        expect(page.locator("#tip")).to_contain_text("Add the reference list at the end")
        page.screenshot(path=os.path.join(shots, "word-home.png"))
        page.click("#tipX")
        expect(page.locator("#tip")).to_be_hidden()

        # the reference list, where the cursor is
        doc("__doc.type(' found more. References: ')")
        page.click("#gear")
        expect(page.locator("#acctEmail")).to_have_text(email)
        expect(page.locator("#planName")).to_have_text("Free plan")
        expect(page.locator("#planLeft")).to_contain_text("100 credits left")
        page.screenshot(path=os.path.join(shots, "word-settings.png"))
        page.click("#bib")
        page.wait_for_function("__doc.controls().some(c => c.tag === 'CITRELLO_BIBLIOGRAPHY' && c.text.includes('Wang'))", timeout=30000)
        bib = [c for c in controls() if c["tag"] == "CITRELLO_BIBLIOGRAPHY"][0]
        assert "Topham, E., & McMillan, D. (2017)" in bib["text"] and "\n" in bib["text"]
        assert any(r.get("italic") and "Renewable Energy" in r["t"] for r in bib["runs"])  # the journal in italics

        # click in the first citation: its papers, add one from the search, take it out again
        page.click("#back")
        expect(page.locator("#pgHome")).to_be_visible()
        doc("__doc.clickControl(0)")
        expect(page.locator("#current")).to_be_visible(timeout=10000)
        expect(page.locator("#pgHome")).to_be_hidden()
        expect(page.locator("#curList li")).to_have_count(1)
        expect(page.locator("#results li")).to_have_count(0)                       # the citation has the room
        page.click("#back")                                                        # back to the papers, still in the citation
        expect(page.locator("#pgHome")).to_be_visible()
        doc("__doc.end()")
        page.wait_for_timeout(600)
        doc("__doc.clickControl(0)")                                               # clicked again: its page again
        expect(page.locator("#current")).to_be_visible(timeout=10000)
        page.fill("#q", "composite")
        expect(page.locator("#results li")).to_have_count(1)
        expect(page.locator("#results li")).to_contain_text("Composite waste")
        page.click("#results button:has-text('Add')")
        page.wait_for_function("__doc.controls()[0].text.includes('Wang')", timeout=30000)
        assert controls()[0]["text"] == "(Topham & McMillan, 2017; Wang & Li, 2018)"
        expect(page.locator("#curList li")).to_have_count(2)
        page.locator("#curList li").nth(1).locator("button[data-rm]").click()
        page.wait_for_function("!__doc.controls()[0].text.includes('Wang')", timeout=30000)
        assert not re.search("Add page|Year only", page.locator("#curList").inner_text())
        page.screenshot(path=os.path.join(shots, "word-citation.png"))

        # another style for the whole document (numbers follow the order of citing), kept in the document
        doc("__doc.end()")                                                         # out of the citation: the papers are back
        expect(page.locator("#pgHome")).to_be_visible(timeout=10000)
        page.click("#gear")
        page.select_option("#style", "ieee")
        page.wait_for_function("__doc.controls()[0].text.startsWith('[1')", timeout=30000)
        assert controls()[1]["text"] == "[2]" and doc("__doc.settings.citrelloStyle") == "ieee"
        bib = [c for c in controls() if c["tag"] == "CITRELLO_BIBLIOGRAPHY"][0]
        assert bib["text"].startswith("[1]")
        # a style from the full catalogue
        page.select_option("#style", "__other")
        page.fill("#styleQ", "nature")
        page.locator("#styleHits button").first.click(timeout=30000)
        page.wait_for_function("document.getElementById('style').value !== 'ieee' && document.getElementById('style').value !== '__other'", timeout=30000)
        expect(page.locator("#styleFind")).to_be_hidden()
        page.click("#back")
        page.click("#refresh")                                                     # the circular arrows
        expect(page.locator("#status")).to_contain_text("2 citations in", timeout=30000)
        page.screenshot(path=os.path.join(shots, "word-panel.png"), full_page=True)
        assert not errors, errors
        b.close()


def test_word_addin_close_names(tmp_path):
    """A name half typed or misspelt, "'s", "van der Berg", a co-author, "Wang et al. (": the paper is offered, and the
    sentence reads right after Cite."""
    from playwright.sync_api import expect, sync_playwright
    shots = os.environ.get("CITRELLO_E2E_SHOTS") or str(tmp_path)
    email = f"names-{int(time.time())}@example.com"
    lib = {"projects": [], "items": LIBRARY["items"] + [item("berg2015", "Tidal sites", [("van der Berg", "Jan")], 2015, "Energy")]}
    save_cloud_copy(email, lib)
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        page = b.new_page(viewport={"width": 360, "height": 900}, device_scale_factor=2)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.route("https://officeapis.public.onecdn.static.microsoft/**", lambda r: r.fulfill(path=MOCK, content_type="text/javascript"))
        page.goto(f"{BASE}/word/taskpane.html?bridge={urllib.parse.quote(B.bc.BRIDGE)}")
        page.evaluate("d => __doc.load(d)", word_document(blank_docx(tmp_path)))
        sign_in(page, email)
        expect(page.locator("#libInfo")).to_contain_text("4 references", timeout=60000)

        def offered(typed, where, paper, reads, shot=""):
            page.evaluate("t => __doc.type(t)", typed)
            li = page.locator(f"{where} li", has_text=paper)
            expect(li).to_be_visible(timeout=10000)
            if shot:
                page.screenshot(path=os.path.join(shots, shot))
            li.locator("button").click()
            page.wait_for_function("t => __doc.text().includes(t)", arg=reads, timeout=30000)
            expect(page.locator("#suggest")).to_be_hidden(timeout=10000)

        offered("It is costly, as shown by Toph", "#sugClose", "Sustainable decommissioning", "as shown by Topham (2017)", "word-close.png")
        offered(". Later work by Tophm and McMilan ", "#sugClose", "Sustainable decommissioning", "Later work by Topham and McMillan (2017)")
        offered(". We follow Topham's", "#sugList", "Sustainable decommissioning", "We follow Topham's (2017)")
        offered(". We agree with van der Berg", "#sugList", "Tidal sites", "We agree with van der Berg (2015)")
        offered(". Blades were studied by Wang et al. (2020", "#sugList", "Blade recycling", "studied by Wang et al. (2020)")
        offered(". This is also said by Zhou", "#sugClose", "Zhou is a co-author", "also said by Zhou (Wang et al., 2020)")
        page.evaluate("__doc.type('. We visited sites in March')")
        page.wait_for_timeout(1500)
        expect(page.locator("#suggest")).to_be_hidden()
        assert page.evaluate("__doc.text()").count("Tophm") == 0 and not errors, errors
        b.close()


def test_word_addin_checks_a_claim_and_finds_another(tmp_path):
    """Click a citation: Check the claim (3 credits a paper), a paper without text gets its PDF added, Find another
    reference (8 credits): the Plans card when the credits run short (Stripe's page opens in the browser); with
    credits, a better paper from the library."""
    import anthropic_mock
    import stripe_mock
    import fulltext
    from playwright.sync_api import expect, sync_playwright
    from test_doccheck import make_pdf
    from test_sources import PAPER
    srv, pay = anthropic_mock.start(), stripe_mock.start()
    anthropic_mock.SEEN.clear()
    email = f"wordclaim-{int(time.time())}@example.com"
    shots = os.environ.get("CITRELLO_E2E_SHOTS") or str(tmp_path)
    lib = {"projects": [], "items": [dict(i) for i in LIBRARY["items"]] + [
        item("lee2021", "Cable recovery dominates offshore wind decommissioning costs", [("Lee", "Ann")], 2021, "Energy Policy")]}
    for it in lib["items"]:
        if it["key"] in ("topham2017", "lee2021"):
            it["fulltext"] = {"words": len(PAPER.split()), "source": "pdf", "added": "2026-11-01"}
    save_cloud_copy(email, lib, {"topham2017.txt": PAPER, "lee2021.txt": PAPER.replace("42%", "45%")})
    pdf = tmp_path / "wang.pdf"
    make_pdf(str(pdf), [["Blade recycling at scale"] + [l for l in PAPER.split("\n") if l][:30]])
    errors = []
    try:
        with sync_playwright() as pw:
            b = pw.chromium.launch()
            page = b.new_page(viewport={"width": 360, "height": 1000}, device_scale_factor=2)
            page.route("https://officeapis.public.onecdn.static.microsoft/**", lambda r: r.fulfill(path=MOCK, content_type="text/javascript"))
            page.on("pageerror", lambda e: errors.append(str(e)))
            doc = lambda js: page.evaluate(js)  # noqa: E731
            page.goto(f"{BASE}/word/taskpane.html?bridge={urllib.parse.quote(B.bc.BRIDGE)}")
            page.evaluate("d => __doc.load(d)", word_document(blank_docx(tmp_path)))
            sign_in(page, email)
            expect(page.locator("#libInfo")).to_contain_text("4 references", timeout=60000)
            admin = {"Authorization": "Bearer testadmin"}
            assert B.call("POST", "/admin/credits", {"email": email, "credits": -91}, headers=admin)[0] == 200  # 9 left

            # two citations: one paper with its text in the library, one without (no free copy: no DOI)
            doc("__doc.type('Removing the subsea export cables accounted for most of the decommissioning cost ')")
            page.fill("#q", "decommissioning of an offshore")
            expect(page.locator("#results li")).to_have_count(1)
            expect(page.locator("#results li")).to_contain_text("Sustainable decommissioning")
            page.click("#results button:has-text('Cite')")
            page.wait_for_function("__doc.controls().length === 1 && __doc.controls()[0].text.includes('Topham')", timeout=30000)
            doc("__doc.type('. Blades are recycled ')")
            page.fill("#q", "blade recycling")
            expect(page.locator("#results li")).to_have_count(1)
            expect(page.locator("#results li")).to_contain_text("Blade recycling")
            page.click("#results button:has-text('Cite')")
            page.wait_for_function("__doc.controls().length === 2", timeout=30000)

            # click the first citation: Check the claim (3 credits)
            doc("__doc.clickControl(0)")
            page.evaluate("document.getElementById('creditsText').textContent = ''")
            page.click("#claimCheck")
            expect(page.locator("#claimOut .verdict.supports")).to_contain_text("Supports it", timeout=60000)
            expect(page.locator("#credits")).to_have_text("6 credits")
            expect(page.locator("#credits")).to_have_class("low")
            expect(page.locator("#claimCheck")).to_contain_text("3 credits")           # what each button costs
            expect(page.locator("#findAnother")).to_contain_text("8 credits")
            # Settings: Claude and ChatGPT open the web app's connector guide in the browser
            page.click("#back")
            page.click("#gear")
            page.click("#pgSettings summary:has-text('Claude or ChatGPT')")
            page.click("#connChatgpt")
            page.wait_for_function("__doc.opened.some((u) => u.endsWith('/app/?connect=chatgpt'))")
            page.click("#back")
            doc("__doc.end()")
            page.wait_for_timeout(600)
            doc("__doc.clickControl(0)")
            expect(page.locator("#current")).to_be_visible(timeout=10000)
            sent = anthropic_mock.SEEN[-1]["body"]["messages"][0]["content"]
            assert "Removing the subsea export cables accounted for most of the decommissioning cost" in sent and "42%" in sent
            page.locator("#claimOut summary").first.click()
            page.screenshot(path=os.path.join(shots, "word-claim-check.png"))

            # Find another reference needs 8 credits: the Plans card, with Stripe's prices; choosing opens Stripe's page
            page.click("#findAnother")
            expect(page.locator("#proCard")).to_be_visible()
            expect(page.locator("#proLead")).to_contain_text("needs 8 credits and 6 are left")
            student = page.locator("#planList .plan", has_text="Student")
            expect(student).to_contain_text("£6")
            expect(student).to_contain_text("1,000 credits a month")
            page.check("#planEvery input[value=year]")
            expect(student).to_contain_text("£50")
            page.screenshot(path=os.path.join(shots, "word-plans.png"))
            student.locator("button[data-plan]").click()
            page.wait_for_function("__doc.opened.some((u) => u.startsWith('https://checkout.stripe.test/'))", timeout=30000)
            expect(page.locator("#planNote")).to_contain_text("Finish paying in your browser")
            sid = [u for u in page.evaluate("__doc.opened") if "checkout.stripe.test" in u][-1].rsplit("/", 1)[1]
            assert stripe_mock.STATE["sessions"][sid]["params"]["line_items[0][price]"] == "price_sy"
            page.click("#proLater")
            expect(page.locator("#current")).to_be_visible()                       # back where the writer was

            # the second citation: no text anywhere, so its PDF is added from the computer
            doc("__doc.clickControl(1)")
            expect(page.locator("#claimOut")).to_be_empty()
            page.click("#claimCheck")
            expect(page.locator("#claimOut .verdict.none")).to_contain_text("No full text found", timeout=60000)
            expect(page.locator("#credits")).to_have_text("6 credits")     # nothing was sent to Claude
            with page.expect_file_chooser() as fc:
                page.click("#claimOut button[data-pdf]")
            fc.value.set_files(str(pdf))
            expect(page.locator("#claimOut .verdict:not(.none)")).to_have_count(1, timeout=60000)
            expect(page.locator("#credits")).to_have_text("3 credits")

            # Stripe says the payment went through: the Student plan's credits arrive by themselves
            assert B.call("POST", "/api/stripe/webhook", {"type": "checkout.session.completed", "data": {"object": {"id": sid}}})[0] == 200
            expect(page.locator("#credits")).to_have_text("1,003 credits", timeout=30000)
            expect(page.locator("#planName")).to_have_text("Student plan")
            # with credits: another reference from the library, added to the citation
            doc("__doc.clickControl(0)")
            expect(page.locator("#claimOut .verdict.supports")).to_be_visible(timeout=10000)  # checked before: shown again
            page.click("#findAnother")                                                  # straight to the library
            lee = page.locator("#claimOut .verdict", has_text="Lee 2021")
            expect(lee).to_contain_text("Supports it", timeout=60000)
            expect(lee).to_contain_text("In your library, from the full text")                         # Lee's text is in the library
            page.screenshot(path=os.path.join(shots, "word-find-another.png"))
            lee.locator("button[data-add]:has-text('Add to this citation')").click()
            page.wait_for_function("__doc.controls()[0].text.includes('Lee')", timeout=30000)
            expect(page.locator("#curList li")).to_have_count(2)
            expect(page.locator("#credits")).to_have_text("995 credits")
            page.click("#credits")                                                     # Manage plan: Stripe's portal
            expect(page.locator("#planList")).to_contain_text("992 of 1,000 credits left this month")
            page.click("#planManage")
            page.wait_for_function("__doc.opened.some((u) => u.includes('billing.stripe.test/portal'))", timeout=30000)

            assert not errors, errors
            b.close()
    finally:
        srv.shutdown()
        srv.server_close()
        pay.stop()


FAKE_EXTENSION = """
// a stand-in for the Citrello browser extension: says hello, and "fetches" each paper by sending its text
window.addEventListener("message", (e) => {
  const m = e.data;
  if (e.source !== window || !m) return;
  if (m.citrelloExt === "ping") window.postMessage({citrelloExt: "hello", version: "test"}, location.origin);
  if (m.citrelloExt === "ping") setTimeout(() => window.postMessage({citrelloExt: "hello", version: "test"}, location.origin), 1200);
  if (m.citrelloExt === "fetch") {
    window.__fetches = (window.__fetches || 0) + 1;
    window.__fetched = m.papers.map((p) => p.key);
    window.postMessage({citrelloExt: "fetch-started", n: m.papers.length}, location.origin);
    m.papers.forEach((p, i) => setTimeout(() => window.postMessage({citrelloExt: "fulltext", id: "t" + i, key: p.key,
      text: p.title + ". " + window.__PAPER}, location.origin), 800 * (i + 1)));
  }
});
"""


def test_word_addin_gets_paywalled_papers_through_the_web_app(tmp_path):
    """A paper with no free copy: Word opens the web app in the browser, which signs in, gets the paper from the cloud
    copy, has the extension fetch it with the person's access and saves its text back; Word then checks the claim."""
    import anthropic_mock
    from playwright.sync_api import expect, sync_playwright
    from test_sources import PAPER
    srv = anthropic_mock.start()
    anthropic_mock.SEEN.clear()
    email = f"wordaccess-{int(time.time())}@example.com"
    shots = os.environ.get("CITRELLO_E2E_SHOTS") or str(tmp_path)
    lib = {"projects": [], "items": [dict(i) for i in LIBRARY["items"]]}
    for it in lib["items"]:
        if it["key"] == "wang2020":
            it["csl"] = dict(it["csl"], DOI="10.5555/citrello.test.blades")  # paywalled: no free copy anywhere
    save_cloud_copy(email, lib)
    errors = []
    try:
        with sync_playwright() as pw:
            b = pw.chromium.launch()
            ctx = b.new_context(viewport={"width": 360, "height": 1000}, device_scale_factor=2)
            word = ctx.new_page()
            word.route("https://officeapis.public.onecdn.static.microsoft/**", lambda r: r.fulfill(path=MOCK, content_type="text/javascript"))
            word.on("pageerror", lambda e: errors.append("word: " + str(e)))
            word.goto(f"{BASE}/word/taskpane.html?bridge={urllib.parse.quote(B.bc.BRIDGE)}")
            word.evaluate("d => __doc.load(d)", word_document(blank_docx(tmp_path)))
            sign_in(word, email)
            expect(word.locator("#libInfo")).to_contain_text("3 references", timeout=60000)
            word.evaluate("__doc.type('Recycling turbine blades at scale is now feasible and saves money ')")
            word.fill("#q", "blade recycling")
            expect(word.locator("#results li")).to_have_count(1)
            expect(word.locator("#results li")).to_contain_text("Blade recycling")
            word.click("#results button:has-text('Cite')")
            word.wait_for_function("__doc.controls().length === 1", timeout=30000)
            word.evaluate("__doc.clickControl(0)")
            word.click("#claimCheck")
            expect(word.locator("#getAccess")).to_be_visible(timeout=120000)       # no free copy: the paper needs access
            word.screenshot(path=os.path.join(shots, "word-needs-access.png"))
            word.click("#getAccess")
            word.wait_for_function("__doc.opened.length === 1", timeout=60000)
            url = word.evaluate("__doc.opened[0]")
            assert "/app/?word_fetch=wang2020" in url
            expect(word.locator("#claimOut")).to_contain_text("Waiting for 1 paper from your browser", timeout=30000)

            # the browser: the web app, with the extension
            web = ctx.new_page()
            web.set_viewport_size({"width": 1280, "height": 900})
            web.add_init_script(FAKE_EXTENSION + f"\nwindow.__PAPER = {json.dumps(PAPER)};")
            web.on("pageerror", lambda e: errors.append("web: " + str(e)))
            web.goto(url)
            web.wait_for_selector("#webCover", state="detached", timeout=LOAD)
            dlg = web.locator("#wfDlg")
            expect(dlg).to_contain_text("Sign in with the email you use in Word", timeout=30000)
            web.click("#wfSignIn")
            web.fill("#signinDlg #siEmail", email)
            web.click("#signinDlg #siSend")
            expect(web.locator("#signinDlg #siStep2")).to_be_visible(timeout=30000)
            web.fill("#signinDlg #siCode", B.bc.start_sign_in(email)["dev_code"])
            web.click("#signinDlg #siVerify")
            expect(dlg).to_contain_text("Go back to Word", timeout=120000)
            expect(dlg).to_contain_text("the text of 1 paper is saved")
            assert web.evaluate("window.__fetched") == ["wang2020"]
            assert web.evaluate("window.__fetches") == 1                                # one fetch page, not two
            web.screenshot(path=os.path.join(shots, "web-papers-for-word.png"))

            # Word carries on by itself: the paper's text came through the cloud copy
            expect(word.locator("#claimOut .verdict:not(.none)")).to_have_count(1, timeout=120000)
            expect(word.locator("#credits")).to_have_text("97 credits")
            assert "Blade recycling at scale" in anthropic_mock.SEEN[-1]["body"]["messages"][0]["content"]
            word.screenshot(path=os.path.join(shots, "word-after-access.png"))
            assert not errors, errors
            b.close()
    finally:
        srv.shutdown()
        srv.server_close()


def test_word_fetch_uses_the_citrello_tab_already_open(tmp_path):
    """Citrello is already open (and signed in) in a tab: the tab Word opens uses it, so there's no "already open in
    another tab" and no second sign-in; the extension's papers are saved there and Word carries on. The citation isn't
    Citrello's and one of its papers isn't in the library: it's fetched and checked, and the library stays as it was."""
    import docx
    from test_doccheck import add_field, csl_field
    import anthropic_mock
    from playwright.sync_api import expect, sync_playwright
    from test_sources import PAPER
    srv = anthropic_mock.start()
    anthropic_mock.SEEN.clear()
    email = f"wordtab-{int(time.time())}@example.com"
    lib = {"projects": [], "items": [dict(i) for i in LIBRARY["items"]]}
    for it in lib["items"]:
        if it["key"] == "wang2020":
            it["csl"] = dict(it["csl"], DOI="10.5555/citrello.test.blades")
    save_cloud_copy(email, lib)
    cited = [dict(next(i for i in lib["items"] if i["key"] == "wang2020")["csl"], id="w1"),
             {"id": "n1", "type": "article-journal", "title": "Cable recovery at the end of a wind farm", "container-title": "Energy Notes",
              "author": [{"family": "Nash", "given": "Ida"}], "issued": {"date-parts": [[2019]]}, "DOI": "10.5555/citrello.test.cables"}]
    d = docx.Document()
    p = d.add_paragraph("Recycling turbine blades at scale is now feasible and saves money ")
    add_field(p, csl_field(cited, zotero=True), "(Wang 2020; Nash 2019)")
    p.add_run(".")
    path = str(tmp_path / "other.docx")
    d.save(path)
    errors = []
    try:
        with sync_playwright() as pw:
            b = pw.chromium.launch()
            ctx = b.new_context(viewport={"width": 1280, "height": 900})
            ctx.add_init_script(FAKE_EXTENSION + f"\nwindow.__PAPER = {json.dumps(PAPER)};")
            # the person's Citrello tab: open and signed in
            web = ctx.new_page()
            web.on("pageerror", lambda e: errors.append("web: " + str(e)))
            web.on("dialog", lambda d: d.accept())
            web.goto(f"{BASE}/app/?bridge={urllib.parse.quote(B.bc.BRIDGE)}")
            web.wait_for_selector("#webCover", state="detached", timeout=LOAD)
            skip_welcome(web)
            web.click("#acctBtn"); web.click("#acctSettings")
            web.fill("#acctEmail", email)
            web.click("#acctSend")
            expect(web.locator("#acctCodeRow")).to_be_visible(timeout=30000)
            web.fill("#acctCode", B.bc.start_sign_in(email)["dev_code"])
            web.click("#acctVerify")
            expect(web.locator("#acctConn")).to_contain_text("Connected to ChatGPT and Claude", timeout=30000)

            word = ctx.new_page()
            word.set_viewport_size({"width": 360, "height": 1000})
            word.route("https://officeapis.public.onecdn.static.microsoft/**", lambda r: r.fulfill(path=MOCK, content_type="text/javascript"))
            word.on("pageerror", lambda e: errors.append("word: " + str(e)))
            word.goto(f"{BASE}/word/taskpane.html?bridge={urllib.parse.quote(B.bc.BRIDGE)}")
            word.evaluate("d => __doc.load(d)", word_document(path))
            sign_in(word, email)
            expect(word.locator("#opClaim")).to_be_visible(timeout=120000)
            word.click("#opClaim")
            word.click("#claimCheck")
            expect(word.locator("#getAccess")).to_be_visible(timeout=120000)
            word.click("#getAccess")
            word.wait_for_function("__doc.opened.length === 1", timeout=60000)

            # the tab Word opens: no "already open", no sign-in; it uses the open tab and goes straight on
            second = ctx.new_page()
            second.on("pageerror", lambda e: errors.append("second: " + str(e)))
            second.goto(word.evaluate("__doc.opened[0]"))
            second.wait_for_selector("#webCover", state="detached", timeout=LOAD)
            dlg = second.locator("#wfDlg")
            expect(dlg).to_contain_text("Go back to Word", timeout=120000)
            assert "Sign in" not in dlg.inner_text()
            assert second.evaluate("window.__fetched") == ["wang2020", "Nash2019"]
            assert second.evaluate("window.__fetches") == 1                             # one fetch page, not two
            expect(word.locator("#claimOut .verdict:not(.none)")).to_have_count(2, timeout=120000)
            assert len(second.evaluate("fetch('/api/library?project=*').then((r) => r.json())")["items"]) == 3  # none added
            assert not errors, errors
            b.close()
    finally:
        srv.shutdown()
        srv.server_close()


def test_word_addin_fixes_its_own_citations_and_comments_the_rest(tmp_path):
    """A document whose citations are Citrello's already: "Fix them" corrects the details found online (the year) and
    merges the same paper under two keys, with Track Changes on; what only the writer can fix (a [@Key] marker for a
    paper that isn't in the library) becomes a Word comment on that text."""
    import base64 as b64
    import docx
    from docx.oxml import parse_xml
    from docx.oxml.ns import nsdecls
    from playwright.sync_api import expect, sync_playwright
    from test_doccheck import TOPHAM, VETTERS

    def cc(items, shown):
        payload = {"citationID": "x" + shown[:3], "citationItems": [{"id": k, "itemData": dict(c, id=k)} for k, c in items],
                   "properties": {"noteIndex": 0}}
        tag = "CITRELLO_CITATION_v1_" + b64.b64encode(json.dumps(payload).encode()).decode()
        return parse_xml(f'<w:sdt {nsdecls("w")}><w:sdtPr><w:alias w:val="Citrello citation"/><w:tag w:val="{tag}"/></w:sdtPr>'
                         f'<w:sdtContent><w:r><w:t>{shown}</w:t></w:r></w:sdtContent></w:sdt>')
    old = dict(TOPHAM, issued={"date-parts": [[2016]]})  # a wrong year (Crossref says 2017)
    dup = dict(TOPHAM, title=TOPHAM["title"] + ".")       # the same paper under another key
    d = docx.Document()
    p = d.add_paragraph("Costs are high ")
    p._p.append(cc([("topham-a", old)], "(Topham, 2016)"))
    p.add_run(".")
    p = d.add_paragraph("Reviews agree ")
    p._p.append(cc([("topham-b", dup), ("vetters", VETTERS)], "(Topham, 2016; Vetters, 2024)"))
    p.add_run(".")
    d.add_paragraph("Claude wrote this [@Nobody2020].")
    path = str(tmp_path / "own.docx")
    d.save(path)
    email = f"wordfix-{int(time.time())}@example.com"
    shots = os.environ.get("CITRELLO_E2E_SHOTS") or str(tmp_path)
    save_cloud_copy(email)
    errors = []
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        page = b.new_page(viewport={"width": 360, "height": 1000}, device_scale_factor=2)
        page.route("https://officeapis.public.onecdn.static.microsoft/**", lambda r: r.fulfill(path=MOCK, content_type="text/javascript"))
        page.on("pageerror", lambda e: errors.append(str(e)))
        controls = lambda: page.evaluate("__doc.controls()")  # noqa: E731
        page.goto(f"{BASE}/word/taskpane.html?bridge={urllib.parse.quote(B.bc.BRIDGE)}")
        page.evaluate("d => __doc.load(d)", word_document(path))
        sign_in(page, email)
        expect(page.locator("#opening")).to_contain_text("Checking your document", timeout=60000)  # from the first moment
        expect(page.locator("#opStep li.on")).to_have_count(1)
        page.screenshot(path=os.path.join(shots, "word-card-checking.png"))
        card = page.locator("#doc")
        expect(card).to_contain_text("Citrello can fix", timeout=180000)
        expect(card).to_contain_text(re.compile("merge 1 duplicate", re.I))
        op = page.locator("#opening")                                                # what was found, on top, by kind
        expect(op.locator(".canfix")).to_contain_text("Citrello can fix")
        expect(op).to_contain_text("1 to check")
        expect(op.locator(".k-orange")).to_contain_text("citation with no matching paper")
        expect(page.locator("#tip")).to_be_hidden()                                  # not said twice
        page.screenshot(path=os.path.join(shots, "word-card-problems.png"))
        page.click("#opClose")
        expect(page.locator("#tip")).to_contain_text("Citrello can fix")              # closed: one line stays
        page.click("#gear"); page.click("#openDoc")
        expect(page.locator("#docNotes")).to_be_visible()
        page.screenshot(path=os.path.join(shots, "word-fix-them.png"))
        # "Show me" goes to it in the text
        page.locator("#docBody li", has_text="Nobody2020").locator("button").click()
        page.wait_for_timeout(600)
        assert page.evaluate("__doc.before()").endswith("Claude wrote this ")
        expect(card).to_be_visible()                                               # the list stays

        page.click("#docFix")
        page.click("#opGo")
        expect(op).to_contain_text("Fixed", timeout=60000)
        cits = [c for c in controls() if c["tag"].startswith("CITRELLO_CITATION_v1_")]
        ids = [[ci["id"] for ci in json.loads(b64.b64decode(c["tag"][len("CITRELLO_CITATION_v1_"):]))["citationItems"]] for c in cits]
        assert ids == [["topham-a"], ["topham-a", "vetters"]]                       # merged under one key
        assert "2017" in cits[0]["text"] and "2016" not in cits[0]["text"]          # the year from Crossref
        assert "TrackAll" in page.evaluate("__doc.trackLog")
        # the document had no reference list: one is added at the end, under a heading
        expect(op).to_contain_text("Reference list added at the end")
        expect(op).to_contain_text("1 citation needs you")
        expect(op).not_to_contain_text("more thing")                                 # the same one isn't counted twice
        assert {"text": "References", "style": "Heading1"} in page.evaluate("__doc.added()")
        bib = [c for c in controls() if c["tag"] == "CITRELLO_BIBLIOGRAPHY"]
        assert len(bib) == 1 and "Topham" in bib[0]["text"] and "Vetters" in bib[0]["text"]

        page.click("#gear"); page.click("#openDoc")
        page.click("#docNotes")
        expect(card).to_contain_text("Added 1 comment", timeout=30000)
        comments = page.evaluate("__doc.comments")
        assert comments[0]["on"] == "[@Nobody2020" and "isn't in your library" in comments[0]["text"]
        page.click("#docNotes")                                                      # again: no second copy
        expect(card).to_contain_text("No new comments. 1 was there already", timeout=30000)
        page.screenshot(path=os.path.join(shots, "word-comments.png"))
        assert not errors, errors
        b.close()


def test_word_addin_claims_in_a_paper_being_reviewed(tmp_path):
    """A reviewer opens a paper to check its claims: clicking a citation, adding the cited paper's PDF and Claude's check
    all work, while the document and the library stay exactly as they were."""
    import docx
    import anthropic_mock
    from playwright.sync_api import expect, sync_playwright
    from test_doccheck import VETTERS, add_field, csl_field, make_pdf
    from test_sources import PAPER
    srv = anthropic_mock.start()
    email = f"wordreview-{int(time.time())}@example.com"
    shots = os.environ.get("CITRELLO_E2E_SHOTS") or str(tmp_path)
    token = save_cloud_copy(email)
    paper = {"id": "z1", "type": "article-journal", "title": "Cable recovery at the end of a wind farm",
             "author": [{"family": "Nash", "given": "Ida"}], "issued": {"date-parts": [[2019]]}, "container-title": "Energy Notes"}
    d = docx.Document()
    p = d.add_paragraph("Removing the export cables accounted for most of the decommissioning cost ")
    add_field(p, csl_field([paper], zotero=True), "(Nash 2019)")
    p.add_run(".")
    p = d.add_paragraph("It was reviewed ")
    add_field(p, csl_field([VETTERS], zotero=True), "(Vetters 2024)")
    p.add_run(".")
    path = str(tmp_path / "review.docx")
    d.save(path)
    pdf = tmp_path / "nash.pdf"
    make_pdf(str(pdf), [[paper["title"]] + [x for x in PAPER.split("\n") if x][:30]])
    errors = []
    try:
        with sync_playwright() as pw:
            b = pw.chromium.launch()
            page = b.new_page(viewport={"width": 360, "height": 900}, device_scale_factor=2)
            page.route("https://officeapis.public.onecdn.static.microsoft/**", lambda r: r.fulfill(path=MOCK, content_type="text/javascript"))
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(f"{BASE}/word/taskpane.html?bridge={urllib.parse.quote(B.bc.BRIDGE)}")
            page.evaluate("d => __doc.load(d)", word_document(path))
            sign_in(page, email)
            op = page.locator("#opening")
            expect(op).to_contain_text("Check a claim", timeout=180000)
            before = page.evaluate("[__doc.text(), __doc.controls().length]")
            page.click("#opClaim")                                                   # goes to a citation
            page.click("#claimCheck", timeout=10000)
            expect(page.locator("#claimOut .verdict.none")).to_contain_text("No full text found", timeout=60000)
            with page.expect_file_chooser() as fc:
                page.locator("#claimOut button", has_text="Add its PDF").click()
            fc.value.set_files(str(pdf))
            expect(page.locator("#claimOut .verdict.supports")).to_contain_text("Supports it", timeout=60000)
            expect(page.locator("#curList")).to_contain_text("Add to my library")    # still theirs to decide
            page.screenshot(path=os.path.join(shots, "word-review-claim.png"))
            page.wait_for_timeout(3000)                                              # (the cloud copy is saved meanwhile)
            saved = cloud_library(token)
            assert len(saved["items"]) == 3 and not any("Cable recovery" in i["csl"]["title"] for i in saved["items"])
            assert page.evaluate("[__doc.text(), __doc.controls().length]") == before
            page.locator("#curList button", has_text="Add to my library").click()    # added by hand: its text comes along
            expect(page.locator("#curList")).to_contain_text("In your library", timeout=20000)
            for _ in range(30):
                saved = cloud_library(token)
                if len(saved["items"]) == 4:
                    break
                time.sleep(1)
            new = next(i for i in saved["items"] if "Cable recovery" in i["csl"]["title"])
            assert new["fulltext"]["words"] and not saved.get("checking")
            assert not errors, errors
            b.close()
    finally:
        srv.shutdown()
        srv.server_close()


def test_word_addin_claim_supported_by_an_open_access_paper(tmp_path):
    """Someone new, with nothing in their library: Find another reference reads open-access papers. The first searches give
    a paper about something else, so it searches again with other words, finds one, and shows its exact words; all of it
    costs 8 credits once. The paper is cited without touching the library, and added to it only with its own button."""
    import anthropic_mock
    import open_papers_mock
    from playwright.sync_api import expect, sync_playwright
    srv = anthropic_mock.start()
    anthropic_mock.SEEN.clear()
    email = f"wordopen-{int(time.time())}@example.com"
    shots = os.environ.get("CITRELLO_E2E_SHOTS") or str(tmp_path)
    token = save_cloud_copy(email, {"projects": [], "items": [dict(LIBRARY["items"][0])]})  # one paper, without its text
    errors = []
    try:
        with sync_playwright() as pw:
            b = pw.chromium.launch()
            page = b.new_page(viewport={"width": 360, "height": 900}, device_scale_factor=2)
            page.route("https://officeapis.public.onecdn.static.microsoft/**", lambda r: r.fulfill(path=MOCK, content_type="text/javascript"))
            seen = open_papers_mock.install(page, tmp_path)
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(f"{BASE}/word/taskpane.html?bridge={urllib.parse.quote(B.bc.BRIDGE)}")
            page.evaluate("d => __doc.load(d)", word_document(blank_docx(tmp_path)))
            sign_in(page, email)
            expect(page.locator("#libInfo")).to_contain_text("1 reference", timeout=60000)
            page.evaluate("__doc.type('Removing the export cables was the largest part of the decommissioning cost ')")
            page.locator("#results button:has-text('Cite')").first.click()
            page.wait_for_function("__doc.controls().length === 1 && !__doc.controls()[0].text.includes('[citation]')", timeout=30000)
            page.evaluate("__doc.clickControl(0)")
            had = page.evaluate("__doc.controls()[0].text")
            page.click("#findAnother", timeout=10000)
            v = page.locator("#claimOut .verdict")
            expect(v).to_have_count(1, timeout=90000)
            expect(v).to_contain_text("Porter & Wells 2022: ✓ Supports it")
            expect(v.locator("q")).to_contain_text("Removing the export cables was the largest part of the decommissioning cost")
            expect(v).to_contain_text("Open access, from the full text")
            expect(v.locator("a")).to_have_attribute("href", "https://doi.org/10.5555/open.cables")
            expect(page.locator("#credits")).to_have_text("92 credits")                # paid once, for both rounds
            assert len(seen["searches"]) == 4 and seen["pdfs"] == ["10.5555/open.birds", "10.5555/open.cables"]
            page.screenshot(path=os.path.join(shots, "word-open-access.png"))

            page.locator("#claimOut button", has_text="Use instead").click()
            page.wait_for_function("__doc.controls().some((c) => c.text.includes('Porter'))", timeout=30000)
            assert page.evaluate("__doc.controls().length") == 1 and page.evaluate("__doc.controls()[0].text") != had
            page.evaluate("__doc.clickControl(0)")
            add = page.locator("#curList button", has_text="Add to my library")
            expect(add).to_be_visible(timeout=10000)
            expect(page.locator("#curList")).to_contain_text("Costs of clearing an offshore site")
            page.screenshot(path=os.path.join(shots, "word-open-cited.png"))
            page.wait_for_timeout(3000)                                               # (the cloud copy is saved meanwhile)
            assert len(cloud_library(token)["items"]) == 1                            # the library is the person's choice
            page.click("#claimCheck")                                                 # its text is here already
            expect(page.locator("#claimOut .verdict.supports")).to_be_visible(timeout=60000)
            add.click()
            expect(add).to_have_count(0, timeout=20000)
            for _ in range(30):
                items = cloud_library(token)["items"]
                if len(items) == 2:
                    break
                time.sleep(1)
            new = next(i for i in items if "clearing an offshore" in i["csl"]["title"])
            assert new["fulltext"]["words"] and new["csl"]["issue"] == "2"            # with the publisher's details
            assert not errors, errors
            b.close()
    finally:
        srv.shutdown()
        srv.server_close()


def test_word_addin_claim_whose_paper_isnt_online(tmp_path):
    """A paper the check doesn't find online is the most serious thing it can say: it has a warning, "Show me" opens its
    citation with what to do, another paper is found in the library (paid once) and takes its place. It's left out when the
    document's papers are added to the library with the tick."""
    import docx
    import anthropic_mock
    from playwright.sync_api import expect, sync_playwright
    from test_doccheck import VETTERS, add_field, csl_field
    from test_sources import PAPER
    srv = anthropic_mock.start()
    anthropic_mock.SEEN.clear()
    email = f"wordmissing-{int(time.time())}@example.com"
    shots = os.environ.get("CITRELLO_E2E_SHOTS") or str(tmp_path)
    lib = {"projects": [], "items": [dict(i) for i in LIBRARY["items"]]}
    for it in lib["items"]:
        if it["key"] == "topham2017":
            it["fulltext"] = {"words": len(PAPER.split()), "source": "pdf", "added": "2026-11-01"}
    token = save_cloud_copy(email, lib, {"topham2017.txt": PAPER})
    nash = {"id": "z1", "type": "article-journal", "title": "Cable recovery at the end of a wind farm", "DOI": "10.5555/citrello.test.cables",
            "author": [{"family": "Nash", "given": "Ida"}], "issued": {"date-parts": [[2019]]}, "container-title": "Energy Notes"}
    d = docx.Document()
    p = d.add_paragraph("Removing the export cables accounted for most of the decommissioning cost ")
    add_field(p, csl_field([nash, VETTERS], zotero=True), "(Nash 2019; Vetters 2024)")
    p.add_run(".")
    d.add_paragraph("Claude wrote this [@Nobody2020] and this [@Someone2019].")
    path = str(tmp_path / "missing.docx")
    d.save(path)
    errors = []
    judged = lambda: sum("messages" in x["body"] for x in anthropic_mock.SEEN)  # noqa: E731
    try:
        with sync_playwright() as pw:
            b = pw.chromium.launch()
            page = b.new_page(viewport={"width": 360, "height": 900}, device_scale_factor=2)
            page.route("https://officeapis.public.onecdn.static.microsoft/**", lambda r: r.fulfill(path=MOCK, content_type="text/javascript"))
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(f"{BASE}/word/taskpane.html?bridge={urllib.parse.quote(B.bc.BRIDGE)}")
            page.evaluate("d => __doc.load(d)", word_document(path))
            sign_in(page, email)
            op = page.locator("#opening")
            expect(op).to_contain_text("3 to check", timeout=180000)
            expect(op.locator(".kinds li")).to_have_count(2)                          # one line for each kind
            expect(op.locator(".k-red")).to_contain_text("1⚠ reference not found online")
            expect(op.locator(".k-orange")).to_contain_text("2citations with no matching paper")
            expect(op).to_contain_text("1 isn't in it yet. 1 not found online is left out")
            page.screenshot(path=os.path.join(shots, "word-kinds.png"))
            page.click("#opAll")
            expect(page.locator("#doc .kg")).to_have_count(2)
            expect(page.locator("#doc .k-red [data-find]")).to_contain_text("Find another (8 credits)")
            page.screenshot(path=os.path.join(shots, "word-kinds-all.png"))
            page.click("#back")

            page.click("#opening .k-red [data-kind]")                                 # its citation, and what to do
            expect(page.locator("#missingBox")).to_contain_text("Nash (2019) wasn't found online", timeout=10000)
            expect(page.locator("#missingBox a")).to_have_attribute("href", re.compile("scholar.google.com.*Cable%20recovery"))
            page.screenshot(path=os.path.join(shots, "word-not-online.png"))
            page.click("#missingFind")
            expect(page.locator("#claimOut .verdict")).to_contain_text("Supports it", timeout=60000)
            expect(page.locator("#claimOut")).to_contain_text("you won't pay again")
            paid = judged()
            page.click("#foundEdit")
            expect(page.locator("#opLib")).not_to_be_checked()                        # the library is the person's choice
            page.check("#opLib")
            page.screenshot(path=os.path.join(shots, "word-library-tick.png"))
            page.click("#opGo")
            expect(op).to_contain_text("1 paper added to your library", timeout=60000)
            page.screenshot(path=os.path.join(shots, "word-fixed-kinds.png"))

            page.click("#opening .k-red [data-kind]")
            page.click("#missingFind", timeout=10000)
            use = page.locator("#claimOut button", has_text="Use instead of Nash (2019)")
            expect(use).to_be_visible(timeout=20000)
            assert judged() == paid                                                   # what was found is kept
            page.screenshot(path=os.path.join(shots, "word-use-instead.png"))
            use.click()
            page.wait_for_function("__doc.controls()[0].text.includes('Topham')", timeout=30000)
            text = page.evaluate("__doc.controls()[0].text")
            assert "Vetters" in text and "Nash" not in text
            expect(page.locator("#missingBox")).to_be_hidden()
            if page.locator("#back").is_visible():
                page.click("#back")
            expect(op.locator(".k-red")).to_have_count(0)                             # dealt with
            for _ in range(30):
                titles = [i["csl"]["title"] for i in cloud_library(token)["items"]]
                if len(titles) == 4:
                    break
                time.sleep(1)
            assert len(titles) == 4 and not any("Cable recovery" in t for t in titles)
            assert not errors, errors
            b.close()
    finally:
        srv.shutdown()
        srv.server_close()


def test_word_addin_try_it_without_an_account(tmp_path):
    """No account: "Try it with sample papers" opens the panel with six real papers to cite (and the document check);
    Claude's checks ask to sign in; signing in replaces the samples with the person's own library."""
    from playwright.sync_api import expect, sync_playwright
    email = f"worddemo-{int(time.time())}@example.com"
    save_cloud_copy(email)
    errors = []
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        page = b.new_page(viewport={"width": 360, "height": 1000}, device_scale_factor=2)
        page.route("https://officeapis.public.onecdn.static.microsoft/**", lambda r: r.fulfill(path=MOCK, content_type="text/javascript"))
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(f"{BASE}/word/taskpane.html?bridge={urllib.parse.quote(B.bc.BRIDGE)}")
        page.evaluate("d => __doc.load(d)", word_document(blank_docx(tmp_path)))
        expect(page.locator("#tryDemo")).to_be_visible(timeout=LOAD)
        page.click("#tryDemo")
        expect(page.locator("#demoBar")).to_contain_text("Sample papers", timeout=60000)
        expect(page.locator("#results li")).to_have_count(6, timeout=30000)
        expect(page.locator("#libInfo")).to_contain_text("6 sample papers")
        expect(page.locator("#doc")).to_contain_text("No citations in this document yet", timeout=60000)
        page.evaluate("__doc.type('DNA is a double helix ')")
        page.fill("#q", "nucleic")
        expect(page.locator("#results li")).to_have_count(1)
        expect(page.locator("#results li")).to_contain_text("Watson")
        page.click("#results button:has-text('Cite')")
        page.wait_for_function("__doc.controls().length === 1 && __doc.controls()[0].text.includes('Watson')", timeout=30000)
        expect(page.locator("#demoBar")).to_contain_text("Sign in free to cite your own papers")
        page.screenshot(path=os.path.join(os.environ.get("CITRELLO_E2E_SHOTS") or str(tmp_path), "word-demo.png"))
        page.click("#tipGo")                                                         # the reference list, at the end
        page.wait_for_function("__doc.controls().some(c => c.tag === 'CITRELLO_BIBLIOGRAPHY' && c.text.includes('Watson'))", timeout=30000)
        # Claude's checks need an account
        page.evaluate("__doc.clickControl(0)")
        expect(page.locator("#credits")).to_have_text("100 free credits", timeout=10000)
        page.click("#claimCheck")
        expect(page.locator("#claimOut")).to_contain_text("needs a free Citrello account")
        # signing in: the person's own library replaces the samples
        page.click("#needSignIn")
        page.fill("#siEmail", email)
        page.click("#siSend")
        expect(page.locator("#siStep2")).to_be_visible(timeout=30000)
        page.fill("#siCode", B.bc.start_sign_in(email)["dev_code"])
        page.click("#siVerify")
        expect(page.locator("#libInfo")).to_contain_text("3 references in your library", timeout=60000)
        # back at the citation that was being checked, ready to check it; Back stays at home, also once the document
        # has been read again
        expect(page.locator("#pgCite")).to_be_visible()
        expect(page.locator("#claimOut")).not_to_contain_text("needs a free Citrello account")
        page.click("#back")
        expect(page.locator("#pgHome")).to_be_visible()
        expect(page.locator("#demoBar")).to_be_hidden()
        page.wait_for_function("!/Reading|Checking/.test(document.getElementById('doc').textContent)", timeout=60000)
        page.wait_for_timeout(1000)
        expect(page.locator("#pgHome")).to_be_visible()
        expect(page.locator("#results li")).to_have_count(3, timeout=30000)
        assert not errors, errors
        b.close()


def test_word_addin_shows_small_numbers_in_titles(tmp_path):
    """A title from Crossref ("CsPbI <sub>3</sub>") shows a small 3, not the tags; other markup stays text."""
    from playwright.sync_api import expect, sync_playwright
    email = f"wordsub-{int(time.time())}@example.com"
    save_cloud_copy(email, {"projects": [], "items": [
        item("cheng2024", "Exchange of CsPbI <sub>3</sub> Dots <img src=x onerror=alert(1)>", [("Cheng", "Li")], 2024, "ACS Nano")]})
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        page = b.new_page(viewport={"width": 360, "height": 700})
        page.route("https://officeapis.public.onecdn.static.microsoft/**", lambda r: r.fulfill(path=MOCK, content_type="text/javascript"))
        page.goto(f"{BASE}/word/taskpane.html?bridge={urllib.parse.quote(B.bc.BRIDGE)}")
        page.evaluate("d => __doc.load(d)", word_document(blank_docx(tmp_path)))
        sign_in(page, email)
        t = page.locator("#results li .t")
        expect(t.locator("sub")).to_have_text("3", timeout=60000)
        expect(t).to_have_text("Exchange of CsPbI3 Dots <img src=x onerror=alert(1)>")
        assert page.locator("#results img").count() == 0
        b.close()
