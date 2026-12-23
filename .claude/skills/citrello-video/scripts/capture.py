#!/usr/bin/env python3
"""Fresh screenshots of every Citrello screen for the tutorials -> assets/screens/*.webp and screens.json.

Run from the repository after the product changes (Claude does this in a cloud session; needs Playwright, a local
bridge on 8787 and the built site on 8099, see CLAUDE.md "Commands"):
  python .claude/skills/citrello-video/scripts/capture.py [site] [app] [claims] [word]      # no names = all four

screens.json keeps, for each picture, its size and "spots": the rectangles of the buttons and results on it, in the
picture's own pixels, which tutorial.py uses to zoom and to move the cursor.
Papers, checks and the research map are real (Crossref and OpenAlex answer). Claude's answers are NOT: the local
bridge has a pretend Claude, so those pictures are stamped "LAYOUT ONLY" and must be recorded for real.
"""
import json
import os
import sys
import tempfile
import time
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "assets", "screens")
REPO = os.path.abspath(os.path.join(HERE, "..", "..", "..", ".."))
BASE, BRIDGE = "http://localhost:8099", "http://localhost:8787"
os.environ.setdefault("CITRELLO_BRIDGE_E2E", "1")
os.environ.setdefault("CITRELLO_WEB_CHECK", BASE)
os.environ.setdefault("CITRELLO_BRIDGE", BRIDGE)
sys.path[:0] = [REPO, os.path.join(REPO, "tests")]
W, H = 1440, 810
DOIS = """10.1016/j.renene.2016.10.066 10.1016/j.rser.2024.114486 10.1016/j.enpol.2019.01.072 10.1016/j.rser.2022.112580
10.1007/s11367-020-01793-x 10.1016/j.eiar.2020.106404 10.1007/s00170-020-06349-9 10.1016/j.jenvman.2021.112269
10.1016/j.rser.2018.08.041 10.1016/j.jclepro.2018.10.286 10.3390/en14071936 10.3390/en14175540""".split()
CLAIMS = [
    "Removing the foundations makes up nearly half of the total decommissioning cost [@topham2017].",
    "Leaving buried cables in place is usually the better option [@topham2017].",
    "Decommissioning takes longer than installing the wind farm [@topham2017].",
]


class Shots:
    def __init__(self, group):
        self.group, self.meta = group, {}

    def take(self, page, name, note, spots=None, layout_only=False, el=None):
        """One picture. spots: {name: selector or locator}; the ones that aren't visible are left out."""
        from PIL import Image, ImageDraw, ImageFont
        page.evaluate("document.fonts && document.fonts.ready")
        page.wait_for_timeout(500)
        scale = page.evaluate("devicePixelRatio")
        ox = oy = 0
        png = os.path.join(tempfile.gettempdir(), "shot.png")
        if el:
            box = page.locator(el).first.bounding_box()
            ox, oy = box["x"], box["y"]
            page.locator(el).first.screenshot(path=png)
        else:
            page.screenshot(path=png)
        im = Image.open(png).convert("RGB")
        found = {}
        for k, sel in (spots or {}).items():
            loc = page.locator(sel).first if isinstance(sel, str) else sel.first
            b = loc.bounding_box() if loc.count() and loc.is_visible() else None
            if not b:
                print("   no spot", k, "on", name)
                continue
            x, y = max(0, (b["x"] - ox) * scale), max(0, (b["y"] - oy) * scale)
            x2, y2 = min(im.width, (b["x"] - ox + b["width"]) * scale), min(im.height, (b["y"] - oy + b["height"]) * scale)
            if x2 - x > 4 and y2 - y > 4:
                found[k] = [round(v) for v in (x, y, x2 - x, y2 - y)]
            else:
                print("   spot off screen:", k, "on", name)
        if layout_only:
            d = ImageDraw.Draw(im)
            f = ImageFont.load_default(size=int(17 * scale))
            t = "LAYOUT ONLY: record this for real"
            w = d.textlength(t, font=f)
            d.rectangle([im.width - w - 24 * scale, 0, im.width, 30 * scale], fill=(200, 30, 30))
            d.text((im.width - w - 12 * scale, 4 * scale), t, font=f, fill="white")
        im.save(os.path.join(OUT, name + ".webp"), quality=86, method=6)
        self.meta[name] = {"group": self.group, "shows": note, "size": [im.width, im.height], "spots": found,
                           **({"layout_only": True} if layout_only else {})}
        print("  ", name, im.size, list(found))


