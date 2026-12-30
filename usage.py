"""
Anonymous usage count: once a day, while the app runs, tell mcp.citrello.app that this install is in use.

Sent: a random install ID (made on this computer, not linked to anything else), the app version, the operating
system and its version, whether it's the Microsoft Store version, and whether someone is signed in.
Never sent: names, emails, the library, documents, file paths or anything typed.

Feature counts (9 Dec 2026): how many times each feature was used (e.g. "doc_check": 3). They are kept on this
computer and sent once a day, in a separate request WITHOUT the install ID, so the server only adds them to the
day's totals and can't tell whose they are. Only names from FEATURES are counted; never what was imported, checked
or typed.

Turn both off with the link on the privacy page (or set CITRELLO_NO_USAGE=1).
"""
import json
import os
import platform
import re
import sys
import threading
import time
import urllib.request
import uuid
from datetime import datetime, timezone

import citrello_core as core

INSTALL_FILE = os.environ.get("CITRELLO_INSTALL_FILE") or os.path.join(os.path.expanduser("~"), ".citrello_install.json")
CHECK_EVERY = 3 * 3600  # look every 3 hours; at most one ping per day


def _load():
    try:
        with open(INSTALL_FILE, encoding="utf-8") as f:
            d = json.load(f)
        if isinstance(d, dict) and len(str(d.get("id", ""))) == 32:
            return d
    except (OSError, ValueError):
        pass
    d = {"id": uuid.uuid4().hex}
    _save(d)
    return d


def _save(d):
    try:
        with open(INSTALL_FILE, "w", encoding="utf-8") as f:
            json.dump(d, f)
    except OSError:
        pass


def os_info():
    if sys.platform.startswith("win"):
        try:
            build = int(platform.version().split(".")[-1])
        except ValueError:
            build = 0
        return "windows", "11" if build >= 22000 else platform.release()
    if sys.platform == "darwin":
        return "mac", (platform.mac_ver()[0] or "").split(".")[0]
    return "linux", ""


def payload(signed_in=False, store=False):
    name, ver = os_info()
    return {"install_id": _load()["id"], "version": core.VERSION, "os": name, "os_version": ver,
            "store": bool(store), "signed_in": bool(signed_in)}


def ping_once(bridge, signed_in=False, store=False, force=False):
    """Send today's ping unless it was already sent. Returns True if one was sent."""
    if os.environ.get("CITRELLO_NO_USAGE"):
        return False
    d = _load()
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    if d.get("last") == today and not force:
        return False
    req = urllib.request.Request(bridge.rstrip("/") + "/api/ping", data=json.dumps(payload(signed_in, store)).encode(),
                                 method="POST", headers={"Content-Type": "application/json",
                                                         "User-Agent": "Citrello/" + core.VERSION})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            r.read()
    except OSError:
        return False
    d["last"] = today
    _save(d)
    return True


def start(bridge, enabled, signed_in, store):
    """Background loop. enabled, signed_in and store are functions, read each time."""
    def run():
        time.sleep(20)  # let the app start first
        while True:
            try:
                if enabled():
                    ping_once(bridge, signed_in(), store())
                    flush(bridge)
            except Exception:
                pass
            time.sleep(CHECK_EVERY)
    threading.Thread(target=run, name="citrello-usage", daemon=True).start()


# ---------- feature counts ----------
# The features counted, in plain words (the dashboard's names are in bridge/src/features.js: keep them the same).
FEATURES = (
    "app_open", "from_ai_import", "from_ai_paper", "welcome_finish", "sign_in", "signup_shown", "signup_done", "connect_app", "try_ai_open", "try_ai_copy", "signin_google", "signup_extension", "sample_library", "tour_start", "tour_finish",
    "add_reference", "browser_button_add", "browser_button_fulltext",
    "import_file", "import_zotero", "import_mendeley", "verify_online", "export", "web_backup",
    "free_fulltexts", "extension_fetch", "pdf_attach",
    "doc_check", "checker_results_reused", "sample_paper", "doc_fix", "doc_fixed_download", "sources_view", "claim_check",
    "claim_prompt_shown", "claim_prompt_used",
    "latex_check", "arxiv_zip", "bib_autoexport", "style_install",
    "connect_claude_desktop", "connect_codex", "word_tab_install", "word_tab_cite", "word_doc_update",
    "word_open", "word_cite", "word_bibliography", "word_convert", "word_suggest", "word_claim_check",
    "overleaf_cite", "overleaf_add", "paper_card", "research_map",
)

