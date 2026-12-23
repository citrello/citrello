"""Crossref's and doi.org's answers for the browser tests, saved from the real services (tests/saved_lookups/), so a bad
day at Crossref doesn't stop a release. conftest.py puts this in front of every browser page the web tests open.

A lookup without a saved answer goes to the real service, patiently. To save new ones (after a test asks for another
paper) or refresh them all (delete the folder first):  CITRELLO_SAVE_LOOKUPS=1 pytest tests/test_web_app.py ...
To test against the real services:  CITRELLO_LIVE_LOOKUPS=1   With the saved answers alone:  CITRELLO_SAVED_ONLY=1
"""
import gzip
import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.request

FOLDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "saved_lookups")
HOSTS = re.compile(r"^https://(api\.crossref\.org|doi\.org)/")
CORS = {"access-control-allow-origin": "*", "access-control-allow-headers": "*"}


def key_of(url, accept=""):
    """The same lookup whoever asks: without the contact address; doi.org answers by the format asked for."""
    url = re.sub(r"mailto=[^&]*&?", "", url).rstrip("?&")
    return url + (" " + accept if "doi.org/" in url else "")


def path_of(key):
    return os.path.join(FOLDER, hashlib.sha1(key.encode()).hexdigest()[:20] + ".json.gz")


def saved(key):
    try:
        with gzip.open(path_of(key), "rt", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return None


def ask(url, accept, tries=6):
    """The real answer: {"status", "type", "body"}; waits and asks again when the service is busy or slow."""
    for n in range(1, tries + 1):
        try:
            req = urllib.request.Request(url, headers={"Accept": accept or "application/json", "User-Agent": "citrello-tests/1.0"})
            with urllib.request.urlopen(req, timeout=40) as r:
                return {"status": r.status, "type": r.headers.get("Content-Type"), "body": r.read().decode("utf-8", "replace")}
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return {"status": 404, "type": e.headers.get("Content-Type"), "body": e.read().decode("utf-8", "replace")}
        except OSError:
            pass
        time.sleep(min(2 * n, 8))
    return None


def answer(route):
    req = route.request
    if req.method != "GET":
        return route.fulfill(status=204, headers=CORS)
    accept = req.headers.get("accept", "")
    key = key_of(req.url, accept)
    a = saved(key)
    if a is None and not os.environ.get("CITRELLO_SAVED_ONLY"):
        a = ask(req.url, accept)
        if a and os.environ.get("CITRELLO_SAVE_LOOKUPS"):
            os.makedirs(FOLDER, exist_ok=True)
            tmp = f"{path_of(key)}.{os.getpid()}"
            with open(tmp, "wb") as f, gzip.GzipFile("", "wb", fileobj=f, mtime=0) as z:
                z.write(json.dumps({"key": key, **a}, ensure_ascii=False).encode())
            os.replace(tmp, path_of(key))
    if a is None:
        return route.abort()  # as when the service can't be reached
    route.fulfill(status=a["status"], headers={**CORS, "content-type": a["type"] or "application/json"}, body=a["body"])


contexts = []  # the open browser contexts, so while_answering can keep their lookups moving


def while_answering(fn):
    """Run fn (a request to the bridge that the browser tab answers) without stopping the saved answers: Playwright
    hands them over on the test's own thread, so a test that just waited for fn would wait for ever if the tab looks
    something up."""
    contexts[:] = [c for c in contexts if not c._loop.is_closed()]  # a failed test's browser never said goodbye
    pages = [p for c in contexts for p in c.pages]
    if not pages:
        return fn()
    import concurrent.futures
    with concurrent.futures.ThreadPoolExecutor(1) as pool:
        job = pool.submit(fn)
        while not job.done():
            pages[0].wait_for_timeout(50)
        return job.result()


def install():
    """Every browser context opened from now on uses the saved answers (Browser.new_page opens a context too)."""
    from playwright.sync_api import Browser
    if getattr(Browser, "_citrello_saved", False):
        return
    new_context = Browser.new_context

    def with_answers(self, **kw):
        ctx = new_context(self, **kw)
        ctx.route(HOSTS, answer)
        contexts.append(ctx)
        ctx.on("close", lambda *_: contexts.remove(ctx) if ctx in contexts else None)
        return ctx

    def new_page(self, **kw):
        ctx = with_answers(self, **kw)
        page = ctx.new_page()
        page.on("close", lambda: ctx.close())  # as Playwright does for a page opened this way
        return page
    Browser.new_context, Browser.new_page, Browser._citrello_saved = with_answers, new_page, True