# ---------------------------------------------------------------- real answers for the page (through this computer)
def real(route):
    """The page's questions to Crossref, doi.org and OpenAlex, asked from Python (the browser here has no internet)."""
    r = route.request
    cors = {"access-control-allow-origin": "*", "access-control-allow-headers": "*"}
    if r.method != "GET":
        return route.fulfill(status=204, headers=cors)
    import saved_lookups
    keep = saved_lookups.saved(saved_lookups.key_of(r.url, r.headers.get("accept", "")))  # Crossref's own answer, kept for the tests
    if keep:
        return route.fulfill(status=keep["status"], body=keep["body"], headers={**cors, "content-type": keep["type"] or "application/json"})
    for n in range(4):
        try:
            q = urllib.request.Request(r.url, headers={"Accept": r.headers.get("accept", "*/*"), "User-Agent": "citrello-screens/1.0"})
            with urllib.request.urlopen(q, timeout=40) as a:
                return route.fulfill(status=a.status, body=a.read(), headers={**cors, "content-type": a.headers.get("Content-Type", "application/json")})
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return route.fulfill(status=404, headers=cors, body="{}")
        except OSError:
            pass
        time.sleep(1 + n)
    return route.fulfill(status=503, headers=cors, body="{}")


def new_page(b, w=W, h=H, scale=2):
    ctx = b.new_context(viewport={"width": w, "height": h}, device_scale_factor=scale)
    for host in ("api.crossref.org", "doi.org", "api.openalex.org"):
        ctx.route(f"https://{host}/**", real)
    return ctx.new_page()


def tab(page, name):
    page.click(f'.side button.navb[data-tab="{name}"]')


def open_app(page, bridge=False):
    from test_web_app import skip_welcome
    page.goto(BASE + "/app/" + (f"?bridge={urllib.parse.quote(BRIDGE)}" if bridge else ""))
    page.wait_for_selector("#webCover", state="detached", timeout=240000)
    page.wait_for_timeout(400)
    return lambda: skip_welcome(page)


def add_text(page, key, text):
    assert page.evaluate("""async ([k, text]) => (await fetch('/api/clip/fulltext', {method: 'POST',
        headers: {'Content-Type': 'application/json', 'X-Key': k}, body: JSON.stringify({text})})).status""", [key, text]) == 200


# ---------------------------------------------------------------- the four groups
def site(b):
    s = Shots("site")
    page = new_page(b)
    for path, name, note, spots in [
        ("/", "site-home", "citrello.app, the first screen", {"headline": "h1"}),
        ("/check.html", "site-check", "The free reference checker on the website: no account", {"headline": "h1", "drop": "label:has(input[type=file])"}),
        ("/word/", "site-word", "How to get Citrello for Word", {"headline": "h1"}),
        ("/connect.html", "site-connect", "Connect Claude and ChatGPT", {"headline": "h1"}),
        ("/extension.html", "site-extension", "The browser extension", {"headline": "h1"}),
        ("/overleaf.html", "site-overleaf", "Citrello with Overleaf", {"headline": "h1"}),
        ("/research-map.html", "site-research-map", "The research map's page", {"headline": "h1"}),
        ("/pricing.html", "site-pricing", "Plans and prices", {"headline": "h1"}),
    ]:
        page.goto(BASE + path, wait_until="load")
        page.wait_for_timeout(1500)
        s.take(page, name, note, spots)
    page.context.close()
    return s.meta


