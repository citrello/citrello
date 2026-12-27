"""
Citrello in the browser (citrello.app/app).

The web app shows the desktop app's own interface (ui.html) and runs the desktop app's own JSON API (app.py) inside
the browser with Pyodide. The page's fetch("/api/...") calls are sent to a Web Worker, which calls handle() here
instead of going to a local server. So every feature is the same code as on the desktop, and the library stays in
the browser: $HOME is a folder the worker keeps in the browser's own storage (IndexedDB).

What differs from the desktop is in WebHandler: things that need a program on the computer (Claude Desktop,
Codex, the Word tab, updates, quitting) answer "not in the web app", and backup/restore of the whole library is
added because a browser can lose its storage (clearing site data, Safari's limits).
"""
import contextlib
import http.client
import json
import os
import re
import threading
import time
import urllib.parse


class _InlineThread(threading.Thread):
    """The browser's Python can't start threads. Run a background job straight away instead: the request that
    starts it returns once the job is finished (used by the tests; the browser uses _LaterThread)."""

    def start(self):
        self.run()


class _LaterThread(threading.Thread):
    """In the browser: a job app.py starts runs right after the request that started it has been answered
    (run_pending), so the page gets the job's id at once and can show its progress."""

    def start(self):
        PENDING.append(self)


PENDING = []
# Set by the worker: PUBLISH(path, json_text) gives the page the answer to a progress poll (GET path) while a job
# keeps Python busy; json_text "" means the job has finished and the page should ask Python again.
PUBLISH = None
_LIVE = set()
_last_publish = 0.0
PROGRESS_EVERY = 0.25  # seconds between progress updates


import app  # noqa: E402
import bridge_client  # noqa: E402
import library  # noqa: E402

WEB_ONLY_MISSING = "This needs Citrello for desktop. In the web app, use the connector link in Settings instead."
BACKUP_FILE = os.path.join(os.path.expanduser("~"), ".citrello_web.json")  # when the last backup was made


