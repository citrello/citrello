"""citrello.app/word: how to add it from Microsoft's store and on university laptops, and one page per Word (web, Windows, Mac) with the steps by hand and what to do
when something goes wrong (add-ins greyed out above all)."""
import os
import re

WORD = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "site", "public", "word")


def read(name):
    with open(os.path.join(WORD, name), encoding="utf-8") as f:
        return f.read()


def test_the_store_comes_first_then_the_way_for_university_laptops():
    """Citrello is in Microsoft's add-in store since 23 Dec 2026. Where a university turns add-ins off, the page says
    how to get the store back: a personal email inside Word (Armin found it works; the by-hand pages stay at their
    addresses)."""
    html = read("index.html")
    assert "Coming soon" not in html and html.index('id="add"') < html.index('id="blocked"')
    assert "blocked for you" in html and "university email" in html and "personal email" in html and "optional connected experiences" in html and "/word/windows" not in html and "/word/mac" not in html
    for slug in ("web", "windows", "mac"):
        assert 'href="/word/#add"' in read(slug + ".html")


def test_each_word_has_steps_and_help():
    for slug in ("web", "windows", "mac"):
        html = read(slug + ".html")
        assert 'class="wd-steps"' in html and 'class="steps' not in html  # the home page's numbering is not reused
        assert "/word/manifest.xml" in html  # the add-in file (Windows: in the PowerShell line)
        assert "greyed out" in html and "How do I remove it?" in html and 'href="/word/"' in html
    win = read("windows.html")
    assert re.search(r"WEF\\Developer -Name Citrello -Value \$f", win)  # the line that works when add-ins are off


def test_panel_loads_office_js_from_microsofts_current_address():
    """Microsoft's store requires the Microsoft-hosted Office.js at its current address (certification, Dec 2026)."""
    html = read("taskpane.html")
    assert '<script src="https://officeapis.public.onecdn.static.microsoft/1/office.js"></script>' in html
    assert "appsforoffice.microsoft.com" not in html