def app(b):
    from playwright.sync_api import expect
    s = Shots("app")
    page = new_page(b)
    skip = open_app(page)
    s.take(page, "app-sign-up", "First visit: Google, an email code, or just looking",
           {"google": "#wGoogle", "email": "#welcome input[type=email]", "just-looking": "#wWebStart"})
    skip()
    tab(page, "home")
    s.take(page, "app-home", "Home: drop a paper, what Citrello does, setup",
           {"drop": "#chkDrop", "what-it-does": ".caps", "claims": ".cap.ai", "setup": "#setupCard", "library": "#homeLib"})

    # the library: an empty one, adding by DOI, import, then twelve real papers
    tab(page, "library")
    page.fill("#q", DOIS[0])
    expect(page.locator("#qAdd")).to_be_visible(timeout=20000)
    s.take(page, "app-add-by-doi", "Paste a DOI, a link or a reference in the search box",
           {"search": "#q", "add": "#qAddBtn"})
    page.fill("#q", "")
    page.click("#openImport")
    s.take(page, "app-import", "Import: a file, Zotero, Mendeley or EndNote",
           {"import": "#openImport", "zotero": '[data-guide="imp-zotero"]', "mendeley": '[data-guide="imp-mendeley"]',
            "endnote": '[data-guide="imp-endnote"]', "file": '[data-guide="imp-file"]'})
    page.click('[data-guide="imp-zotero"]')
    page.wait_for_timeout(600)
    s.take(page, "app-import-zotero", "The Zotero import, step by step", {"window": "#guide"})
    page.keyboard.press("Escape")
    page.click("#openImport")
    page.click("#openAdd")
    page.fill("#addText", "\n".join(DOIS))
    page.fill("#addProject", "Offshore wind review")
    s.take(page, "app-add-several", "Add several at once: one DOI, link or reference per line",
           {"open": "#openAdd", "text": "#addText", "project": "#addProject", "add": "#addGo"})
    page.click("#addGo")
    page.wait_for_function("document.querySelectorAll('#libRows > *').length >= 12", timeout=240000)
    page.wait_for_timeout(1500)
    page.click("#openAdd")
    page.locator("#libRows > *").nth(2).click()
    page.wait_for_timeout(800)
    s.take(page, "app-library", "The library: each paper checked online, its details on the right",
           {"list": "#libRows", "row": page.locator("#libRows > *").nth(2), "details": "#detail", "filters": "#libChips",
            "verify": "#verifyBtn", "projects": "#projNav"})
    tab(page, "papers")
    s.take(page, "app-full-texts", "Full texts: which papers have their text, and how to add the rest",
           {"how-many": ".ftsum", "ways": "#ftWays", "missing": "#ftMissingCard"})

    # check and fix the sample paper: six mistakes planted in it, found on the real Crossref
    tab(page, "home")
    page.evaluate("useSample()")
    expect(page.locator("#chkFixPanel")).to_be_visible(timeout=240000)
    page.wait_for_timeout(1500)
    page.evaluate("document.querySelector('#chkResult').scrollIntoView({block: 'start'}); window.scrollBy(0, -24)")
    s.take(page, "app-check-results", "A paper checked: problems grouped by kind",
           {"results": "#chkResult", "not-found": '.rgrp[data-grp="missing"]', "retracted": '.rgrp[data-grp="retracted"]',
            "twice": '.rgrp[data-grp="dup"]'})
    if page.locator('[data-grp-more="retracted"]').count():
        page.click('[data-grp-more="retracted"]')
        page.evaluate("document.querySelector('.rgrp[data-grp=\"retracted\"]').scrollIntoView({block: 'center'})")
        s.take(page, "app-check-retracted", "The details of one problem: a retracted paper",
               {"retracted": '.rgrp[data-grp="retracted"]', "details": '.rgrp[data-grp="retracted"] .det'})
    page.evaluate("document.querySelector('#chkCites').scrollIntoView({block: 'center'})")
    s.take(page, "app-check-citations", "Citations against the reference list", {"citations": "#chkCites"})
    page.evaluate("document.querySelector('#chkFixPanel').scrollIntoView({block: 'center'})")
    s.take(page, "app-check-fix", "What Citrello can fix for you, in the style you choose",
           {"fix": "#chkFixPanel", "style": "#chkStyle", "go": "#chkFix"})
    page.reload()
    page.wait_for_selector("#webCover", state="detached", timeout=240000)
    tab(page, "home")
    page.wait_for_timeout(1500)
    s.take(page, "app-recent-documents", "Recent documents: open a check again without waiting",
           {"recent": "#recentDocs", "drop": "#chkDrop"})
    page.click("#homeOverleaf")
    page.wait_for_timeout(600)
    s.take(page, "app-overleaf", "Overleaf: a private .bib link that stays up to date", {"window": "#ovlDlg", "make": "#ovlLinkMake"})
    page.click("#ovlClose")
    page.click("#acctBtn")
    page.click("#acctSettings")
    page.wait_for_timeout(600)
    page.evaluate("document.querySelector('#connCard').scrollIntoView({block: 'start'}); window.scrollBy(0, -24)")
    s.take(page, "app-connect", "Settings: connect Claude and ChatGPT",
           {"card": "#connCard", "claude": '#connCard [data-guide="claude"]', "chatgpt": '#connCard [data-guide="chatgpt"]'})

    # the research map: real people and papers from OpenAlex
    tab(page, "map")
    s.take(page, "app-map-start", "Research map: what it makes, and the button", {"make": "#mapMake"})
    page.click("#mapMake")
    expect(page.locator("#mapViz")).to_be_visible(timeout=400000)
    page.wait_for_timeout(2500)
    page.evaluate("document.querySelector('#mapViz').scrollIntoView({block: 'start'}); window.scrollBy(0, -16)")
    views = {"globe": '[data-mv-view=globe]', "constellation": '[data-mv-view=sky]', "list": '[data-mv-view=list]',
             "who": "#mvRole", "map": ".mv-body"}
    s.take(page, "app-map-globe", "The people in your field on a globe", views)
    page.click("[data-mv-view=sky]")
    page.wait_for_timeout(1200)
    s.take(page, "app-map-constellation", "The same people, by how close their work is to yours", views)
    page.evaluate("document.querySelector('#mapOut').scrollIntoView({block: 'start'}); window.scrollBy(0, -16)")
    s.take(page, "app-map-topics", "Your niche, and the papers you're missing", {"niche": "#mapOut"})
    if page.locator("[data-map-add]").count():
        page.evaluate("document.querySelector('[data-map-add]').scrollIntoView({block: 'center'})")
        s.take(page, "app-map-missing", "Much-cited papers missing from your library, with an Add button",
               {"add": "[data-map-add]"})
    page.context.close()
    return s.meta