# requests of the app's own screens -> the feature they are (desktop, web app and Word panel alike)
REQUESTS = [(re.compile(rx), name) for rx, name in (
    (r"POST /api/library/add$", "add_reference"),
    (r"POST /api/clip/add$", "browser_button_add"),
    (r"POST /api/clip/cited$", "overleaf_cite"),
    (r"POST /api/supervisor/card-save$", "paper_card"),
    (r"POST /api/research-map/build$", "research_map"),
    (r"POST /api/clip/cite-add$", "overleaf_add"),
    (r"POST /api/clip/(fulltext|pdf)$", "browser_button_fulltext"),
    (r"POST /api/library/import$", "import_file"),
    (r"POST /api/(library/import-zotero(-local)?|web/import-zotero-file|clip/import-zotero)$", "import_zotero"),
    (r"POST /api/(library|web)/import-mendeley$", "import_mendeley"),
    (r"POST /api/library/verify$", "verify_online"),
    (r"(GET /api/library/export|POST /api/library/export-mendeley)$", "export"),
    (r"GET /api/web/backup$", "web_backup"),
    (r"POST /api/fulltext/find-free$", "free_fulltexts"),
    (r"POST /api/fulltext/attach$", "pdf_attach"),
    (r"POST /api/doccheck$", "doc_check"),
    (r"POST /api/sample-paper$", "sample_paper"),
    (r"POST /api/doccheck/\w+/fix$", "doc_fix"),
    (r"GET /api/doccheck/\w+/fixed\.docx$", "doc_fixed_download"),
    (r"POST /api/doccheck/\w+/sources$", "sources_view"),
    (r"POST /api/latex/check$", "latex_check"),
    (r"POST /api/latex/\w+/arxiv$", "arxiv_zip"),
    (r"POST /api/bibexports/add$", "bib_autoexport"),
    (r"POST /api/styles/add$", "style_install"),
    (r"POST /api/claude/(connect|connect-auto|install-extension)$", "connect_claude_desktop"),
    (r"POST /api/codex/connect$", "connect_codex"),
    (r"POST /api/word/install$", "word_tab_install"),
    (r"POST /api/word/cite$", "word_tab_cite"),
    (r"POST /api/doc/update(-file)?$", "word_doc_update"),
    (r"POST /api/word-addin/suggest$", "word_suggest"),
    (r"POST /api/account/verify$", "sign_in"),
)]
MAX_PER_DAY = 1000
_lock = threading.Lock()


def feature_for(method, path):
    """The feature a request of the app's screens is, or None."""
    line = f"{method} {path}"
    for rx, name in REQUESTS:
        if rx.match(line):
            return name
    return None


def note(name, bridge, where="desktop"):
    """Count one use of a feature (only names in FEATURES). Counts of earlier days are sent first."""
    if name not in FEATURES or os.environ.get("CITRELLO_NO_USAGE"):
        return False
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    with _lock:
        d = _load()
        f = d.get("features") if isinstance(d.get("features"), dict) else {}
        if f.get("day") != today:
            if f.get("n"):
                send_features(bridge, f["n"], where)
            f = {"day": today, "n": {}}
        f["n"][name] = min(int(f["n"].get(name, 0)) + 1, MAX_PER_DAY)
        d["features"] = f
        _save(d)
    return True


def flush(bridge, where="desktop"):
    """Send the counts of earlier days (the daily ping calls this; today's are sent tomorrow)."""
    if os.environ.get("CITRELLO_NO_USAGE"):
        return False
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    with _lock:
        d = _load()
        f = d.get("features") if isinstance(d.get("features"), dict) else {}
        if not f.get("n") or f.get("day") == today:
            return False
        d["features"] = {"day": today, "n": {}}
        _save(d)
    return send_features(bridge, f["n"], where)


def send_features(bridge, counts, where="desktop"):
    """One request with the counts only: no install ID, nothing else. A failure drops them (they're just totals)."""
    body = {"where": where if where in ("desktop", "web", "word") else "desktop", "version": core.VERSION,
            "features": {k: int(v) for k, v in counts.items() if k in FEATURES and int(v) > 0}}
    if not body["features"]:
        return False
    req = urllib.request.Request(bridge.rstrip("/") + "/api/usage/features", data=json.dumps(body).encode(),
                                 method="POST", headers={"Content-Type": "application/json",
                                                         "User-Agent": "Citrello/" + core.VERSION})
    try:
        with urllib.request.urlopen(req, timeout=8) as r:
            r.read()
        return True
    except Exception:
        return False