def _web_state():
    try:
        with open(BACKUP_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _device_id():
    import secrets
    return "browser-" + secrets.token_hex(6)


def _signed_in_email():
    a = bridge_client.load_account()
    return (a or {}).get("email") or None


def _copy_seen(at, device):
    """The cloud copy this library last met: when it was saved by the server's clock (a computer's clock can be ahead,
    and then newer copies went unnoticed) and by which device."""
    try:
        at = float(at)
    except (TypeError, ValueError):
        at = time.time()
    return {"cloud_at": at, "cloud_from": str(device or "")[:80]}


def _save_web_state(**values):
    st = _web_state()
    st.update(values)
    with open(BACKUP_FILE, "w", encoding="utf-8") as f:
        json.dump(st, f)
    return next(iter(values.values()), None) if len(values) == 1 else None


def import_mendeley(token, project=""):
    """"Import my Mendeley library" in the browser. The page signs in to Mendeley in a pop-up (no Citrello server
    involved) and passes the short-lived token here; the desktop app's own import then reads the library
    straight from Mendeley. The token isn't kept."""
    import citrello_core as core
    if not token:
        return 400, {"error": "Sign in to Mendeley first."}
    with open(core.TOKEN_FILE, "w") as f:
        json.dump({"access_token": token}, f)
    try:
        added, skipped = library.import_from_mendeley(project.strip() or None)
    except BaseException as e:  # core.mendeley_call stops with SystemExit and a message
        msg = str(e) or e.__class__.__name__
        if "401" in msg:
            msg = "Mendeley's sign-in has expired. Click the button again."
        return 400, {"error": msg}
    finally:
        try:
            os.remove(core.TOKEN_FILE)
        except OSError:
            pass
    return 200, {"added": added, "skipped": skipped}


def import_zotero_file(raw, project=""):
    """"From Zotero on this computer" in the browser: the person picks Zotero's own zotero.sqlite (a browser can't
    look into the Zotero folder by itself). Read with the desktop app's zotero_local, collections -> projects."""
    import tempfile
    import zotero_local
    if not raw.startswith(b"SQLite format 3\0"):
        return 400, {"error": "That isn't Zotero's library file. Choose zotero.sqlite in your Zotero folder."}
    folder = tempfile.mkdtemp(prefix="zotero_")
    path = os.path.join(folder, "zotero.sqlite")
    with open(path, "wb") as f:
        f.write(raw)
    try:
        res = zotero_local.import_library(urllib.parse.unquote(project).strip() or None, path)
    except zotero_local.ZoteroNotFound as e:
        return 400, {"error": str(e)}
    finally:
        import shutil
        shutil.rmtree(folder, ignore_errors=True)
    res["from_backup"] = False
    res.pop("database", None)
    return 200, res


def restore(raw):
    """Replace the library with a backup (a library.json saved by "Back up the library", or by the desktop app).
    Returns how many references it holds. Refuses anything that isn't a Citrello library."""
    try:
        data = json.loads(raw.decode("utf-8-sig") if isinstance(raw, bytes) else raw)
    except ValueError:
        raise ValueError("That file isn't a Citrello backup (library.json).")
    if not isinstance(data, dict) or not isinstance(data.get("items"), list) or not all(
            isinstance(it, dict) and isinstance(it.get("csl"), dict) and it.get("key") for it in data["items"]):
        raise ValueError("That file isn't a Citrello backup (library.json). To add references from another "
                         "program, use Import instead.")
    with library.editing() as cur:
        cur.clear()
        cur.update(data)
        cur.setdefault("projects", [])
    return len(data["items"])


# ---------------------------------------------------------------------------
# The cloud copy: the library and the papers' text in one gzip file (the page sends it to Citrello's server when
# signed in, and brings it back in another browser)
# ---------------------------------------------------------------------------

def _fulltext_files():
    import fulltext
    folder = fulltext.folder()
    return folder, sorted(f for f in (os.listdir(folder) if os.path.isdir(folder) else []) if f.endswith(".txt"))


def sign_out_clear():
    """Signing out: this browser forgets the account's library, papers' text and checked documents (the page saved
    them to the account's cloud copy just before). The next sign-in brings them back from the cloud copy."""
    import shutil
    folder, files = _fulltext_files()
    for name in files:
        os.remove(os.path.join(folder, name))
    shutil.rmtree(os.path.join(library.HOME, "Documents"), ignore_errors=True)
    shutil.rmtree(os.path.join(library.HOME, "checks"), ignore_errors=True)  # Recent documents
    with library.editing() as cur:
        cur.clear()
        cur.update(items=[], projects=[])
    _save_web_state(cloud_stamp=None, cloud_at=None, cloud_owner=None)  # a new browser for the next sign-in: it comes back


def library_stamp():
    """Changes whenever the library or a paper's text changes (to know when to save the cloud copy again)."""
    folder, files = _fulltext_files()
    parts = []
    lib = os.path.join(library.HOME, "library.json")
    if os.path.exists(lib):
        st = os.stat(lib)
        parts.append(f"{st.st_size}:{int(st.st_mtime)}")
    for f in files:
        st = os.stat(os.path.join(folder, f))
        parts.append(f"{f}:{st.st_size}:{int(st.st_mtime)}")
    import hashlib
    return hashlib.sha1("|".join(parts).encode()).hexdigest()[:16]


def cloud_bundle():
    """-> (gzip bytes, number of references, number of texts)"""
    import gzip
    data = library.load()
    folder, files = _fulltext_files()
    texts = {}
    for f in files:
        with open(os.path.join(folder, f), encoding="utf-8") as fh:
            texts[f] = fh.read()
    raw = json.dumps({"citrello_cloud": 1, "library": data, "fulltext": texts}, ensure_ascii=False).encode("utf-8")
    return gzip.compress(raw, 6), len(data["items"]), len(texts)


def cloud_restore(raw):
    """Replace this browser's library (and papers' text) with a cloud copy. Returns the number of references."""
    import gzip
    try:
        bundle = json.loads(gzip.decompress(raw).decode("utf-8"))
    except (OSError, ValueError):
        raise ValueError("The cloud copy couldn't be read.")
    if not isinstance(bundle, dict) or bundle.get("citrello_cloud") != 1:
        raise ValueError("That isn't a Citrello cloud copy.")
    n = restore(json.dumps(bundle["library"]))
    folder, files = _fulltext_files()
    os.makedirs(folder, exist_ok=True)
    for f in files:
        os.remove(os.path.join(folder, f))
    for name, text in (bundle.get("fulltext") or {}).items():
        if name.endswith(".txt") and "/" not in name and "\\" not in name and not name.startswith("."):
            with open(os.path.join(folder, name), "w", encoding="utf-8") as fh:
                fh.write(text)
    return n


def _text_name(it):
    return re.sub(r"[^\w\-]", "_", str(it.get("id"))) + ".txt"


def _merge_text(mine, it, texts):
    """The paper's text that the other copy has (Word found it) and this one doesn't."""
    text = texts.get(_text_name(it))
    if mine.get("fulltext") or not it.get("fulltext") or not isinstance(text, str):
        return
    folder, _ = _fulltext_files()
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, _text_name(mine)), "w", encoding="utf-8") as fh:
        fh.write(text)
    mine["fulltext"] = it["fulltext"]