def library_with_text():
    import re
    text = json.load(open(os.path.join(REPO, "site/public/word/samples-text.json"), encoding="utf-8"))["Topham2017"]["text"]
    return re.sub(r"[ \t]+", " ", text)


def claims(b):
    import docx
    import test_bridge_e2e as B
    import anthropic_mock
    from playwright.sync_api import expect
    s = Shots("claims")
    srv = anthropic_mock.start()
    try:
        email = f"screens-{int(time.time())}@example.com"
        tmp = tempfile.mkdtemp()
        bib, doc = os.path.join(tmp, "refs.bib"), os.path.join(tmp, "My literature review.docx")
        open(bib, "w").write("@article{topham2017, title={Sustainable decommissioning of an offshore wind farm}, author={Topham, Eva "
                             "and McMillan, David}, journal={Renewable Energy}, volume={102}, pages={470--480}, year={2017}, doi={10.1016/j.renene.2016.10.066}}\n")
        d = docx.Document()
        for c in CLAIMS:
            d.add_paragraph(c)
        d.save(doc)
        page = new_page(b)
        open_app(page, bridge=True)()
        tab(page, "library")
        page.click("#openImport")
        page.click('[data-guide="imp-file"]')
        page.set_input_files("#importFile", bib)
        expect(page.locator("#gResult")).to_contain_text("1 added", timeout=60000)
        page.keyboard.press("Escape")
        add_text(page, "topham2017", library_with_text())
        tab(page, "home")
        page.set_input_files("#chkFile", doc)
        src = page.locator("#chkSrc .src")
        expect(src).to_have_count(3, timeout=180000)
        page.evaluate("document.querySelector('#chkSrc').scrollIntoView({block: 'center'})")
        s.take(page, "claims-ready", "Your claims: each cited sentence with its paper, ready to check",
               {"claims": "#chkSrc", "first": src.nth(0), "check": src.nth(0).locator("[data-check]")})
        src.nth(0).locator("[data-check]").click()
        page.wait_for_timeout(500)
        if page.locator("#ftAccess").is_visible():
            page.click("#ftAccessGo")
        page.fill("#siEmail", email)
        s.take(page, "claims-sign-in", "Claude's checks need an account: an email code or Google", {"window": "#signinDlg"})
        page.click("#siSend")
        expect(page.locator("#siStep2")).to_be_visible(timeout=30000)
        page.fill("#siCode", B.bc.start_sign_in(email)["dev_code"])
        page.click("#siVerify")
        expect(src.nth(0)).to_contain_text("✓ Checked", timeout=90000)
        page.wait_for_timeout(1500)
        page.evaluate("document.querySelector('#chkSrc').scrollIntoView({block: 'center'})")
        s.take(page, "claims-checked", "A checked claim: the verdict and the paper's own words", {"first": src.nth(0), "claims": "#chkSrc"}, layout_only=True)
        page.context.close()
    finally:
        srv.stop()
    return s.meta


