"""The website's static pages (site/public): every page's menu reaches the research map, and that page has what
search engines and link previews read (title, description, canonical address, images that exist)."""
import glob
import os
import re

PUBLIC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "site", "public")


def test_every_menu_links_the_research_map():
    pages = [p for p in glob.glob(os.path.join(PUBLIC, "*.html")) + [os.path.join(PUBLIC, "word", "index.html")]
             if 'aria-label="Main"' in open(p, encoding="utf-8").read()]
    assert len(pages) >= 10
    for p in pages:
        s = open(p, encoding="utf-8").read()
        assert s.count('href="/research-map"') == 2, p  # the menu and the footer


def test_research_map_page():
    s = open(os.path.join(PUBLIC, "research-map.html"), encoding="utf-8").read()
    assert re.search(r"<title>[^<]*[Rr]esearch map[^<]*</title>", s)
    assert '<meta name="description"' in s and '<link rel="canonical" href="https://citrello.app/research-map">' in s
    assert '"@type":"FAQPage"' in s
    for src in re.findall(r'src="/(img/[^"]+)"', s):
        assert os.path.isfile(os.path.join(PUBLIC, src)), src
    assert all(' alt="' in tag for tag in re.findall(r"<img[^>]+>", s))
    assert "Refcite" not in s


def test_no_page_sends_people_to_the_download():
    """People should use the web app: no page links the desktop download (the page stays for the desktop app's own
    update button, out of search results)."""
    pages = [p for p in glob.glob(os.path.join(PUBLIC, "**", "*.html"), recursive=True)
             if not os.path.relpath(p, PUBLIC).startswith(("app" + os.sep, "check-py" + os.sep))]
    for p in pages:
        assert 'href="/download' not in open(p, encoding="utf-8").read(), p
    dl = open(os.path.join(PUBLIC, "download.html"), encoding="utf-8").read()
    assert 'content="noindex"' in dl and 'href="/app/"' in dl
    assert "citrello.app/download" not in open(os.path.join(PUBLIC, "sitemap.xml"), encoding="utf-8").read()


def test_home_page_checks_come_first_then_the_ai():
    """The home page opens with the box and its two checks (references free, claims with the free credits); the AI
    part comes after them."""
    s = open(os.path.join(PUBLIC, "index.html"), encoding="utf-8").read()
    order = [s.index(x) for x in ("<h1>", 'id="homeFile"', "Check references</b>", "Check claims</b>", "100 free credits",
                                  'id="in-your-ai"', 'id="ai"')]
    assert order == sorted(order)
    assert 'href="/claim-checker"' in s