def same_as_copy(raw):
    """Whether this library has nothing that the cloud copy doesn't (after a merge: no need to send it back)."""
    import gzip
    bundle, data = json.loads(gzip.decompress(raw).decode("utf-8")), library.load()
    theirs = bundle.get("library") or {}

    def what(d):
        return ({json.dumps({k: v for k, v in it.items() if k != "free_tried"}, sort_keys=True)
                 for it in (d.get("items") or []) + (d.get("checking") or [])},
                sorted(d.get("projects") or []), {t["item"]["id"] for t in d.get("trash") or []})
    return what(data) == what(theirs) and set(_fulltext_files()[1]) <= set(bundle.get("fulltext") or {})


def _merge_checking(theirs, texts):
    """The papers Word is checking claims against (not in the library), with their text."""
    folder, _ = _fulltext_files()
    with library.editing() as data:
        have = {it["id"]: it for it in data["items"] + (data.get("checking") or [])}
        keys = {it["key"]: it for it in have.values()}
        dois = {library.core.norm_doi(it["csl"]["DOI"]): it for it in have.values() if it["csl"].get("DOI")}
        for it in theirs.get("checking") or []:
            if not isinstance(it, dict) or not isinstance(it.get("csl"), dict):
                continue
            mine = have.get(it.get("id")) or keys.get(it.get("key"))
            if not mine or library.other_paper(mine["csl"], it["csl"]):
                mine = dois.get(library.core.norm_doi(it["csl"].get("DOI") or "") or None)
            if mine:
                _merge_text(mine, it, texts)
                continue
            name = _text_name(it)
            if isinstance(texts.get(name), str):
                os.makedirs(folder, exist_ok=True)
                with open(os.path.join(folder, name), "w", encoding="utf-8") as fh:
                    fh.write(texts[name])
            data.setdefault("checking", []).append(it)


def cloud_merge(raw):
    """Bring what Citrello for Word saved, or what Claude or ChatGPT did to the cloud copy while no tab was open (bridge/src/offline.js: adding
    references, putting them in projects, correcting, deleting and checking references) into this browser's library, keeping
    this browser's own changes. Returns the number of references added."""
    import gzip
    try:
        bundle = json.loads(gzip.decompress(raw).decode("utf-8"))
    except (OSError, ValueError):
        raise ValueError("The cloud copy couldn't be read.")
    if not isinstance(bundle, dict) or bundle.get("citrello_cloud") != 1:
        raise ValueError("That isn't a Citrello cloud copy.")
    theirs = bundle.get("library") or {}
    added = 0
    _merge_checking(theirs, bundle.get("fulltext") or {})
    gone = set(theirs.get("connector_deleted") or [])
    with library.editing() as data:
        if gone:
            library.to_trash(data, [it for it in data["items"] if it["id"] in gone])  # it can be restored from there
            data["items"] = [it for it in data["items"] if it["id"] not in gone]
        binned = {t["item"]["id"] for t in data.get("trash") or []}  # deleted here since: it doesn't come back
        by_id = {it["id"]: it for it in data["items"]}
        for p in theirs.get("projects") or []:
            if p not in data["projects"]:
                data["projects"].append(p)
        for it in theirs.get("items") or []:
            if not isinstance(it, dict) or not isinstance(it.get("csl"), dict):
                continue
            if it.get("id") in gone or it.get("id") in binned:
                continue
            mine = by_id.get(it.get("id"))
            if mine is not None and it.get("edited") and str(it["edited"]) > str(mine.get("edited") or ""):
                for k in ("csl", "hand_fields", "was", "before_edit", "edited", "checks", "reliability"):
                    if k in it:
                        mine[k] = it[k]
            # checked online while no tab was open: what was found, unless the reference was corrected here since
            if mine is not None and str(it.get("checked_online") or "") > str(mine.get("checked_online") or "") \
                    and (it.get("edited") or "") == (mine.get("edited") or ""):
                for k in ("csl", "checks", "reliability", "checked_online", "previous_csl"):
                    if k in it:
                        mine[k] = it[k]
            if mine is None:
                extra = {k: v for k, v in it.items() if k not in ("id", "key", "csl", "projects", "tags", "added", "source", "fulltext")}
                mine, created, _ = library.add_csl(data, it["csl"], source=it.get("source") or "connector", key=it.get("key"),
                                                   extra=extra)
                added += created
            _merge_text(mine, it, bundle.get("fulltext") or {})
            for p in it.get("projects") or []:
                if p not in mine.setdefault("projects", []):
                    mine["projects"].append(p)
    return added