def word(b):
    import docx
    import test_word_addin_e2e as T
    from test_doccheck import TOPHAM, VETTERS, add_field, csl_field
    from playwright.sync_api import expect
    s = Shots("word")
    email = f"phd.student{int(time.time()) % 1000}@example.com"
    T.save_cloud_copy(email, lib={"projects": [], "items": [
        T.item("topham2017", "Sustainable decommissioning of an offshore wind farm", [("Topham", "Eva"), ("McMillan", "David")], 2017, "Renewable Energy"),
        T.item("jensen2019", "Recycling offshore wind farms at decommissioning stage", [("Jensen", "Purnima"), ("Purnell", "Phil"), ("Velenturf", "Anne")], 2019, "Energy Policy"),
        T.item("beauson2022", "The complex end-of-life of wind turbine blades: A review of the European context", [("Beauson", "Justine"), ("Laurent", "Alexis"), ("Rudolph", "David")], 2022, "Renewable and Sustainable Energy Reviews"),
    ]})
    tmp = tempfile.mkdtemp()
    d = docx.Document()
    p = d.add_paragraph("Removing the foundations is nearly half of the cost ")
    add_field(p, csl_field([TOPHAM], zotero=True), "(Topham 2017)")
    p.add_run(".")
    p = d.add_paragraph("The end-of-life options were reviewed recently ")
    add_field(p, csl_field([VETTERS], zotero=True), "(Vetters 2024)")
    p.add_run(".")
    d.add_paragraph("Blades are the hard part [@Beauson2021x].")
    d.add_heading("References", level=1)
    d.add_paragraph("Topham E (2017) Sustainable decommissioning of an offshore wind farm.")
    d.add_paragraph("Vetters J (2024) Sailing through end-of-life challenges.")
    old = os.path.join(tmp, "old.docx")
    d.save(old)

    def panel(path):
        page = new_page(b, 360, 720, 3)
        page.route("https://officeapis.public.onecdn.static.microsoft/**", lambda r: r.fulfill(path=T.MOCK, content_type="text/javascript"))
        page.goto(f"{BASE}/word/taskpane.html?bridge={urllib.parse.quote(BRIDGE)}")
        page.evaluate("d => __doc.load(d)", {**T.word_document(path), "url": "https://example.sharepoint.com/docs/Thesis%20chapter%202.docx?web=1"})
        return page
    page = panel(T.blank_docx(__import__("pathlib").Path(tmp)))
    expect(page.locator("#signin")).to_be_visible(timeout=240000)
    s.take(page, "word-sign-in", "The panel's first screen: sign in, or try it with sample papers", {"email": "#siEmail", "try": "#tryDemo"})
    T.sign_in(page, email)
    expect(page.locator("#results li")).to_have_count(3, timeout=60000)
    page.evaluate("__doc.type('Removing the foundations is nearly half of the cost ')")
    page.fill("#q", "decommissioning")
    page.wait_for_timeout(1200)
    s.take(page, "word-search-cite", "Search your library and press Cite", {"search": "#q", "cite": "#results button:has-text('Cite')", "settings": "#gear"})
    page.click("#results button:has-text('Cite')")
    page.wait_for_function("__doc.controls().length === 1 && __doc.controls()[0].text.includes('Topham')", timeout=30000)
    page.evaluate("__doc.type('. Blades are the hard part, as shown by Beauson et al.')")
    expect(page.locator("#suggest")).to_be_visible(timeout=15000)
    s.take(page, "word-suggest", "Type an author's name: Citrello offers the paper", {"suggestion": "#suggest", "cite": "#sugList button"})
    page.locator("#sugList button").first.click()
    page.wait_for_function("__doc.controls().length === 2", timeout=30000)
    page.wait_for_timeout(1500)
    s.take(page, "word-papers", "The papers this document cites come first; the line suggests the next step", {"document": "#docList", "tip": "#tip"})
    page.evaluate("__doc.clickControl(0)")
    expect(page.locator("#curList li")).to_have_count(1, timeout=10000)
    page.wait_for_timeout(800)
    s.take(page, "word-citation", "Click a citation: page number, check the claim, find another",
           {"paper": "#curList li", "check": "#citeFind button, #curList button:has-text('Check')", "find": "#findAnother, #citeFind"})
    page.click("#back")
    page.click("#gear")
    page.wait_for_timeout(800)
    s.take(page, "word-settings", "Settings: the style, the reference list, credits", {"style": "#style", "list": "#bib", "document": "#openDoc"})
    page.context.close()

    page = panel(old)
    T.sign_in(page, email)
    op = page.locator("#opening")
    # "word-checking" (the panel while it checks) goes by too fast here with saved answers: the picture there is kept
    kept = json.load(open(os.path.join(OUT, "screens.json")))["screens"].get("word-checking")
    if kept:
        s.meta["word-checking"] = kept
    expect(op).to_contain_text("You can also", timeout=180000)
    s.take(page, "word-open-existing", "After the check: what Citrello can fix, what needs you, and what else you can do. Nothing changes until you click",
           {"fix": "#opFix", "needs": "#opening .kinds", "claim": "#opClaim", "save": "#opSave"})
    page.click("#opFixSee")
    page.wait_for_timeout(800)
    s.take(page, "word-document-check", "See them: each correction, before anything is changed", {"list": "#doc .fixlist", "fix": "#docFix"})
    page.click("#back")
    page.click("#opFix")
    s.take(page, "word-before-fixing", "Before the text changes: what will happen. The library stays as it is unless you tick it", {"track": "#opTrack", "fix": "#opGo", "back": "#opLater"})
    page.click("#opGo")
    expect(op).to_contain_text("Fixed", timeout=90000)
    page.wait_for_timeout(3000)
    s.take(page, "word-fixed", "Fixed, with the changes tracked; saving its papers to the library is a separate button", {"done": "#opening", "save": "#opSave"})
    page.context.close()
    return s.meta


def main():
    from playwright.sync_api import sync_playwright
    os.makedirs(OUT, exist_ok=True)
    groups = {"site": site, "app": app, "claims": claims, "word": word}
    ask = [g for g in sys.argv[1:] if g in groups] or list(groups)
    index = os.path.join(OUT, "screens.json")
    old = json.load(open(index)) if os.path.exists(index) else {"screens": {}}
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        for g in ask:
            print(g)
            meta = groups[g](b)
            keep = {k: v for k, v in old["screens"].items() if v["group"] != g}
            for k in set(old["screens"]) - set(keep) - set(meta):
                if os.path.exists(os.path.join(OUT, k + ".webp")):
                    os.remove(os.path.join(OUT, k + ".webp"))
            old = {"taken": time.strftime("%Y-%m-%d"), "screens": {**keep, **meta}}
            json.dump(old, open(index, "w"), indent=1, ensure_ascii=False)
        b.close()


if __name__ == "__main__":
    main()
