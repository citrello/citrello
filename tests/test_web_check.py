"""citrello.app's paper checker, end to end in a real browser (needs internet for Pyodide): the home page's box, the
preview on /check, and "See all results", which opens the app on the same paper (fixing it asks to sign in).

  python packaging/build_web_check.py
  (cd site/public && python -m http.server 8099) &
  CITRELLO_WEB_CHECK=http://localhost:8099 pytest tests/test_web_check.py
"""
import os
import sys

import pytest

BASE = os.environ.get("CITRELLO_WEB_CHECK")
pytestmark = pytest.mark.skipif(not BASE, reason="needs the site served locally and internet (set CITRELLO_WEB_CHECK)")


def make_papers(tmp_path):
    sys.path.insert(0, os.path.dirname(__file__))
    import test_doccheck as T
    import docx
    d = docx.Document()
    p = d.add_paragraph("Decommissioning is costly ")
    T.add_field(p, T.csl_field([T.TOPHAM], zotero=True))
    p = d.add_paragraph("and reviewed ")
    T.add_field(p, T.csl_field([T.VETTERS, dict(T.TOPHAM, id="t2")], zotero=True))
    path = str(tmp_path / "paper.docx")
    d.save(path)
    pdf = str(tmp_path / "paper.pdf")
    T.make_pdf(pdf, [["Costs are underestimated [1] and planning matters [4]."],
                     ["References", "[1] Topham, E. and McMillan, D. (2017). Sustainable decommissioning of an",
                      "offshore wind farm. Renewable Energy, 102, pp.470-480.",
                      "[2] Burton, T. and Jenkins, N. (2011). Wind Energy Handbook. Wiley, Chichester."]])
    return path, pdf


def test_check_from_the_home_page_to_the_app(tmp_path):
    from playwright.sync_api import expect, sync_playwright
    path, pdf = make_papers(tmp_path)
    shots = os.environ.get("CITRELLO_E2E_SHOTS") or str(tmp_path)
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        page = b.new_page(viewport={"width": 1280, "height": 900})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(BASE.rstrip("/") + "/")
        page.set_input_files("#homeFile", path)  # the home page's box: the paper goes to /check, in this browser
        page.wait_for_url("**/check*", timeout=30000)
        res = page.locator("#result")
        expect(res).to_contain_text("listed more than once", timeout=300000)
        expect(page.locator("#result > ul.iss li")).not_to_have_count(0)
        assert page.locator("#result > ul.iss li").count() <= 3  # a preview: the rest is in the app (a glimpse, blurred)
        page.screenshot(path=os.path.join(shots, "web-check-preview.png"), full_page=True)
        page.click("#openApp")
        page.wait_for_url("**/app/**", timeout=30000)
        page.wait_for_selector("#webCover", state="detached", timeout=300000)
        expect(page.locator("#chkFix")).to_be_visible(timeout=300000)  # the same paper, all the results
        expect(page.locator("#tab-home")).to_contain_text("listed more than once")
        expect(page.locator("#welcome")).to_be_hidden()
        page.click("#chkFix")  # fixing the paper: sign in first (free)
        expect(page.locator("#signinDlg")).to_be_visible()
        expect(page.locator("#siLead")).to_contain_text("fix your paper")
        assert not errors, errors
        b.close()


def test_check_a_pdf_on_the_check_page(tmp_path):
    from playwright.sync_api import expect, sync_playwright
    _, pdf = make_papers(tmp_path)
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        page = b.new_page(viewport={"width": 1280, "height": 900})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(BASE.rstrip("/") + "/check.html")
        page.set_input_files("#file", pdf)
        expect(page.locator("#result")).to_contain_text("Cited but not in the reference list: [4]", timeout=300000)
        expect(page.locator("#openApp")).to_be_visible()
        assert not errors, errors
        b.close()


def test_check_my_claims_free_from_the_check_page(tmp_path):
    """Under the results: 'Then check your claims, free' with an example; its button carries the paper into the app,
    which checks it, goes to the claims and asks for a free account (100 credits)."""
    from playwright.sync_api import expect, sync_playwright
    path, _ = make_papers(tmp_path)
    shots = os.environ.get("CITRELLO_E2E_SHOTS") or str(tmp_path)
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        page = b.new_page(viewport={"width": 1280, "height": 900})
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(BASE.rstrip("/") + "/check.html")
        box = page.locator("#claimsBox")
        expect(box).to_contain_text("100 free credits")  # said before any check too
        expect(box.locator(".example")).to_contain_text("Partly supported")
        page.set_input_files("#file", path)
        expect(page.locator("#result")).to_contain_text("listed more than once", timeout=300000)
        # right under the results now
        assert page.evaluate("document.getElementById('result').nextElementSibling.id") == "claimsBox"
        page.screenshot(path=os.path.join(shots, "web-check-claims.png"), full_page=True)
        page.click("#claimsGo")
        page.wait_for_url("**/app/**", timeout=30000)
        page.wait_for_selector("#webCover", state="detached", timeout=300000)
        expect(page.locator("#chkSrcPanel")).to_be_visible(timeout=300000)
        expect(page.locator("#signinDlg")).to_be_visible(timeout=60000)
        expect(page.locator("#siLead")).to_contain_text("100 free credits")
        expect(page.locator("#welcome")).to_be_hidden()
        assert not errors, errors
        b.close()
