"""The website's search pages (site/public): every address in sitemap.xml is a page that exists, with its own title,
description and canonical address, one H1, valid structured data, and internal links that lead to real files."""
import json
import os
import re

PUBLIC = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "site", "public")


def _file(path):
    """The file Cloudflare serves for an address on citrello.app (html_handling auto-trailing-slash)."""
    path = path.split("#")[0].split("?")[0].strip("/")
    for f in ([path + ".html", os.path.join(path, "index.html"), path] if path else ["index.html"]):
        if os.path.isfile(os.path.join(PUBLIC, f)):
            return os.path.join(PUBLIC, f)
    return None


def _sitemap():
    return re.findall(r"<loc>https://citrello\.app([^<]*)</loc>", open(os.path.join(PUBLIC, "sitemap.xml")).read())


def test_sitemap_pages_exist_and_are_unique():
    urls = _sitemap()
    assert len(urls) == len(set(urls))
    for u in urls:
        assert _file(u), u


def test_sitemap_pages_have_what_search_engines_read():
    titles = set()
    for u in _sitemap():
        s = open(_file(u), encoding="utf-8").read()
        t = re.search(r"<title>([^<]+)</title>", s)
        assert t and t.group(1) not in titles, u
        titles.add(t.group(1))
        assert re.search(r'<meta name="description" content="[^"]{50,}"', s), u
        assert f'<link rel="canonical" href="https://citrello.app{u}">' in s, u
        assert len(re.findall(r"<h1[ >]", s)) == 1, u
        for block in re.findall(r'<script type="application/ld\+json">(.*?)</script>', s, re.S):
            json.loads(block)
        assert "Refcite" not in s, u


def test_internal_links_lead_somewhere():
    for u in _sitemap():
        s = open(_file(u), encoding="utf-8").read()
        for href in re.findall(r'href="(/[^"]*)"', s):
            if href.startswith(("/app/", "/check-py")):  # built at deploy
                continue
            assert _file(href), f"{u} links to {href}"
