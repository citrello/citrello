"""The desktop app's API and the browser extension: other sites can't write, the extension may use /api/clip/ only.
(The extension itself is in the private repository citrello/citrello-private.)"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_desktop_app_lets_the_extension_add_papers_only():
    """The desktop app refuses API writes from other sites; the extension's panel may use /api/clip/ only."""
    import http.client
    sys.path.insert(0, ROOT)
    import app

    def allowed(origin, path):
        h = app.Handler.__new__(app.Handler)
        h.path, h.headers = path, http.client.HTTPMessage()
        if origin:
            h.headers["Origin"] = origin
        return h.same_origin()
    ext = "chrome-extension://abcdefghijklmnop"
    assert allowed(ext, "/api/clip/preview") and allowed("moz-extension://x-y", "/api/clip/add")
    assert not allowed(ext, "/api/library/delete") and not allowed(ext, "/api/config")
    assert not allowed("https://evil.example", "/api/clip/add")
    assert allowed("http://localhost:8585", "/api/library/delete") and allowed(None, "/api/config")
