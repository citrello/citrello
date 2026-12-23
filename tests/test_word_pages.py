"""citrello.app/word: how to add Citrello from Microsoft's store, what to do when the store is blocked, and short answers."""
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


def test_one_word_page_and_no_old_instructions():
    """The by-hand pages (PowerShell, uploading the add-in file) are gone; their addresses lead to the one page."""
    for slug in ("web", "windows", "mac"):
        assert not os.path.exists(os.path.join(WORD, slug + ".html"))
    with open(os.path.join(WORD, "..", "_redirects"), encoding="utf-8") as f:
        assert {ln.split()[0] for ln in f if ln.startswith("/")} == {"/word/web", "/word/windows", "/word/mac"}
    old = re.compile(r"PowerShell|Upload My Add-in|word/(web|windows|mac)\b|by hand →|Word tab|Coming soon to Microsoft")
    for folder, _, files in os.walk(os.path.join(WORD, "..")):
        if os.path.basename(folder) in ("app", "check-py", "py"):
            continue
        for name in files:
            if name.endswith((".html", ".xml")):
                with open(os.path.join(folder, name), encoding="utf-8") as f:
                    assert not old.search(f.read()), name
    assert "How do I remove it?" in read("index.html")


def test_panel_loads_office_js_from_microsofts_current_address():
    """Microsoft's store requires the Microsoft-hosted Office.js at its current address (certification, Dec 2026)."""
    html = read("taskpane.html")
    assert '<script src="https://officeapis.public.onecdn.static.microsoft/1/office.js"></script>' in html
    assert "appsforoffice.microsoft.com" not in html