class WebHandler(app.Handler):
    """app.Handler without a socket: the request comes from the worker and the answer goes back to it."""

    def __init__(self, method, path, headers, body):  # noqa: super().__init__ would read from a socket
        self.command, self.path = method, path
        self.headers = http.client.HTTPMessage()
        for k, v in (headers or {}).items():
            self.headers[k] = v
        self._body = body or b""
        self.response = None

    def send(self, code, body=b"", ctype="application/json", headers=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        elif isinstance(body, str):
            body = body.encode()
        if self.response is None:  # the first answer counts
            self.response = (code, ctype, dict(headers or {}), body)
        return True

    def body(self):
        return self._body

    def same_origin(self):
        return True  # only the page itself can post messages to its worker

    def do_GET(self):
        path = urllib.parse.urlparse(self.path).path
        self.count_request("GET", path)
        if path == "/api/status":
            cfg = app.load_config()
            return self.send(200, {"version": app.VERSION, "web": True, "configured": False, "connected": False,
                                   "name": None, "email": cfg.get("email", ""),
                                   "style": cfg.get("style", app.citeformat.DEFAULT_STYLE),
                                   "zotero_user": cfg.get("zotero_user", ""),
                                   "has_zotero_key": bool(cfg.get("zotero_key")),
                                   "welcome_done": cfg.get("welcome_done") == "1", "usage_stats": app.usage_enabled(),
                                   "signed_in": bool(bridge_client.load_account())})
        if path == "/api/update":
            return self.send(200, {"available": False, "current": app.VERSION, "web": True})
        if path in ("/api/claude", "/api/codex", "/api/word", "/api/bibexports"):
            return self.send(200, {"web": True, "exports": []})
        if path == "/api/web/backup":
            data = library.load()
            _save_web_state(last_backup=time.time(), backup_count=len(data["items"]))
            name = "citrello-library-" + time.strftime("%Y-%m-%d") + ".json"
            return self.send(200, json.dumps(data, ensure_ascii=False, indent=1), "application/json",
                             {"Content-Disposition": "attachment; filename=" + name})
        if path == "/api/web/documents":
            return self.send(200, {"documents": documents()})
        if path.startswith("/api/web/documents/"):
            name = urllib.parse.unquote(path[len("/api/web/documents/"):])
            if name in {d["name"] for d in documents()}:  # only files that are there: no paths
                with open(os.path.join(library.HOME, "Documents", name), "rb") as f:
                    data = f.read()
                return self.send(200, data, "application/octet-stream",
                                 {"Content-Disposition": "attachment; filename*=UTF-8''" + urllib.parse.quote(name)})
            return self.send(404, {"error": "That file isn't there any more."})
        if path == "/api/web/state":
            data = library.load()
            st = _web_state()
            # the person deleted every reference in a browser that already saves a cloud copy: that empty library is
            # their choice (save it), not a new browser waiting for its library to come back
            emptied = not data["items"] and os.path.exists(library.library_path()) and bool(st.get("cloud_at"))
            return self.send(200, {"items": len(data["items"]), "emptied_here": emptied, "last_backup": st.get("last_backup"),
                                   "backup_count": st.get("backup_count", 0), "stamp": library_stamp(),
                                   "cloud_stamp": st.get("cloud_stamp"), "cloud_at": st.get("cloud_at"), "cloud_from": st.get("cloud_from"),
                                   "cloud_owner": st.get("cloud_owner"),  # whose cloud copy this library goes with
                                   "cloud_device": st.get("device_id") or _save_web_state(device_id=_device_id())})
        if path == "/api/web/cloud-bundle":  # the cloud copy to save (the page sends it to Citrello's server)
            body, items, texts = cloud_bundle()
            return self.send(200, body, "application/gzip", {"X-Items": str(items), "X-Texts": str(texts), "X-Stamp": library_stamp()})
        if path in ("/login", "/callback", "/api/word/Citrello.bas"):
            return self.send(404, {"error": WEB_ONLY_MISSING})
        return super().do_GET()

    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path
        self.count_request("POST", path)
        if path == "/api/web/flush":  # another tab takes over: everything is saved (the worker saves after each request)
            return self.send(200, {"ok": True})
        if path == "/api/web/import-mendeley":
            b = self.json_body()
            return self.send(*import_mendeley(str(b.get("token", "")), str(b.get("project", ""))))
        if path == "/api/web/import-zotero-file":
            return self.send(*import_zotero_file(self._body, self.headers.get("X-Project", "")))
        if path == "/api/web/cloud-saved":  # the page saved the cloud copy: remember what was saved
            b = self.json_body()
            _save_web_state(cloud_stamp=str(b.get("stamp", ""))[:40], cloud_owner=_signed_in_email(), **_copy_seen(b.get("at"), b.get("from")))
            return self.send(200, {"ok": True})
        if path == "/api/web/sign-out-clear":  # signing out (after the page saved the cloud copy)
            sign_out_clear()
            return self.send(200, {"ok": True})
        if path == "/api/web/cloud-owner":  # in step with this account's cloud copy (an older browser learns whose it is)
            _save_web_state(cloud_owner=_signed_in_email())
            return self.send(200, {"ok": True})
        if path == "/api/web/cloud-restore":  # a cloud copy replaces this browser's library
            try:
                n = cloud_restore(self._body)
            except ValueError as e:
                return self.send(400, {"error": str(e)})
            _save_web_state(cloud_stamp=library_stamp(), cloud_owner=_signed_in_email(),
                            **_copy_seen(self.headers.get("X-Saved-At"), self.headers.get("X-From")))
            return self.send(200, {"items": n})
        if path == "/api/web/cloud-merge":  # what Claude or ChatGPT added while no tab was open joins this library
            try:
                n = cloud_merge(self._body)
            except ValueError as e:
                return self.send(400, {"error": str(e)})
            if self.headers.get("X-Saved-At"):  # this copy is in (the library here may have more: cloud_stamp stays)
                _save_web_state(**_copy_seen(self.headers.get("X-Saved-At"), self.headers.get("X-From")))
            return self.send(200, {"added": n, "same": same_as_copy(self._body)})
        if path == "/api/web/restore":
            try:
                return self.send(200, {"items": restore(self._body)})
            except ValueError as e:
                return self.send(400, {"error": str(e)})
        if path in ("/api/quit", "/api/update/install", "/api/library/import-zotero-local",
                    "/api/library/import-mendeley", "/api/library/export-mendeley", "/api/doc/update-file") \
                or path.startswith(("/api/claude/", "/api/codex/", "/api/word/install", "/api/word/remove",
                                    "/api/bibexports/")):
            return self.send(400, {"error": WEB_ONLY_MISSING})
        return super().do_POST()


# ---------------------------------------------------------------------------
# The connector: this browser tab is the "device" ChatGPT and Claude reach through the bridge
# ---------------------------------------------------------------------------

class WebConnection:
    """Stands in for bridge_client.CONNECTION. The WebSocket itself is in worker.js (browsers have their own);
    this tells the worker when to connect or disconnect (plan()) and keeps the state the page shows."""

    def __init__(self):
        self.state, self.error, self.since = "signed_out", "", None
        self.generation = 0  # goes up whenever the worker should start over (signed in, signed out…)

    def start(self):
        pass

    def wake(self):
        self.generation += 1

    def disconnect(self):
        self.generation += 1

    def status(self):
        a = bridge_client.load_account()
        return {"signed_in": bool(a), "email": a and a.get("email"), "state": self.state if a else "signed_out",
                "error": self.error, "online_since": self.since, "bridge": bridge_client.BRIDGE, "web": True}

    def plan(self):
        a = bridge_client.load_account()
        url = bridge_client.BRIDGE.replace("https://", "wss://").replace("http://", "ws://") + "/device/connect"
        return json.dumps({"generation": self.generation, "token": a and a.get("token"), "url": url})

    def set_state(self, state, error=""):
        self.state, self.error = state, error
        self.since = time.time() if state == "online" else None


CONNECTION = WebConnection()


class _Browser:
    """What bridge_client tells the server about this "computer" when signing in: the browser, not Pyodide."""
    name = "Web browser"

    def node(self):
        return self.name

    def system(self):
        return "Web app"

    def release(self):
        return ""


def hello():
    """The first message on the WebSocket: the connector's tools, so ChatGPT sees them even while the tab is
    closed (the same as the desktop app sends)."""
    m = bridge_client._mcp()
    return json.dumps({"type": "hello", "version": app.VERSION, "instructions": m.INSTRUCTIONS,
                       "serverInfo": {"name": "citrello", "version": app.VERSION},
                       "tools": m.handle({"jsonrpc": "2.0", "id": 0, "method": "tools/list"})["result"]["tools"]})


def answer_rpc(text):
    """One request from ChatGPT or Claude ({"type": "rpc", "id", "msg"}) -> the reply to send back. Same code and
    same limits as on the desktop (remote_call: Word files only in Citrello's Documents folder)."""
    try:
        frame = json.loads(text)
    except ValueError:
        return ""
    msg = frame.get("msg") or {}
    m = bridge_client._mcp()
    try:
        with m.remote_call():
            reply = m.handle(msg)
    except Exception as e:  # never leave the remote side waiting
        reply = {"jsonrpc": "2.0", "id": msg.get("id"), "error": {"code": -32603, "message": f"Citrello error: {e}"}}
    return json.dumps({"type": "reply", "id": frame.get("id"), "msg": reply}, ensure_ascii=False)


def check_account():
    """After the bridge refused the connection: is this browser still signed in? (Signs out if not.)"""
    try:
        bridge_client.account_info()
    except bridge_client.BridgeError as e:
        CONNECTION.set_state("offline", str(e))


def documents():
    """Word files the connector saved (in Citrello's Documents folder, inside this browser)."""
    folder = os.path.join(library.HOME, "Documents")
    try:
        names = [n for n in os.listdir(folder) if os.path.isfile(os.path.join(folder, n))]
    except OSError:
        return []
    names.sort(key=lambda n: os.path.getmtime(os.path.join(folder, n)), reverse=True)
    return [{"name": n, "size": os.path.getsize(os.path.join(folder, n)),
             "time": os.path.getmtime(os.path.join(folder, n))} for n in names]


def _running():
    """Progress polls the page makes for jobs that are still running -> their answers (as app.py gives them)."""
    out = {}
    for vid, st in list(app.VERIFY.items()):
        if not st.get("done"):
            out["/api/verify/" + vid] = st
    for cid, st in list(app.CHECKS.items()):
        if st.get("state") == "checking":
            out["/api/doccheck/" + cid] = app.check_public(cid)
    for fid, st in list(app.FREE.items()):
        if not st.get("done"):
            out["/api/fulltext/find-free/" + fid] = st
    for lid, lj in list(app.LATEX.items()):
        if lj.get("convert") and not lj["convert"].get("done"):
            out["/api/latex/" + lid] = app.latex_public(lid)
    return out


def publish_progress(force=False):
    global _last_publish
    if PUBLISH is None or (not force and time.time() - _last_publish < PROGRESS_EVERY):
        return
    _last_publish = time.time()
    running = _running()
    for path in _LIVE - set(running):
        PUBLISH(path, "")
    for path, body in running.items():
        PUBLISH(path, json.dumps(body))
    _LIVE.clear()
    _LIVE.update(running)


def _with_progress(fn):
    """Wrap a long-running function of library/doccheck/latex so each progress step also updates the page."""
    def wrapper(*args, **kwargs):
        def wrap(cb):
            def progress(*a, **k):
                cb(*a, **k)
                publish_progress()
            return progress
        if callable(kwargs.get("progress")):
            kwargs["progress"] = wrap(kwargs["progress"])
        else:
            args = [wrap(a) if callable(a) and getattr(a, "__name__", "") == "progress" else a for a in args]
        return fn(*args, **kwargs)
    wrapper.__wrapped__ = fn
    return wrapper


def has_pending():
    return bool(PENDING)


def run_pending():
    """Run the jobs the last request started (called by the worker after it has sent the answer)."""
    while PENDING:
        job = PENDING.pop(0)
        publish_progress(force=True)
        job.run()
    publish_progress(force=True)


def handle(method, path, headers, body):
    """One API request from the page -> (status, content type, headers, body bytes)."""
    if body is not None and not isinstance(body, bytes):
        body = body.to_bytes() if hasattr(body, "to_bytes") else bytes(body)  # a JavaScript Uint8Array
    h = WebHandler(method, path, dict(headers or {}), body)
    try:
        (h.do_POST if method == "POST" else h.do_GET)()
    except Exception as e:  # the desktop server would log and drop the connection; tell the page instead
        import traceback
        traceback.print_exc()
        h.send(500, {"error": str(e) or e.__class__.__name__})
    if h.response is None:
        h.send(500, {"error": "No answer"})
    if PENDING:  # a job starts after this answer: give the page its first progress before the page asks
        publish_progress(force=True)
    return h.response


def use_web_connection(device_name="Web browser"):
    """bridge_client signs in as this browser and leaves the WebSocket to worker.js."""
    bridge_client.CONNECTION = CONNECTION
    browser = _Browser()
    browser.name = device_name[:80]
    bridge_client.platform = browser
    app.bridge_client = bridge_client


def _limit(url, timeout, body=None):
    """Seconds a request may take in the browser, which counts the whole transfer (Python counts only the silence):
    as asked for small answers, longer for what can be big (the cloud copy, papers' PDFs, a long upload)."""
    if not isinstance(timeout, (int, float)) or timeout <= 0:
        return 60
    big = timeout > 30 or "/api/cloud" in url or len(body or b"") > 100_000
    return timeout + 90 if big else timeout


def use_time_limits(urllib_part, request_module):
    """pyodide_http drops urlopen's timeout, so one server that never answers would hold up everything behind it (one
    request at a time): pass it on, and say TimeoutError as Python does. It also hands over "404: Not Found" pages as if
    they were what was asked for (journals' styles were kept that way): an HTTPError, as in Python."""
    import urllib.error
    send, urlopen, asked = urllib_part.send, urllib_part.urlopen, []

    def limited_send(request, *args, **kwargs):
        request.timeout = _limit(request.url, asked[-1] if asked else None, request.body)
        try:
            return send(request, *args, **kwargs)
        except Exception as e:
            if "TimeoutError" in f"{getattr(e, 'name', '')} {e}":  # the browser's own error
                raise TimeoutError(f"no answer in {request.timeout} seconds") from e
            raise

    def limited_urlopen(url, data=None, timeout=None, **kwargs):
        asked.append(timeout)
        try:
            r = urlopen(url, data, **kwargs)
            status = getattr(r, "status", None) or 200
            if status >= 400:
                raise urllib.error.HTTPError(getattr(url, "full_url", url), status, f"HTTP {status}", r.headers, r)
            return r
        finally:
            asked.pop()
    urllib_part.send = limited_send
    request_module.urlopen = limited_urlopen
    request_module.OpenerDirector.open = lambda self, url, data=None, timeout=None: limited_urlopen(url, data, timeout)


def start(device_name="Web browser"):
    """Called once when the worker has loaded the code (not by the desktop app or the tests)."""
    import urllib.request
    import pyodide_http._urllib
    use_time_limits(pyodide_http._urllib, urllib.request)
    use_web_connection(device_name)
    threading.Thread = _LaterThread  # app.py looks it up each time it starts a job
    import doccheck
    import latex
    import fulltext
    os.environ["CITRELLO_WEB"] = "1"  # free PDFs come through the bridge (repositories don't let web pages download)
    for mod, name in ((library, "verify"), (doccheck, "check"), (latex, "convert_thebibliography"),
                      (fulltext, "find_free")):
        if not hasattr(getattr(mod, name), "__wrapped__"):
            setattr(mod, name, _with_progress(getattr(mod, name)))
    library.migrate_legacy_data()
    os.makedirs(library.HOME, exist_ok=True)
