#!/usr/bin/env python3
"""
Citrello - a Claude-friendly reference manager.

Runs a small web server on this computer only (http://localhost:8585) and opens
it in the browser:
  Library    your references (shared with the Claude connector), add by DOI or
             pasted reference, projects, reliability checks, import/export
             (Mendeley, Zotero, RIS, BibTeX, CSL-JSON)
  Documents  convert typed citations into live ones; update/restyle documents
             with [@Key] markers or live citations in any journal style
  Settings   connect Claude Desktop, Mendeley, Zotero; default style
"""
import argparse
import contextlib
import html
import io
import json
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import traceback
import urllib.parse
import urllib.request
import webbrowser
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import docx

import citeformat
import library
import bridge_client
import citrello_core as core
import codex_config
import doccheck
import docconvert
import sources
import fulltext
import arxiv
import latex
import supervisor
import research_map
import updater
import usage
import zotero_local
import word_addin

VERSION = core.VERSION
PORT = 8585
REDIRECT = f"http://localhost:{PORT}/callback"
USER_CONFIG = os.environ.get("CITRELLO_APP_CONFIG") or os.path.expanduser("~/.citrello_app.json")
if os.environ.get("CITRELLO_API"):  # for testing against a mock server
    core.API = os.environ["CITRELLO_API"]


def resource(name):
    """Path of a file shipped with the app (works inside a PyInstaller .exe too)."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, name)


def load_config():
    cfg = {}
    for path in (resource("app_config.json"),
                 os.path.join(os.path.dirname(sys.executable), "citrello_config.json"),
                 USER_CONFIG):
        try:
            with open(path, encoding="utf-8") as f:
                cfg.update({k: v for k, v in json.load(f).items() if v})
        except (OSError, ValueError):
            pass
    return cfg


def save_user_config(**values):
    cfg = {}
    try:
        cfg = json.load(open(USER_CONFIG, encoding="utf-8"))
    except (OSError, ValueError):
        pass
    cfg.update(values)
    with open(USER_CONFIG, "w", encoding="utf-8") as f:
        json.dump(cfg, f)


def logged_in():
    return os.path.exists(core.TOKEN_FILE)


def profile_name():
    try:
        me, _ = core.mendeley_call("/profiles/me", media="application/vnd.mendeley-profiles.1+json")
        return me.get("display_name") or me.get("email") or "your Mendeley account"
    except BaseException:  # expired/invalid login -> treat as logged out
        return None


# --------------------------------------------------------------------------
# Jobs (one per uploaded article), run in background threads
# --------------------------------------------------------------------------

JOBS = {}
OAUTH_STATES = set()
CHECKS = {}  # document checks: id -> {"state", "i", "n", "step", "report", "error", "dir", "name"}
LATEX = {}   # LaTeX checks: id -> {"files", "report", "name", "convert": {...}}
VERIFY = {}  # verification runs: id -> {"done", "i", "n", "key", "result", "error"}
FREE = {}    # "find free full texts" runs: the same shape


def start_verify(keys, include_verified):
    vid = secrets.token_hex(6)
    state = VERIFY[vid] = {"done": False, "i": 0, "n": len(keys) if keys else 0, "key": "", "result": None, "error": None}

    def progress(i, n, key):
        state.update(i=i, n=n, key=key)

    def run():
        try:
            state["result"] = library.verify(keys, include_verified, load_config().get("email"), progress)
        except Exception as e:
            traceback.print_exc()
            state["error"] = str(e)
        state["done"] = True
    threading.Thread(target=run, daemon=True).start()
    return vid


def start_find_free(keys):
    fid = secrets.token_hex(6)
    state = FREE[fid] = {"done": False, "i": 0, "n": len(keys), "key": "", "result": None, "error": None}

    def progress(i, n, key):
        state.update(i=i, n=n, key=key)

    def run():
        try:
            state["result"] = fulltext.find_free(keys, progress)
        except Exception as e:
            traceback.print_exc()
            state["error"] = str(e)
        state["done"] = True
    threading.Thread(target=run, daemon=True).start()
    return fid


def check_public(cid):
    c = CHECKS[cid]
    out = {k: c.get(k) for k in ("state", "i", "n", "step", "error", "name", "added", "fixed", "sources")}
    rep = c.get("report")
    if rep:
        index = library._index(library.load()["items"])
        refs = []
        for r in rep["refs"]:
            hit, _ = index.find(r["csl"])
            refs.append({"number": r["number"], "title": r["csl"].get("title", ""), "authors": short_authors(r["csl"]),
                         "year": core.year_of(r["csl"]), "container": r["csl"].get("container-title", ""),
                         "doi": r["csl"].get("DOI", ""), "reliability": r.get("reliability"), "checks": r.get("checks", []),
                         "cited": r.get("cited"), "in_library": bool(hit),
                         "manager_id": r.get("manager_id"), "web_page": doccheck.is_web_page(r), "raw": (r.get("raw") or "")[:200]})
        out["report"] = {k: rep[k] for k in ("source", "manager", "references", "counts", "citation_issues", "online")}
        out["report"]["duplicates"] = len(rep["duplicates"])
        out["report"]["refs"] = refs
    return out


# Recent documents: the last checks, kept where the library is (Citrello/checks/<id>/: the document, its results
# and the fixed copy), so their results open again without checking again. Never part of the cloud copy.
KEEP_CHECKS = 10


def checks_dir():
    return os.path.join(library.HOME, "checks")


def save_check(cid):
    c = CHECKS.get(cid)
    if not c or c.get("state") != "done" or not c["dir"].startswith(checks_dir()):
        return
    meta = {k: c.get(k) for k in ("name", "at", "added", "fixed", "fixed_path", "path")}
    try:
        with open(os.path.join(c["dir"], "check.json"), "w", encoding="utf-8") as f:
            json.dump({"meta": meta, "report": c["report"]}, f, ensure_ascii=False)
    except (OSError, TypeError, ValueError):
        traceback.print_exc()


def load_check(cid):
    """A check from Recent documents, read again from its folder."""
    if cid in CHECKS or not re.fullmatch(r"[0-9a-f]{6,32}", cid or ""):
        return CHECKS.get(cid)
    folder = os.path.join(checks_dir(), cid)
    try:
        with open(os.path.join(folder, "check.json"), encoding="utf-8") as f:
            saved = json.load(f)
    except (OSError, ValueError):
        return None
    m = saved["meta"]
    CHECKS[cid] = {"state": "done", "i": 0, "n": 0, "step": "", "report": saved["report"], "error": None, "dir": folder,
                   "path": m["path"], "name": m["name"], "at": m.get("at"), "added": m.get("added"), "fixed": m.get("fixed"),
                   **({"fixed_path": m["fixed_path"]} if m.get("fixed_path") and os.path.exists(m["fixed_path"]) else {})}
    return CHECKS[cid]


def recent_checks():
    out = []
    try:
        names = os.listdir(checks_dir())
    except OSError:
        return out
    for cid in names:
        try:
            with open(os.path.join(checks_dir(), cid, "check.json"), encoding="utf-8") as f:
                saved = json.load(f)
        except (OSError, ValueError):
            continue
        rep = saved["report"] or {}
        out.append({"id": cid, "name": saved["meta"]["name"], "at": saved["meta"].get("at") or 0,
                    "references": rep.get("references", 0), "counts": rep.get("counts", {}), "source": rep.get("source"),
                    "fixed": bool(saved["meta"].get("fixed"))})
    out.sort(key=lambda x: -x["at"])
    return out


def forget_check(cid):
    if re.fullmatch(r"[0-9a-f]{6,32}", cid or ""):
        shutil.rmtree(os.path.join(checks_dir(), cid), ignore_errors=True)
        CHECKS.pop(cid, None)


def use_report(cid, report):
    """Results already found for this paper (citrello.app's checker ran the same check in this browser): kept as
    they are, without checking the paper again. False if they don't look like a complete check."""
    c = CHECKS.get(cid)
    ok = (c and c.get("state") == "waiting" and isinstance(report, dict) and report.get("online")
          and isinstance(report.get("refs"), list) and all(isinstance(r, dict) and "csl" in r and "number" in r for r in report["refs"])
          and all(k in report for k in ("source", "manager", "references", "counts", "duplicates", "citation_issues")))
    if not ok:
        return False
    c.update(state="done", report=report)
    save_check(cid)
    return True


LOOKED = {}  # what the last document's check looked up online: checking it again after a change asks only for what is new


def start_check(name, data, run_now=True, again=False):
    if not again:
        LOOKED.clear()
    cid = secrets.token_hex(6)
    folder = os.path.join(checks_dir(), cid)
    os.makedirs(folder, exist_ok=True)
    for old in recent_checks()[KEEP_CHECKS - 1:]:  # the last 10 are kept
        forget_check(old["id"])
    path = os.path.join(folder, re.sub(r"[^\w\-. ]", "_", os.path.basename(name)) or "document.docx")
    with open(path, "wb") as f:
        f.write(data)
    state = CHECKS[cid] = {"state": "checking", "i": 0, "n": 0, "step": "Reading the document", "report": None,
                           "error": None, "dir": folder, "path": path, "name": os.path.basename(name), "added": None,
                           "at": int(time.time())}

    def progress(i, n, step):
        state.update(i=i, n=n, step=step)

    def run():
        try:
            state["report"] = doccheck.check(path, False, load_config().get("email"), progress, LOOKED)
            state["state"] = "done"
            save_check(cid)
        except Exception as e:
            traceback.print_exc()
            state.update(state="error", error=str(e))
            shutil.rmtree(folder, ignore_errors=True)
    state["run"] = run
    if run_now:
        threading.Thread(target=run, daemon=True).start()
    else:
        state["state"] = "waiting"  # its results come next (use_report), or it's checked after all
    return cid


def latex_public(lid):
    lj = LATEX[lid]
    conv = dict(lj["convert"] or {})
    res = conv.pop("result", None)
    if res:
        conv["summary"] = {k: res[k] for k in ("bib_name", "entries", "added", "unresolved")}
        conv["summary"]["changed_files"] = sorted(res["files"])
    return {"id": lid, "name": lj["name"], "report": lj["report"], "convert": conv or None}


def start_latex_convert(lid, project, fmt):
    lj = LATEX[lid]
    state = lj["convert"] = {"done": False, "i": 0, "n": 0, "key": "", "result": None, "error": None}

    def progress(i, n, key):
        state.update(i=i, n=n, key=key)

    def run():
        try:
            state["result"] = latex.convert_thebibliography(lj["files"], project, False, load_config().get("email"),
                                                            progress, fmt)
        except Exception as e:
            traceback.print_exc()
            state["error"] = str(e)
        state["done"] = True
    threading.Thread(target=run, daemon=True).start()


class Job:
    def __init__(self, filename, data):
        self.id = secrets.token_hex(8)
        self.dir = tempfile.mkdtemp(prefix="citrello_")
        safe = re.sub(r"[^\w\-. ]", "_", os.path.basename(filename)) or "article.docx"
        if not safe.lower().endswith(".docx"):
            safe += ".docx"
        self.filename = safe
        self.docx = os.path.join(self.dir, safe)
        with open(self.docx, "wb") as f:
            f.write(data)
        self.state = "analysing"  # analysing -> ready -> converting -> done | error
        self.progress, self.total, self.message = 0, 0, "Reading the document..."
        self.refs, self.index, self.result, self.error = [], None, None, None
        self.cited, self.mode, self.found = set(), None, 0
        self.check_csv = None

    def public(self):
        return {"id": self.id, "state": self.state, "progress": self.progress, "total": self.total,
                "message": self.message, "error": self.error, "filename": self.filename,
                "mode": self.mode, "found": self.found,
                "refs": [{"number": r["number"], "raw": r["raw"], "source": r["source"],
                          "title": r["csl"].get("title", ""), "authors": short_authors(r["csl"]),
                          "container": r["csl"].get("container-title") or r["csl"].get("publisher", ""),
                          "year": core.year_of(r["csl"]), "doi": r["csl"].get("DOI", ""),
                          "library": r.get("library"), "cited": r["number"] in self.cited,
                          "reliability": r.get("reliability"), "checks": r.get("checks", [])}
                         for r in self.refs],
                "check_csv": self.check_csv,
                "result": self.result}

    def run(self, fn, *args):
        def target():
            try:
                fn(self, *args)
            except BaseException as e:  # SystemExit from citrello carries a readable message
                self.state, self.error = "error", str(e) or e.__class__.__name__
                traceback.print_exc()
        threading.Thread(target=target, daemon=True).start()


def short_authors(c):
    names = [a.get("family") or a.get("literal", "") for a in c.get("author", [])]
    if not names:
        return ""
    return names[0] + (" et al." if len(names) > 2 else (" & " + names[1] if len(names) == 2 else ""))


def analyse(job, offline=False):
    document = docx.Document(job.docx)
    try:
        heading, entries = core.find_bibliography(document)
    except SystemExit as e:
        raise SystemExit(f"{e} Make sure the reference list starts with a heading such as 'References'.")
    job.total = len(entries)
    email = load_config().get("email")
    for i, (num, _, text) in enumerate(entries, 1):
        job.message = f"Looking up reference {i} of {job.total}..."
        job.refs.append(core.resolve_reference(num, text, offline, email))
        job.progress = i
    core.assess_references(job.refs)
    job.check_csv = os.path.splitext(job.filename)[0] + "_reference_check.csv"
    core.write_check_csv(job.refs, os.path.join(job.dir, job.check_csv))
    job.message = "Finding the citations in the text..."
    preview = core.convert_document(job.docx, job.refs)  # dry run: nothing is saved
    job.cited, job.mode, job.found = set(preview["cited"]), preview["mode"], preview["converted"]
    job.message = "Checking your library for references you already have..."
    job.index = library._index(library.load()["items"])
    mark_library(job)
    job.state, job.message = "ready", ""


def mark_library(job):
    for r in job.refs:
        hit, how = job.index.find(r["csl"])
        r["library"] = {"status": "existing", "how": how} if hit else {"status": "new"}
        if not hit:
            job.index.add(f"pending-{r['number']}", r["csl"].get("title"), r["csl"].get("DOI"),
                          core.year_of(r["csl"]), r["csl"].get("author"))  # a repeat later in the list is not "new"
            r["library"]["first"] = True


def convert(job, push, styles, style_id=None, project=None):
    job.state, job.progress = "converting", 0
    job.message = "Adding the references to your library..."
    before = len(library.load()["items"])
    in_lib = library.add_records(job.refs, project or os.path.splitext(job.filename)[0])
    lib_added = len(library.load()["items"]) - before
    for r in job.refs:
        r["key"] = in_lib[r["number"]]["key"]
    added = 0
    if push:
        job.message = "Re-checking your Mendeley library..."
        with contextlib.redirect_stdout(io.StringIO()):
            index = core.library_index()  # fresh copy: the library may have changed
        new = []
        for r in job.refs:
            hit, _ = index.find(r["csl"])
            if hit:
                r["mendeley_id"] = hit
            else:
                new.append(r)
        job.total = len(new)
        for i, r in enumerate(new, 1):
            hit, _ = index.find(r["csl"])  # same paper listed twice
            if hit:
                r["mendeley_id"] = hit
                continue
            job.message = f"Adding reference {i} of {len(new)} to Mendeley..."
            doc, _ = core.mendeley_call("/documents", "POST", core.csl_to_mendeley(r["csl"]),
                                           core.DOC_MEDIA)
            r["mendeley_id"] = doc["id"]
            index.add(doc["id"], r["csl"].get("title"), r["csl"].get("DOI"), core.year_of(r["csl"]), r["csl"].get("author"))
            added += 1
            job.progress = i
    else:
        for r in job.refs:
            if str(r.get("mendeley_id", "")).startswith("pending-"):
                r.pop("mendeley_id")

    job.message = "Converting the citations in your article..."
    stem = os.path.splitext(job.filename)[0]
    refs_json = os.path.join(job.dir, "refs.json")
    with open(refs_json, "w", encoding="utf-8") as f:
        json.dump(job.refs, f, ensure_ascii=False)
    core.write_ris(job.refs, os.path.join(job.dir, stem + "_references.ris"))
    core.write_bib(job.refs, os.path.join(job.dir, stem + "_references.bib"))
    out = os.path.join(job.dir, stem + "_live.docx")
    summary = core.convert_document(job.docx, job.refs, styles, "auto", out)
    styled = None
    if style_id and style_id != "keep":
        job.message = "Formatting citations and bibliography..."
        styled = citeformat.update_document(out, out, style_id)
    job.result = {
        "library_added": lib_added, "library_existing": len(job.refs) - lib_added,
        "style": styled["style"]["title"] if styled else None,
        "converted": summary["converted"], "entries": summary["entries"], "report": summary["report"],
        "added": added, "existing": sum(1 for r in job.refs if r.get("mendeley_id")) - added,
        "pushed": push,
        "files": {"docx": stem + "_live.docx", "ris": stem + "_references.ris",
                  "bib": stem + "_references.bib"},
    }
    job.state, job.message = "done", ""


def _surname(name):
    return core.norm(str(name or "").translate(library._LATIN))


def _typo(a, b):
    """One slip apart (a letter missing, extra, wrong, or two swapped); two for long names. Short names ("Wang",
    "Yang") are too alike to guess."""
    n = min(len(a), len(b))
    most = 2 if n >= 9 else 1 if n >= 5 else 0
    if not most or a[0] != b[0] or abs(len(a) - len(b)) > most:
        return False
    before, row = None, list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        new = [i]
        for j, y in enumerate(b, 1):
            v = min(row[j] + 1, new[j - 1] + 1, row[j - 1] + (x != y))
            if before and i > 1 and j > 1 and x == b[j - 2] and a[i - 2] == y:
                v = min(v, before[j - 2] + 1)
            new.append(v)
        before, row = row, new
    return row[-1] <= most


def word_suggest(first, second="", year="", typing=False, guess=True):
    """What the Word add-in offers when the writer types "Wang et al." or "Wang and Li (2020)", from the library.
    items: the papers by exactly these first authors, the year typed first. close: a name half typed (`typing`: the
    cursor is still on it) or misspelt, with the right spelling in "correct"; and papers it is a co-author of
    ("coauthor"). `guess` off: only the names as typed (for words like "March")."""
    first, second, year = _surname(first), _surname(second), str(year or "").strip()
    if not first:
        return {"items": [], "close": []}

    def forms(a):  # "van der Berg" is also found as "Berg"
        full = " ".join(str(a.get(k) or "") for k in ("non-dropping-particle", "family")).strip() or str(a.get("literal") or "")
        whole = _surname(full)
        parts = re.match(r"(?:(?:van|von|de|den|der|del|della|di|da|dos|du|la|le|ten|ter|el|bin|ibn) )+(.+)", whole)
        return full, [whole] + ([parts.group(1)] if parts else [])

    # typed "de Berg" or "van den Berg" for a name kept without its small words
    def same(typed, a):
        return typed in forms(a)[1] or _surname(a.get("family")) == typed

    def near(typed, a, half):
        return same(typed, a) or any((half and len(typed) >= 3 and f.startswith(typed)) or _typo(typed, f) for f in forms(a)[1])

    exact, close = [], []
    for it in library.load()["items"]:
        c = it["csl"]
        authors = c.get("author") or c.get("editor") or []
        if not authors:
            continue
        y = core.year_of(c)
        order = (0 if year and y == year else 1, -(int(y) if y.isdigit() else 0))
        two = authors[1] if len(authors) > 1 else None
        if same(first, authors[0]) and (not second or (two and same(second, two))):
            exact.append((order, it, {}))
        elif guess and near(first, authors[0], typing and not second) and (not second or (two and near(second, two, typing))):
            close.append(((0,) + order, it, {"correct": [forms(authors[0])[0] if not same(first, authors[0]) else "",
                                                         forms(two)[0] if second and not same(second, two) else ""]}))
        elif any(same(first, a) for a in authors[1:]) and (not second or any(same(second, a) for a in authors)):
            close.append(((1,) + order, it, {"coauthor": True}))
    if exact:  # the name is somebody's: not a misspelling of another ("Wan" can still become "Wang")
        close = [x for x in close if "coauthor" in x[2] or (typing and _surname(x[2]["correct"][0]).startswith(first))]
    out = lambda found, n: [{**item_public(it), **more} for _, it, more in sorted(found, key=lambda x: x[0])[:n]]  # noqa: E731
    return {"items": out(exact, 20), "close": out(close, 6)}


def word_render(style_id, citations):
    """The Word add-in's citations, in document order, formatted in one style: each citation's text and the
    reference list (HTML: italics kept). A citation's papers come from the library by key, or from the details
    stored in the document (a document from someone else's library still formats)."""
    data = library.load()
    items, groups = {}, []

    def name(key, csl):  # the same key for another paper (somebody else's library, an older document): a paper of its own
        k, n = key, 1
        while k in items and library.other_paper(items[k], csl):
            n += 1
            k = f"{key}~{n}"
        return k
    for c in citations[:2000]:
        group = []
        for it in (c.get("items") or [])[:50]:
            key = str(it.get("key") or "").strip()
            if not key:
                continue
            lib = library.get(data, key)
            own = it.get("csl")
            hand = (lib or {}).get("hand_fields") or []
            csl = (lib or {}).get("csl") or own
            if not isinstance(csl, dict):
                continue
            if isinstance(own, dict) and library.other_paper(csl, own):
                csl, hand = own, []
            csl = library.fill_gaps(csl, own, hand)  # the library's copy may have less than the document
            key = name(key, csl)
            items[key] = library.fill_gaps(csl, items.get(key), hand)  # ...and so may this citation's
            group.append({"key": key, "suppress": bool(it.get("suppress")), "locator": it.get("locator") or "",
                          "label": it.get("label") or "page"})
        groups.append(group)
    if not items:
        return {"citations": ["" for _ in groups], "bibliography": [], "style": citeformat.style_info(citeformat.style_path(style_id))}
    r = citeformat.Renderer(style_id, items)
    idx = [r.add(g) if g else None for g in groups]
    return {"citations": [r.render(i) if i is not None else "" for i in idx], "bibliography": r.bibliography(),
            "style": r.info}


def cite_entry(it):
    """One reference as the Cite panel shows it: "Wang et al. 2020", its title and where it appeared."""
    c = it["csl"]
    return {"key": it["key"], "label": " ".join(x for x in (short_authors(c), core.year_of(c)) if x),
            "title": _plain(c.get("title", "")), "container": _plain(c.get("container-title") or c.get("publisher", "")),
            "doi": c.get("DOI", ""), "url": c.get("URL", ""), "type": c.get("type", ""), "reliability": it.get("reliability"),
            "added": it.get("added", ""), "fulltext": bool(it.get("fulltext"))}


def _plain(text):
    """Text without the HTML some records carry (Crossref titles: CsPbI<sub>3</sub>)."""
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", str(text or ""))).strip()


def item_public(it):
    c = it["csl"]
    return {"key": it["key"], "id": it["id"], "title": c.get("title", ""), "authors": short_authors(c),
            "year": core.year_of(c), "container": c.get("container-title") or c.get("publisher", ""),
            "doi": c.get("DOI", ""), "type": c.get("type", ""), "projects": it.get("projects", []),
            "reliability": it.get("reliability"), "checks": it.get("checks", []), "added": it.get("added", ""),
            "mendeley": bool(it.get("mendeley_id")), "zotero": bool(it.get("zotero_key")),
            "fulltext": (it.get("fulltext") or {}).get("words", 0), "url": c.get("URL", ""),
            "checked_online": bool(it.get("checked_online"))}


# --------------------------------------------------------------------------
# Claude Desktop connection
# --------------------------------------------------------------------------

def claude_config_paths():
    """Every place Claude Desktop may read its settings from on this computer.

    On Windows, the Microsoft Store / MSIX install keeps them in a per-app folder
    (%LOCALAPPDATA%\\Packages\\Claude_*\\LocalCache\\Roaming\\Claude) instead of %APPDATA%\\Claude.
    """
    if sys.platform.startswith("win"):
        paths = [os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "Claude",
                              "claude_desktop_config.json")]
        pkgs = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Packages")
        if os.path.isdir(pkgs):
            for d in sorted(os.listdir(pkgs)):
                if d.lower().startswith("claude"):
                    paths.append(os.path.join(pkgs, d, "LocalCache", "Roaming", "Claude", "claude_desktop_config.json"))
        return paths
    if sys.platform == "darwin":
        return [os.path.expanduser("~/Library/Application Support/Claude/claude_desktop_config.json")]
    return [os.path.expanduser("~/.config/Claude/claude_desktop_config.json")]


def claude_config_path():
    """The settings file Claude Desktop most likely uses (an existing one wins)."""
    paths = claude_config_paths()
    return next((p for p in reversed(paths) if os.path.isdir(os.path.dirname(p))), paths[0])


def store_package():
    """True when running as the Microsoft Store (MSIX) package."""
    if not sys.platform.startswith("win"):
        return False
    try:
        import ctypes
        n = ctypes.c_uint32(0)
        # 15700 = APPMODEL_ERROR_NO_PACKAGE; a packaged app gets 122 (buffer too small) for this probe
        return ctypes.windll.kernel32.GetCurrentPackageFullName(ctypes.byref(n), None) != 15700
    except Exception:
        return False


def connector_command():
    """How Claude Desktop should start the Citrello connector on this computer."""
    if store_package():
        # The Store version's files are in a protected folder; its connector is reached through an alias.
        alias = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WindowsApps", "citrello-mcp.exe")
        return {"command": alias}
    if getattr(sys, "frozen", False):
        exe = os.path.join(os.path.dirname(sys.executable),
                           "CitrelloMCP.exe" if sys.platform.startswith("win") else "CitrelloMCP")
        return {"command": exe}
    py = sys.executable
    if os.path.basename(py).lower().startswith("pythonw"):  # the connector needs a console Python
        py = os.path.join(os.path.dirname(py), os.path.basename(py).lower().replace("pythonw", "python"))
    entry = {"command": py, "args": [os.path.join(os.path.dirname(os.path.abspath(__file__)), "mcp_server.py")]}
    if os.environ.get("CITRELLO_HOME"):
        entry["env"] = {"CITRELLO_HOME": os.environ["CITRELLO_HOME"]}
    return entry


def _read_cfg(path):
    try:
        raw = open(path, encoding="utf-8").read()
        return json.loads(raw) if raw.strip() else {}
    except OSError:
        return None
    except ValueError:
        return "invalid"


def connector_exe():
    """The connector program shipped beside the app (None when running from source)."""
    if not getattr(sys, "frozen", False):
        return None
    exe = os.path.join(os.path.dirname(sys.executable), "CitrelloMCP.exe" if sys.platform.startswith("win") else "CitrelloMCP")
    return exe if os.path.isfile(exe) else None


def extension_path():
    """Citrello.mcpb, the one-click Claude Desktop extension. It isn't shipped (it would hold a second copy of the
    connector): it's built from the connector into the Citrello folder the first time it's needed, and again
    after an update."""
    import make_mcpb
    exe = connector_exe()
    if not exe:  # running from source: use one built with make_mcpb.py, if any
        p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "Citrello.mcpb")
        return p if os.path.exists(p) else None
    out = os.path.join(library.HOME, "Citrello.mcpb")
    try:
        if make_mcpb.bundle_version(out) != core.VERSION:
            os.makedirs(library.HOME, exist_ok=True)
            icon = None
            try:
                with open(resource("mcpb-icon.png"), "rb") as f:
                    icon = f.read()
            except OSError:
                pass
            tmp = out + ".tmp"
            make_mcpb.build(exe, tmp, icon)
            os.replace(tmp, out)
        return out
    except Exception:
        traceback.print_exc()
        return None


def extension_installed():
    """Best effort: has Claude Desktop unpacked a Citrello extension?"""
    for cfg in claude_config_paths():
        root = os.path.dirname(cfg)
        for sub in ("Claude Extensions", "extensions"):
            d = os.path.join(root, sub)
            if os.path.isdir(d) and any("citrello" in n.lower() for n in os.listdir(d)):
                return True
    return False


def claude_running():
    if sys.platform == "darwin":
        try:
            return subprocess.run(["pgrep", "-x", "Claude"], capture_output=True, timeout=10).returncode == 0
        except Exception:
            return False
    if not sys.platform.startswith("win"):
        return False
    try:
        out = subprocess.run(["tasklist", "/FI", "IMAGENAME eq claude.exe", "/NH"], capture_output=True, text=True,
                             timeout=10, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        return "claude.exe" in out.lower()
    except Exception:
        return False


def remove_manual_connector():
    """An old hand-made "citrello" entry would run next to the extension: take it out (with a backup)."""
    removed = 0
    for path in claude_config_paths():
        cfg = _read_cfg(path)
        names = [n for n in ("citrello", "refcite") if isinstance(cfg, dict) and n in cfg.get("mcpServers", {})]
        if names:  # also the entry of an earlier development version
            shutil.copyfile(path, path + ".citrello-backup")
            for n in names:
                del cfg["mcpServers"][n]
            with open(path, "w", encoding="utf-8") as f:
                json.dump(cfg, f, indent=2)
            removed += 1
    return removed


def _ps(script, timeout=60):
    """Run a short PowerShell script; returns stdout ("" on failure)."""
    try:
        return subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                              capture_output=True, text=True, timeout=timeout,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout.strip()
    except Exception:
        return ""


def mcpb_associated():
    """Does Windows know that .mcpb files open with Claude Desktop?"""
    if not sys.platform.startswith("win"):
        return sys.platform == "darwin"
    try:
        out = subprocess.run(["cmd", "/c", "assoc", ".mcpb"], capture_output=True, text=True, timeout=10,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
        return "=" in out
    except Exception:
        return False


def show_in_explorer(path):
    if sys.platform.startswith("win"):
        subprocess.Popen(["explorer", "/select,", path])
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-R", path])


def start_claude():
    """Start Claude Desktop if it isn't running (normal and Microsoft Store installs). Best effort."""
    if sys.platform == "darwin" and not claude_running():
        try:
            return subprocess.run(["open", "-a", "Claude"], capture_output=True, timeout=20).returncode == 0
        except Exception:
            return False
    if not sys.platform.startswith("win") or claude_running():
        return claude_running()
    exe = os.path.join(os.environ.get("LOCALAPPDATA", ""), "AnthropicClaude", "claude.exe")
    if os.path.exists(exe):
        try:
            subprocess.Popen([exe])
            return True
        except OSError:
            pass
    return bool(_ps(
        "$p = Get-AppxPackage -Name '*Claude*' | Select-Object -First 1; "
        "if ($p) { $id = (Get-AppxPackageManifest $p).Package.Applications.Application.Id | Select-Object -First 1; "
        "Start-Process ('shell:AppsFolder\\' + $p.PackageFamilyName + '!' + $id); 'ok' }"))


def install_extension():
    """Help install Citrello.mcpb in Claude Desktop. If Windows links .mcpb files to Claude, open it
    (Claude shows its install window); otherwise show the file in File Explorer and start Claude, so the
    user can drag it onto Claude's Settings -> Extensions page (no confusing 'Open with' prompt)."""
    path = extension_path()
    if not path:
        raise ValueError("Citrello.mcpb was not found. Download Citrello again and keep its files together.")
    if not mcpb_associated():
        show_in_explorer(path)
        return {"manual": True, "path": path, "claude_started": start_claude()}
    if sys.platform.startswith("win"):
        os.startfile(path)  # Claude Desktop shows its install window
    else:
        subprocess.run(["open", path], check=False)
    return {"opened": path}


def connect_automatically():
    """No settings to edit by hand: close Claude Desktop, add Citrello to its settings, start it again.
    (Claude rewrites its settings file while it runs, so editing it with Claude open does not stick.)"""
    if not sys.platform.startswith("win"):
        return dict(claude_connect(), restarted=False)
    exe = _ps("(Get-Process claude -ErrorAction SilentlyContinue | Select-Object -First 1).Path") if claude_running() else ""
    if claude_running():
        subprocess.run(["taskkill", "/IM", "claude.exe", "/F"], capture_output=True, timeout=30,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        for _ in range(20):
            if not claude_running():
                break
            time.sleep(0.5)
        time.sleep(1.5)  # let it finish writing its files
    status = claude_connect()
    restarted = False
    if exe and "\\windowsapps\\" not in exe.lower():
        try:
            subprocess.Popen([exe])
            restarted = True
        except OSError:
            pass
    if not restarted:  # Microsoft Store / MSIX install: start it through its app id
        restarted = bool(_ps(
            "$p = Get-AppxPackage -Name '*Claude*' | Select-Object -First 1; "
            "if ($p) { $id = (Get-AppxPackageManifest $p).Package.Applications.Application.Id | Select-Object -First 1; "
            "Start-Process ('shell:AppsFolder\\' + $p.PackageFamilyName + '!' + $id); 'ok' }"))
    return dict(status, restarted=restarted)


def claude_status():
    cmd = connector_command()
    found = []
    for p in claude_config_paths():
        cfg = _read_cfg(p)
        entry = cfg.get("mcpServers", {}).get("citrello") if isinstance(cfg, dict) else None
        found.append({"path": p, "folder_exists": os.path.isdir(os.path.dirname(p)),
                      "connected": bool(entry), "up_to_date": entry == cmd})
    used = [f for f in found if f["folder_exists"]] or found[:1]
    ext = extension_installed()
    if ext and any(f["connected"] for f in found) and not claude_running():
        remove_manual_connector()  # the extension replaces the hand-made entry; never both
    return {"config_path": claude_config_path(), "config_paths": found,
            "extension_file": extension_path(), "extension_installed": ext,
            "claude_running": claude_running(),
            "claude_installed": any(f["folder_exists"] for f in found),
            "connected": all(f["connected"] for f in used), "up_to_date": all(f["up_to_date"] for f in used),
            "connector_exists": os.path.exists(cmd["command"]) or not getattr(sys, "frozen", False),
            "snippet": json.dumps({"mcpServers": {"citrello": cmd}}, indent=2)}


def claude_connect():
    """Add Citrello to every Claude Desktop settings file on this computer (backing each one up)."""
    targets = [p for p in claude_config_paths() if os.path.isdir(os.path.dirname(p))] or claude_config_paths()[:1]
    for path in targets:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        cfg = _read_cfg(path)
        if cfg == "invalid":
            raise ValueError("Claude's settings file is not valid JSON, so it was left untouched: " + path)
        if cfg is None:
            cfg = {}
        else:
            shutil.copyfile(path, path + ".citrello-backup")
        cfg.setdefault("mcpServers", {})["citrello"] = connector_command()
        with open(path, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
    return claude_status()


# --------------------------------------------------------------------------
# HTTP server
# --------------------------------------------------------------------------

class Handler(BaseHTTPRequestHandler):
    server_version = "Citrello"

    def log_message(self, *a):
        pass

    def send(self, code, body=b"", ctype="application/json", headers=None):
        if isinstance(body, (dict, list)):
            body = json.dumps(body).encode()
        elif isinstance(body, str):
            body = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)
        return True  # library_post() tells "answered" from "not mine" (None) by this

    def redirect(self, url):
        self.send(302, b"", "text/plain", {"Location": url})

    def body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(n) if n else b""

    def json_body(self):
        try:
            return json.loads(self.body() or b"{}")
        except ValueError:
            return {}

    def same_origin(self):
        """Refuse API writes coming from other web sites. The Citrello browser extension's toolbar panel may use
        the "Add to Citrello" requests (/api/clip/...) only."""
        origin = self.headers.get("Origin")
        if origin and origin.startswith(("chrome-extension://", "moz-extension://")):
            return urllib.parse.urlparse(self.path).path.startswith("/api/clip/")
        return origin is None or origin in (f"http://localhost:{PORT}", f"http://127.0.0.1:{PORT}")

    # ---------------- GET ----------------
    def latex_post(self, path):
        try:
            if path == "/api/latex/check":
                name = urllib.parse.unquote(self.headers.get("X-Filename", "main.tex"))
                raw = self.body()
                files = latex.read_project(raw, name)
                lid = secrets.token_hex(6)
                LATEX[lid] = {"files": files, "name": os.path.basename(name), "convert": None, "raw": raw,
                              "report": latex.check_project(files, library.load())}
                return self.send(200, latex_public(lid))
            if path == "/api/bibexports/add":
                b = self.json_body()
                return self.send(200, {"exports": latex.add_export(b.get("project") or None, str(b.get("path", "")),
                                                                   b.get("format") or "bibtex")})
            if path == "/api/bibexports/remove":
                return self.send(200, {"exports": latex.remove_export(str(self.json_body().get("path", "")))})
            m = re.fullmatch(r"/api/latex/(\w+)/arxiv", path)
            if m and m.group(1) in LATEX:
                lj = LATEX[m.group(1)]
                res = arxiv.prepare(arxiv.read_all(lj["raw"], lj["name"]), strip=self.json_body().get("strip", True))
                lj["arxiv"] = res["files"]
                return self.send(200, {"report": res["report"]})
            m = re.fullmatch(r"/api/latex/(\w+)/(import|convert)", path)
            if not m or m.group(1) not in LATEX:
                return self.send(404, {"error": "not found"})
            lid, lj, b = m.group(1), LATEX[m.group(1)], self.json_body()
            project = (b.get("project") or "").strip() or None
            if m.group(2) == "import":
                cs = [dict(c, _key=key) for _, key, c, _ in latex.bib_entries(lj["files"])]
                keymap = {}
                added, skipped = library.import_items(cs, project, "latex", keymap=keymap)
                lj["report"] = latex.check_project(lj["files"], library.load())
                # cited keys that are a different key in Citrello (the reference was already in the library)
                lj["renamed"] = {old: new for old, new in keymap.items()}
                return self.send(200, {**latex_public(lid), "imported": {"added": added, "skipped": skipped,
                                                                          "renamed": lj["renamed"]}})
            if lj.get("convert") and not lj["convert"].get("done"):
                return self.send(409, {"error": "Already converting"})
            start_latex_convert(lid, project, b.get("format") or "bibtex")
            return self.send(200, latex_public(lid))
        except (ValueError, zipfile.BadZipFile) as e:
            return self.send(400, {"error": str(e)})

    def account_post(self, action):
        b = self.json_body()
        try:
            if action == "start":
                bridge_client.start_sign_in(str(b.get("email", "")).strip())
                return self.send(200, {"ok": True})
            # where they found Citrello, one word for the anonymous counts: not sent when those are off
            found = str(b.get("from") or "") if usage_enabled() else ""
            if action == "verify":
                bridge_client.finish_sign_in(str(b.get("email", "")).strip(), str(b.get("code", "")),
                                             bool(b.get("newsletter")), bool(b.get("terms")), found)
            elif action == "google":
                bridge_client.google_sign_in(str(b.get("credential", "")), bool(b.get("newsletter")), bool(b.get("terms")), found)
            elif action == "word-google":  # the Word panel: signed in with Google in the browser
                r = bridge_client.word_sign_in(str(b.get("secret", "")), str(b.get("code", "")), found or "word")
                if r and (r.get("waiting") or r.get("code")):
                    return self.send(200, r)
            elif action == "ticket":
                r = bridge_client.ticket_sign_in(str(b.get("ticket", "")), str(b.get("key", "")))
                if r.get("already"):
                    return self.send(200, r)
            elif action == "options":
                return self.send(200, bridge_client.sign_in_options())
            elif action == "newsletter":
                bridge_client.set_newsletter(bool(b.get("on")))
            elif action == "remove-device":
                bridge_client.remove_device(str(b.get("device_id", "")))
            elif action == "signout":
                bridge_client.sign_out()
            elif action == "disconnect-ais":
                bridge_client.disconnect_ais()
            elif action == "delete":
                bridge_client.delete_account()
            else:
                return self.send(404, {"error": "not found"})
        except bridge_client.BridgeError as e:
            return self.send(400, {"error": str(e)})
        return self.send(200, account_status())

    def count_request(self, method, path):
        if not getattr(self, "_counted", False):
            self._counted = True
            if self.headers.get("X-Again") != "1":  # checked again by itself after a change: not another use
                count_use(usage.feature_for(method, path))

    def right_host(self):
        """The page must have been opened as this computer's own address: a web site whose name was pointed at this
        computer (DNS rebinding) would otherwise be able to read the library."""
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]").lower()
        return host in ("", "127.0.0.1", "localhost", "::1")

    def do_GET(self):
        if not self.right_host():
            return self.send(403, {"error": "Not allowed"})
        url = urllib.parse.urlparse(self.path)
        path, qs = url.path, urllib.parse.parse_qs(url.query)
        self.count_request("GET", path)
        if path == "/":
            with open(resource("ui.html"), "rb") as f:
                return self.send(200, f.read(), "text/html; charset=utf-8")
        if path == "/clip":  # the browser button's pop-up
            with open(resource("clip.html"), "rb") as f:
                return self.send(200, f.read(), "text/html; charset=utf-8")
        if path == "/api/status":
            cfg = load_config()
            name = profile_name() if logged_in() else None
            return self.send(200, {"version": VERSION, "pid": os.getpid(), "configured": bool(cfg.get("client_id") and cfg.get("client_secret")),
                                   "connected": bool(name), "name": name, "email": cfg.get("email", ""),
                                   "style": cfg.get("style", citeformat.DEFAULT_STYLE),
                                   "zotero_user": cfg.get("zotero_user", ""), "has_zotero_key": bool(cfg.get("zotero_key")),
                                   "welcome_done": cfg.get("welcome_done") == "1", "usage_stats": usage_enabled(),
                                   "signed_in": bool(bridge_client.load_account())})
        if path == "/login":
            cfg = load_config()
            state = secrets.token_urlsafe(16)
            OAUTH_STATES.add(state)
            return self.redirect(core.API + "/oauth/authorize?" + urllib.parse.urlencode(
                {"client_id": cfg.get("client_id", ""), "redirect_uri": REDIRECT,
                 "response_type": "code", "scope": "all", "state": state}))
        if path == "/callback":
            state = qs.get("state", [""])[0]
            if "code" not in qs or state not in OAUTH_STATES:
                msg = qs.get("error_description", qs.get("error", ["Login was cancelled."]))[0]
                return self.redirect("/?login_error=" + urllib.parse.quote(msg))
            OAUTH_STATES.discard(state)
            cfg = load_config()
            try:
                core._token_request({"grant_type": "authorization_code", "code": qs["code"][0],
                                        "redirect_uri": REDIRECT}, cfg["client_id"], cfg["client_secret"])
            except BaseException as e:
                return self.redirect("/?login_error=" + urllib.parse.quote(str(e)))
            return self.redirect("/?connected=1")
        m = re.fullmatch(r"/api/fulltext/find-free/(\w+)", path)
        if m and m.group(1) in FREE:
            return self.send(200, FREE[m.group(1)])
        m = re.fullmatch(r"/api/verify/(\w+)", path)
        if m and m.group(1) in VERIFY:
            return self.send(200, VERIFY[m.group(1)])
        if path == "/api/library/search.txt":  # for the Word button's "Insert citation"
            data = library.load()
            hits = library.search(data, qs.get("q", [""])[0])[:10]  # Word's InputBox shows ~1000 characters
            return self.send(200, "\n".join(f"{it['key']}|{library.short_ref(it)[:75]}" for it in hits),
                             "text/plain; charset=utf-8")
        if path == "/api/library/search.tsv":  # the Word tab's citation dialog
            data = library.load()
            n = max(1, min(int(qs.get("n", ["40"])[0] or 40), 5000))
            rows = []
            for it in library.search(data, qs.get("q", [""])[0])[:n]:
                c = it["csl"]
                mark = {"problem": "⚠ ", "check": ""}.get(it.get("reliability"), "")
                where = c.get("container-title") or c.get("publisher") or ""
                text = f"{mark}{library.short_ref(it)}" + (f" — {where}" if where else "")
                rows.append(it["key"] + "\t" + text.replace("\t", " ").replace("\n", " ")[:180])
            return self.send(200, "\n".join(rows), "text/plain; charset=utf-8")
        if path == "/api/ping":
            return self.send(200, "ok", "text/plain; charset=utf-8")
        if path == "/api/styles/check":  # Word's style dialog: is this a usable style id?
            try:
                info = citeformat.install_style(qs.get("id", [""])[0])
            except Exception as e:
                return self.send(400, str(e), "text/plain; charset=utf-8")
            return self.send(200, info["title"], "text/plain; charset=utf-8")
        if path == "/api/styles.txt":  # for the Word button
            lines = [f"{s['id']}|{s['title']}" for s in citeformat.list_styles()]
            return self.send(200, "\n".join(lines), "text/plain; charset=utf-8")
        if path == "/api/word":
            return self.send(200, word_addin.status())
        if path == "/api/word/Citrello.bas":
            return self.send(200, word_addin.bas_file().encode("cp1252", "replace"), "application/octet-stream",
                             {"Content-Disposition": "attachment; filename=Citrello.bas"})
        if path == "/api/library":
            data = library.load()
            q, project = qs.get("q", [""])[0], qs.get("project", [""])[0]
            items = library.search(data, q, None if project in ("", "*", "-") else project)
            if project == "-":
                items = [it for it in items if not it.get("projects")]
            return self.send(200, {"total": len(data["items"]), "projects": data["projects"],
                                   "deleted": len(data.get("trash") or []),
                                   "path": library.library_path(), "items": [item_public(it) for it in items]})
        if path == "/api/research-map":  # the last research map made (or none)
            return self.send(200, {"map": research_map.saved(), "me": research_map.me()})
        if path == "/api/research-map/places":  # "Where are you?": institutions by name (OpenAlex)
            try:
                return self.send(200, {"places": research_map.find_institutions(str(qs.get("q", [""])[0])[:120])})
            except research_map.MapError as e:
                return self.send(400, {"error": str(e)})
        if path == "/api/library/checking":  # papers Word is checking claims against that aren't in the library
            return self.send(200, {"items": [item_public(it) for it in library.load().get("checking") or []]})
        if path == "/api/library/deleted":  # what was deleted in the last 30 days, newest first
            return self.send(200, {"items": [dict(item_public(t["item"]), id=t["item"]["id"], at=t["at"])
                                             for t in reversed(library.load().get("trash") or [])][:500]})
        if path == "/api/library/item":  # the Library's detail panel
            data = library.load()
            it = library.get(data, qs.get("key", [""])[0])
            if not it:
                return self.send(404, {"error": "Not found"})
            out = item_public(it)
            c = it["csl"]
            out["names"] = [(" ".join(x for x in (a.get("given"), a.get("family")) if x) or a.get("literal", ""))
                            for a in c.get("author", [])]
            out.update(volume=c.get("volume", ""), issue=c.get("issue", ""), page=c.get("page", ""),
                       url=c.get("URL", ""), raw=it.get("raw", ""), fulltext_info=fulltext.summary(it), card=it.get("card"))
            style = qs.get("style", [""])[0] or load_config().get("style") or "apa"
            try:
                r = citeformat.Renderer(style, {it["key"]: c})
                i = r.add([{"key": it["key"]}])
                strip = lambda h: html.unescape(re.sub(r"<[^>]+>", "", h)).strip()  # noqa: E731
                out["formatted"] = {"style": r.info["title"], "citation": strip(r.render(i)),
                                    "reference": strip(r.bibliography()[0])}
            except Exception as e:
                out["formatted"] = {"error": str(e)}
            return self.send(200, out)
        if path == "/api/fulltext/text":  # the paper's text, as Citrello and the AI see it
            it = library.get_any(library.load(), qs.get("key", [""])[0])
            text = fulltext.read(it) if it else None
            if not text:
                return self.send(404, {"error": "No full text for this reference."})
            return self.send(200, text, "text/plain; charset=utf-8",
                             {"Content-Disposition": "attachment; filename*=UTF-8''" + urllib.parse.quote(it["key"] + ".txt")})
        if path == "/api/library/export":
            data = library.load()
            project = qs.get("project", [""])[0]
            items = library.search(data, qs.get("q", [""])[0], None if project in ("", "*", "-") else project)
            fmt = qs.get("fmt", ["ris"])[0]
            fd, tmp = tempfile.mkstemp(suffix="." + fmt)
            os.close(fd)
            library.export(items, fmt, tmp)
            with open(tmp, "rb") as f:
                body = f.read()
            os.remove(tmp)
            name = f"citrello_{(project if project not in ('', '*', '-') else 'library')}.{fmt}"
            name = re.sub(r"[^\w\-. ]", "_", name)
            return self.send(200, body, "application/octet-stream",
                             {"Content-Disposition": "attachment; filename*=UTF-8''" + urllib.parse.quote(name)})
        if path == "/api/word-addin/suggest":  # the Word add-in: papers by the author the writer just typed
            q = lambda k: qs.get(k, [""])[0]  # noqa: E731
            return self.send(200, word_suggest(q("first"), q("second"), q("year"), typing=q("typing") == "1", guess=q("guess") != "0"))
        if path == "/api/ai/session":  # the page calls Citrello's server for Claude checks with this account's token
            a = bridge_client.load_account()
            return self.send(200, {"signed_in": bool(a), "token": a and a.get("token"), "email": a and a.get("email"),
                                   "bridge": bridge_client.BRIDGE})
        if path == "/api/sample-paper":  # a short paper with typical mistakes planted in it (Home's tours)
            return self.send(200, doccheck.sample_paper(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                             {"Content-Disposition": "attachment; filename*=UTF-8''" + urllib.parse.quote(doccheck.SAMPLE_NAME)})
        if path == "/api/styles/search":
            return self.send(200, {"styles": citeformat.search_styles(qs.get("q", [""])[0])})
        if path == "/api/styles":
            return self.send(200, {"styles": citeformat.list_styles(),
                                   "default": load_config().get("style", citeformat.DEFAULT_STYLE)})
        if path == "/api/codex":
            return self.send(200, codex_config.status(connector_command()))
        if path == "/api/account":
            return self.send(200, account_status())
        if path == "/api/doccheck/recent":
            return self.send(200, {"checks": recent_checks()})
        m = re.fullmatch(r"/api/doccheck/(\w+)", path)
        if m and load_check(m.group(1)):
            return self.send(200, check_public(m.group(1)))
        m = re.fullmatch(r"/api/doccheck/(\w+)/fixed\.docx", path)
        if m and load_check(m.group(1)) and CHECKS[m.group(1)].get("fixed_path"):
            c = CHECKS[m.group(1)]
            name = os.path.basename(c["fixed_path"])
            return self.send(200, open(c["fixed_path"], "rb").read(),
                             "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                             {"Content-Disposition": "attachment; filename*=UTF-8''" + urllib.parse.quote(name)})
        m = re.fullmatch(r"/api/doccheck/(\w+)/report\.csv", path)
        if m and m.group(1) in CHECKS and CHECKS[m.group(1)].get("report"):
            c = CHECKS[m.group(1)]
            out = os.path.join(c["dir"], "report.csv")
            core.write_check_csv(c["report"]["refs"], out)
            name = os.path.splitext(c["name"])[0] + "_reference_check.csv"
            return self.send(200, open(out, "rb").read(), "text/csv; charset=utf-8",
                             {"Content-Disposition": "attachment; filename*=UTF-8''" + urllib.parse.quote(name)})
        if path == "/api/update":
            return self.send(200, updater.public(updater.check(bool(qs.get("force")), store_package())))
        if path == "/api/update/progress":
            return self.send(200, updater.STATE)
        if path == "/api/bibexports":
            return self.send(200, {"exports": latex.list_exports()})
        m = re.fullmatch(r"/api/latex/(\w+)", path)
        if m and m.group(1) in LATEX:
            return self.send(200, latex_public(m.group(1)))
        m = re.fullmatch(r"/api/latex/(\w+)/(bib|converted|renamed|arxiv\.zip)", path)
        if m and m.group(1) in LATEX:
            lj = LATEX[m.group(1)]
            if m.group(2) == "arxiv.zip":
                if not lj.get("arxiv"):
                    return self.send(404, {"error": "Not prepared yet"})
                body, ctype = arxiv.zip_bytes(lj["arxiv"]), "application/zip"
                fname = re.sub(r"\.zip$|\.tex$", "", lj["name"], flags=re.I) + "_arxiv.zip"
            elif m.group(2) == "bib":
                name, text, _ = latex.fixed_bib(lj["files"], lj["report"], library.load(), qs.get("fmt", ["bibtex"])[0])
                body, fname, ctype = text.encode("utf-8"), os.path.basename(name), "application/x-bibtex"
            elif m.group(2) == "renamed":
                files = {n: latex.replace_cite_keys(t, lj.get("renamed") or {}) for n, t in lj["files"]["tex"].items()}
                body = latex.zip_files({n: t for n, t in files.items() if t != lj["files"]["tex"][n]})
                fname, ctype = re.sub(r"\.zip$|\.tex$", "", lj["name"], flags=re.I) + "_keys.zip", "application/zip"
            else:
                conv = lj.get("convert") or {}
                if not conv.get("result"):
                    return self.send(404, {"error": "Not converted yet"})
                body = latex.zip_files(conv["result"]["files"])
                fname, ctype = re.sub(r"\.zip$|\.tex$", "", lj["name"], flags=re.I) + "_citrello.zip", "application/zip"
            return self.send(200, body, ctype,
                             {"Content-Disposition": "attachment; filename*=UTF-8''" + urllib.parse.quote(fname)})
        if path == "/api/claude":
            return self.send(200, claude_status())
        m = re.fullmatch(r"/api/job/(\w+)", path)
        if m and m.group(1) in JOBS:
            return self.send(200, JOBS[m.group(1)].public())
        m = re.fullmatch(r"/api/job/(\w+)/file/([^/]+)", path)
        if m and m.group(1) in JOBS:
            job, name = JOBS[m.group(1)], urllib.parse.unquote(m.group(2))
            allowed = set(job.result["files"].values()) if job.result else set()
            if job.check_csv:
                allowed.add(job.check_csv)
            if name in allowed:
                with open(os.path.join(job.dir, name), "rb") as f:
                    data = f.read()
                ctype = ("application/vnd.openxmlformats-officedocument.wordprocessingml.document"
                         if name.endswith(".docx") else "application/octet-stream")
                disp = "attachment; filename*=UTF-8''" + urllib.parse.quote(name)
                return self.send(200, data, ctype, {"Content-Disposition": disp})
        self.send(404, {"error": "not found"})

    # ---------------- library / documents / connections ----------------
    def library_post(self, path):
        try:
            if path == "/api/library/add":
                b = self.json_body()
                results = []
                for line in [l.strip() for l in b.get("text", "").splitlines() if l.strip()]:
                    try:
                        it, created, how = library.add_reference(line, (b.get("project") or "").strip() or None,
                                                                 email=load_config().get("email"))
                        results.append({"ok": True, "created": created, "how": how, "item": item_public(it)})
                    except Exception as e:
                        results.append({"ok": False, "text": line[:120], "error": str(e)})
                return self.send(200, {"results": results})
            if path == "/api/clip/missing":  # the extension: papers without their text, to notice them when opened
                return self.send(200, {"missing": [{"key": it["key"], "doi": core.norm_doi(it["csl"].get("DOI") or ""),
                                                    "title": core.norm_ascii(it["csl"].get("title") or "")[:120]}
                                                   for it in library.load()["items"] if not it.get("fulltext")][:20000]})
            if path == "/api/research-map/build":  # "Your research map": from the library's DOIs and OpenAlex
                try:
                    return self.send(200, {"map": research_map.build_and_save()})
                except research_map.MapError as e:
                    return self.send(400, {"error": str(e)})
            if path == "/api/research-map/me":  # the user's own place on the map (or clear it)
                b = self.json_body()
                return self.send(200, {"me": research_map.set_me(b.get("me"))})
            if path == "/api/supervisor/card-input":  # paper cards: the text Claude reads (the page sends it to the bridge)
                b = self.json_body()
                keys = [str(k) for k in (b.get("keys") or [])][:200] or supervisor.needing()
                return self.send(200, {"papers": supervisor.inputs(keys, int(b.get("limit") or 4)),
                                       "waiting": len(supervisor.needing(keys))})
            if path == "/api/supervisor/card-save":  # paper cards: Claude's card, its quotes checked against the text
                b = self.json_body()
                try:
                    return self.send(200, {"card": supervisor.save(str(b.get("key", "")), b.get("card") or {})})
                except ValueError as e:
                    return self.send(404, {"error": str(e)})
            if path == "/api/supervisor/cards-needed":  # how many papers (these, or all) have text but no card
                b = self.json_body()
                keys = [str(k) for k in (b.get("keys") or [])] or None
                return self.send(200, {"n": len(supervisor.needing(keys))})
            if path == "/api/clip/search":  # the extension's Cite panel in Overleaf: find references to cite
                b = self.json_body()
                data = library.load()
                project = str(b.get("project") or "").strip() or None
                items = library.search(data, str(b.get("q", ""))[:300], project if project in data["projects"] else None, 20)
                return self.send(200, {"items": [cite_entry(it) for it in items], "total": len(data["items"]),
                                       "projects": data["projects"]})
            if path == "/api/clip/cite-add":  # the Cite panel: a DOI, link or reference that isn't in the library yet
                b = self.json_body()
                text = str(b.get("text", "")).strip()[:3000]
                if not text:
                    return self.send(400, {"error": "Paste a DOI, a link or a reference first."})
                try:
                    it, created, _ = library.add_reference(text, (b.get("project") or "").strip() or None,
                                                           email=load_config().get("email"))
                except ValueError as e:
                    return self.send(400, {"error": str(e)})
                return self.send(200, dict(cite_entry(it), created=created))
            if path == "/api/clip/cited":  # the Cite panel put a citation in the text (only counted, see usage.py)
                return self.send(200, {"ok": True})
            if path == "/api/clip/biblink":  # the Cite panel in Overleaf: the account's .bib link (the web app answers itself)
                return self.send(200, biblink_info(bool(self.json_body().get("make"))))
            if path == "/api/clip/preview":  # browser button: what is this page?
                b = self.json_body()
                rec = library.resolve_clip(str(b.get("url", ""))[:2000], str(b.get("title", ""))[:500],
                                           b.get("meta") if isinstance(b.get("meta"), dict) else {},
                                           str(b.get("sel", ""))[:3000], load_config().get("email"))
                data = library.load()
                existing, _ = library.find_duplicate(data, rec["csl"]) if rec["csl"].get("title") else (None, None)
                return self.send(200, {"rec": {k: rec.get(k) for k in ("csl", "checks", "reliability", "source", "raw")},
                                       "existing": existing["key"] if existing else None,
                                       "existing_fulltext": bool(existing and existing.get("fulltext")),  # in the library, text or not
                                       "projects": data["projects"]})
            if path == "/api/clip/add":  # browser button: the user clicked "Add"
                b = self.json_body()
                rec = b.get("rec") or {}
                if not isinstance(rec.get("csl"), dict) or not rec["csl"].get("title"):
                    return self.send(400, {"error": "Nothing to add."})
                with library.editing() as data:
                    it, created, _ = library.add_csl(data, rec["csl"], (b.get("project") or "").strip() or None,
                                                     str(rec.get("source") or "web"), raw=str(rec.get("raw") or "")[:2000],
                                                     extra={"checks": rec.get("checks") or [],
                                                            "reliability": rec.get("reliability") or "check"})
                    key = it["key"]
                return self.send(200, {"key": key, "created": created})
            if path == "/api/fulltext/attach":  # a PDF: its text is kept for one reference, or matched to one
                data = self.body()
                key = urllib.parse.unquote(self.headers.get("X-Key", "")).strip() or None
                res = fulltext.attach_pdf(data, key)
                if res.get("unmatched") and res.get("doi") and self.headers.get("X-Add-Missing") == "1":
                    it, created, _ = library.add_reference("doi:" + res["doi"],  # not in the library yet: add it
                                                           urllib.parse.unquote(self.headers.get("X-Project", "")).strip() or None,
                                                           email=load_config().get("email"))
                    res = dict(fulltext.attach_pdf(data, it["key"]), how="added", created=created)
                return self.send(200, res)
            if path == "/api/fulltext/find-free":  # free copies for the references shown that have no full text
                b = self.json_body()
                if b.get("auto"):  # the automatic background search, a few papers at a time
                    keys = [] if os.environ.get("CITRELLO_NO_AUTO_FREE") else fulltext.auto_free_keys(max(1, min(int(b["auto"]), 10)))
                    return self.send(200, {"id": start_find_free(keys) if keys else None, "n": len(keys)})
                data = library.load()
                project = b.get("project") or ""
                if b.get("keys"):  # just these (e.g. the papers a document cites)
                    wanted = set(map(str, b["keys"]))
                    items = [it for it in data["items"] if it["key"] in wanted]
                else:
                    items = library.search(data, b.get("q", ""), None if project in ("", "*", "-") else project)
                keys = [it["key"] for it in items if not it.get("fulltext") and it["csl"].get("DOI")]
                if not keys:
                    return self.send(400, {"error": "Every reference shown with a DOI already has its full text."})
                return self.send(200, {"id": start_find_free(keys), "n": len(keys)})
            if path == "/api/fulltext/remove":
                fulltext.remove(str(self.json_body().get("key", "")))
                return self.send(200, {"ok": True})
            if path == "/api/clip/pdf":  # the extension on a PDF itself: its text goes to the matching reference
                data = self.body()
                res = fulltext.attach_pdf(data)
                if res.get("unmatched") and res.get("doi"):  # not in the library yet: add it by its DOI
                    it, created, _ = library.add_reference("doi:" + res["doi"],
                                                           urllib.parse.unquote(self.headers.get("X-Project", "")).strip() or None,
                                                           email=load_config().get("email"))
                    res = dict(fulltext.attach_pdf(data, it["key"]), how="added", created=created)
                return self.send(200, res)
            if path == "/api/clip/import-zotero":  # the extension read the open Zotero (its local API): import it
                b = self.json_body()
                entries, cols = b.get("items"), b.get("collections")
                if not isinstance(entries, list) or not isinstance(cols or [], list):
                    return self.send(400, {"error": "Nothing to import from Zotero."})
                return self.send(200, library.import_zotero_entries(entries[:100000], cols or [],
                                                                     str(b.get("project") or "").strip() or None))
            if path == "/api/clip/fulltext":  # browser button: the paper's text from its page, or its PDF
                key = urllib.parse.unquote(self.headers.get("X-Key", "")).strip()
                data = self.body()
                if data.startswith(b"%PDF"):
                    check = self.headers.get("X-Check-Title") == "1"  # the bulk fetch: make sure it's this paper
                    return self.send(200, dict(fulltext.attach_pdf(data, key, check_title=check), how="pdf"))
                b = json.loads(data or b"{}")
                if b.get("from") == "zotero":  # the text Zotero extracted from the paper's PDF (its local API)
                    return self.send(200, dict(fulltext.attach(key, fulltext.clean(str(b.get("text", ""))), "pdf"), how="pdf"))
                text = fulltext.clean_page(str(b.get("text", "")))
                if self.headers.get("X-Check-Title") == "1" and b.get("page_title"):  # fetched by itself: is it this paper?
                    it = library.get_any(library.load(), key)
                    if it and not fulltext.same_paper(it, str(b["page_title"])[:500] + " " + text):
                        return self.send(400, {"error": "The page is about another paper, so its text wasn't kept."})
                return self.send(200, dict(fulltext.attach(key, text, "page"), how="page"))
            if path == "/api/library/delete":
                return self.send(200, {"deleted": library.delete(self.json_body().get("keys", []))})
            if path == "/api/library/restore":  # Recently deleted: back into the library
                return self.send(200, {"restored": library.restore_deleted(map(str, self.json_body().get("ids") or []))})
            if path == "/api/library/empty-deleted":
                return self.send(200, {"deleted": library.empty_trash()})
            if path == "/api/library/projects-bulk":  # selection bar: add to / move to / remove from a project
                b = self.json_body()
                keys = [str(k) for k in b.get("keys", [])]
                if not keys:
                    return self.send(400, {"error": "Select some references first."})
                n = library.change_projects(keys, b.get("add") or [], b.get("remove") or [],
                                            b.get("replace") if isinstance(b.get("replace"), list) else None)
                return self.send(200, {"changed": n})
            if path == "/api/library/project-rename":  # sidebar: rename a project everywhere
                b = self.json_body()
                try:
                    return self.send(200, {"changed": library.rename_project(b.get("old"), b.get("new"))})
                except ValueError as e:
                    return self.send(400, {"error": str(e)})
            if path == "/api/library/project-delete":  # sidebar: delete a project, its references stay
                try:
                    return self.send(200, {"changed": library.delete_project(self.json_body().get("name"))})
                except ValueError as e:
                    return self.send(400, {"error": str(e)})
            if path == "/api/library/projects":
                b = self.json_body()
                return self.send(200, item_public(library.set_projects(b["key"], b.get("projects", []))))
            if path == "/api/library/import":
                name = urllib.parse.unquote(self.headers.get("X-Filename", ""))
                project = urllib.parse.unquote(self.headers.get("X-Project", "")).strip() or None
                text = self.body().decode("utf-8-sig", errors="replace")
                added, skipped = library.import_items(library.parse_any(text, name), project, "import")
                return self.send(200, {"added": added, "skipped": skipped})
            if path == "/api/library/import-mendeley":
                if not logged_in():
                    return self.send(400, {"error": "Connect your Mendeley account first (Settings)."})
                added, skipped = library.import_from_mendeley(self.json_body().get("project") or None)
                return self.send(200, {"added": added, "skipped": skipped})
            if path == "/api/library/export-mendeley":
                if not logged_in():
                    return self.send(400, {"error": "Connect your Mendeley account first (Settings)."})
                b = self.json_body()
                data = library.load()
                items = library.search(data, b.get("q", ""), b.get("project") or None)
                added, present = library.export_to_mendeley(items)
                return self.send(200, {"added": added, "present": present})
            if path == "/api/library/import-zotero-local":  # Zotero on this computer: no account or key
                try:
                    return self.send(200, zotero_local.import_library(self.json_body().get("project") or None))
                except zotero_local.ZoteroNotFound as e:
                    return self.send(400, {"error": str(e)})
            if path == "/api/library/import-zotero":
                b = self.json_body()
                cfg = load_config()
                user, key = (b.get("user") or cfg.get("zotero_user", "")).strip(), (b.get("key") or cfg.get("zotero_key", "")).strip()
                if not (user and key):
                    return self.send(400, {"error": "Enter your Zotero user ID and API key."})
                save_user_config(zotero_user=user, zotero_key=key)
                added, skipped = library.import_from_zotero(user, key, b.get("project") or None)
                return self.send(200, {"added": added, "skipped": skipped})
            if path == "/api/doc/update":
                data = self.body()
                if not data.startswith(b"PK"):
                    return self.send(400, {"error": "That file is not a Word .docx document."})
                job = Job(urllib.parse.unquote(self.headers.get("X-Filename", "document.docx")), data)
                JOBS[job.id] = job
                style = urllib.parse.unquote(self.headers.get("X-Style", "")) or load_config().get("style")
                out = os.path.splitext(job.filename)[0] + "_formatted.docx"
                res = citeformat.update_document(job.docx, os.path.join(job.dir, out), style)
                job.state = "done"
                job.result = {"files": {"docx": out}, "citations": res["citations"], "markers": res["markers"],
                              "entries": res["entries"], "style": res["style"]["title"], "report": res["report"]}
                return self.send(200, {"id": job.id, "result": job.result})
            if path == "/api/styles/add":
                b = self.json_body()
                try:
                    info = citeformat.install_style(str(b.get("id", "")))  # downloads it once, tries it
                except ValueError as e:
                    return self.send(400, {"error": str(e)})
                except OSError:
                    return self.send(400, {"error": "Couldn't download the style. Check your internet connection."})
                if b.get("default", True):
                    save_user_config(style=info["id"])
                return self.send(200, info)
            if path == "/api/library/verify":
                b = self.json_body()
                data = library.load()
                project = b.get("project") or ""
                items = library.search(data, b.get("q", ""), None if project in ("", "*", "-") else project)
                if project == "-":
                    items = [it for it in items if not it.get("projects")]
                keys = b.get("keys") or [it["key"] for it in items]
                if not keys:
                    return self.send(400, {"error": "No references to verify."})
                return self.send(200, {"id": start_verify(keys, bool(b.get("include_verified")))})
            if path == "/api/doc/update-file":  # called by the Word button
                b = self.json_body()
                try:
                    msg, _ = word_addin.update_file(b.get("path", ""), (b.get("style") or "").strip() or None,
                                                    load_config().get("style"))
                except Exception as e:
                    traceback.print_exc()
                    return self.send(400, str(e), "text/plain; charset=utf-8")
                return self.send(200, msg, "text/plain; charset=utf-8")
            if path.startswith("/api/word/") and path in ("/api/word/cite", "/api/word/marker",
                                                           "/api/word/items", "/api/word/render"):
                b = self.json_body()
                try:
                    if path == "/api/word/cite":
                        group = [{"key": str(g.get("key", "")), "locator": (g.get("locator") or "").strip() or None,
                                  "label": "page", "prefix": (g.get("prefix") or "").strip() or None,
                                  "suppress": bool(g.get("suppress"))} for g in b.get("items", []) if g.get("key")]
                        if not group:
                            raise ValueError("Choose at least one reference.")
                        out = citeformat.code_for_group(group)
                    elif path == "/api/word/marker":
                        m = citeformat.MARKER_RE.fullmatch(b.get("text", "").strip())
                        group = citeformat.parse_marker(m.group(1)) if m else None
                        if not group:
                            raise ValueError(f"Not a citation marker: {b.get('text', '')!r}")
                        out = citeformat.code_for_group(group)
                    elif path == "/api/word/items":
                        out = "\n".join("\t".join(x.replace("\t", " ") for x in row)
                                        for row in citeformat.items_from_code(b.get("code", "")))
                    else:
                        style = (b.get("style") or "").strip() or load_config().get("style")
                        out = citeformat.render_lines(citeformat.render_codes(b.get("codes", []), style))
                except Exception as e:
                    traceback.print_exc()
                    return self.send(400, str(e), "text/plain; charset=utf-8")
                return self.send(200, out, "text/plain; charset=utf-8")
            if path == "/api/word/install":
                return self.send(200, word_addin.install())
            if path == "/api/word/remove":
                return self.send(200, word_addin.remove())
            if path == "/api/codex/connect":
                return self.send(200, codex_config.connect(connector_command()))
            if path == "/api/claude/install-extension":
                return self.send(200, install_extension())
            if path == "/api/claude/connect-auto":
                return self.send(200, connect_automatically())
            if path == "/api/claude/show-extension":
                p = extension_path()
                if p:
                    show_in_explorer(p)
                return self.send(200, {"path": p})
            if path == "/api/claude/connect":
                return self.send(200, claude_connect())
        except Exception as e:
            traceback.print_exc()
            return self.send(400, {"error": str(e)})
        return None

    # ---------------- POST ----------------
    def do_POST(self):
        if not self.same_origin():
            return self.send(403, {"error": "forbidden"})
        path = urllib.parse.urlparse(self.path).path
        self.count_request("POST", path)
        if path == "/api/usage/feature":  # something done in the page itself (a tour, a claim check, Cite in Word)
            name = str(self.json_body().get("name", ""))
            count_use(name if name in usage.FEATURES else None)
            return self.send(200, {"ok": True})
        if path == "/api/config":
            b = self.json_body()
            save_user_config(**{k: (b.get(k) or "").strip() for k in
                                ("client_id", "client_secret", "email", "style", "zotero_user", "zotero_key",
                                 "welcome_done", "usage_stats") if k in b})
            return self.send(200, {"ok": True})
        if path == "/api/logout":
            with contextlib.suppress(OSError):
                os.remove(core.TOKEN_FILE)
            return self.send(200, {"ok": True})
        if path == "/api/upload":
            data = self.body()
            if not data.startswith(b"PK"):
                return self.send(400, {"error": "That file is not a Word .docx document."})
            name = urllib.parse.unquote(self.headers.get("X-Filename", "article.docx"))
            job = Job(name, data)
            JOBS[job.id] = job
            job.run(analyse, bool(self.headers.get("X-Offline")))
            return self.send(200, {"id": job.id})
        m = re.fullmatch(r"/api/job/(\w+)/convert", path)
        if m and m.group(1) in JOBS:
            job, b = JOBS[m.group(1)], self.json_body()
            if job.state not in ("ready", "done"):
                return self.send(409, {"error": "busy"})
            push = bool(b.get("push")) and logged_in()
            styles = [s for s in b.get("styles", ["bracket", "superscript"])
                      if s in ("bracket", "superscript", "paren")] or ["bracket"]
            job.run(convert, push, styles, b.get("style"), (b.get("project") or "").strip() or None)
            return self.send(200, {"ok": True})
        handled = self.library_post(path)
        if handled is not None:
            return handled
        if path.startswith("/api/account/"):
            return self.account_post(path[len("/api/account/"):])
        if path == "/api/doccheck":
            data = self.body()
            name = urllib.parse.unquote(self.headers.get("X-Filename", "document.docx"))
            if data.startswith(b"%PDF"):
                name = os.path.splitext(name)[0] + ".pdf"
            elif not data.startswith(b"PK"):
                return self.send(400, {"error": "Choose a Word document (.docx) or a PDF. For LaTeX, use LaTeX and Overleaf below."})
            # from citrello.app's checker: its results come next (/report), so the paper isn't checked twice
            cid = start_check(name, data, self.headers.get("X-Results-Follow") != "1", self.headers.get("X-Again") == "1")
            out = {"id": cid}
            if self.headers.get("X-Look") == "1":  # the Word add-in: what kind of document is it, before the check
                try:
                    out["look"] = docconvert.look(CHECKS[cid]["path"])
                except Exception:  # an odd file: the check itself says what's wrong
                    out["look"] = {"foreign": False, "own": False}
            return self.send(200, out)
        m = re.fullmatch(r"/api/doccheck/(\w+)/report", path)
        if m and m.group(1) in CHECKS:
            c = CHECKS[m.group(1)]
            if c.get("state") != "waiting":
                return self.send(409, {"error": "Already checked."})
            if not use_report(m.group(1), self.json_body().get("report")):  # not usable: checked here after all
                c["state"] = "checking"
                threading.Thread(target=c.pop("run"), daemon=True).start()
                return self.send(200, {**check_public(m.group(1)), "reused": False})
            c.pop("run", None)
            return self.send(200, {**check_public(m.group(1)), "reused": True})
        m = re.fullmatch(r"/api/doccheck/(\w+)/forget", path)
        if m:
            forget_check(m.group(1))
            return self.send(200, {"checks": recent_checks()})
        m = re.fullmatch(r"/api/doccheck/(\w+)/fix", path)
        if m and load_check(m.group(1)) and CHECKS[m.group(1)].get("report"):
            c = CHECKS[m.group(1)]
            b = self.json_body()
            out = os.path.join(c["dir"], os.path.splitext(c["name"])[0] + "-citrello.docx")
            try:
                c["fixed"] = doccheck.fix(c["path"], c["report"], out, b.get("style") or load_config().get("style"),
                                          (b.get("project") or "").strip() or None, b.get("replacements") or None)
                c["fixed_path"] = out
                save_check(m.group(1))
            except ValueError as e:
                return self.send(400, {"error": str(e)})
            return self.send(200, check_public(m.group(1)))
        if path == "/api/word-addin/from-file":  # the document as it is now: its paragraphs, converted, without asking Word
            c = CHECKS.get(self.headers.get("X-Check", ""))
            if not c or not c.get("word_plan"):
                return self.send(404, {"error": "Check the document first."})
            now = os.path.join(c["dir"], "now.docx")
            try:
                with open(now, "wb") as f:
                    f.write(self.body())
                wanted = [c["word_plan"].targets[int(x)] for x in self.headers.get("X-Paragraphs", "").split(",") if x]
                return self.send(200, {"paragraphs": docconvert.from_file(c["word_plan"], now, wanted)})
            except Exception as e:  # the add-in asks Word for them instead
                return self.send(400, {"error": str(e)})
            finally:
                with contextlib.suppress(OSError):
                    os.remove(now)
        m = re.fullmatch(r"/api/word-addin/(plan|convert|retag|fixes|notes|add-papers)", path)
        if m:  # the Word add-in: turning the document's other citations into its own (docconvert.py)
            b = self.json_body()
            c = CHECKS.get(str(b.get("id", "")))
            if not c or not c.get("report"):
                return self.send(404, {"error": "Check the document first."})
            try:
                if m.group(1) == "plan":
                    c["word_plan"], summary = docconvert.make_plan(c["path"], c["report"])
                    return self.send(200, summary)
                if not c.get("word_plan"):
                    return self.send(400, {"error": "Check the document first."})
                if m.group(1) == "fixes":
                    return self.send(200, docconvert.fixes(c["word_plan"]))
                if m.group(1) == "notes":
                    return self.send(200, {"notes": docconvert.notes(c["word_plan"])})
                if m.group(1) == "add-papers":  # the document's papers go to the library
                    keys = b.get("keys")
                    return self.send(200, docconvert.add_papers(c["word_plan"], [str(k) for k in keys] if isinstance(keys, list) else None,
                                                                str(b.get("project") or "").strip()[:120] or None))
                if m.group(1) == "retag":  # citations that only need another label (Mendeley Cite's)
                    return self.send(200, {"tags": [docconvert.retag(c["word_plan"], t) for t in b.get("tags") or []]})
                ooxml, n = docconvert.convert_ooxml(c["word_plan"], str(b.get("ooxml", "")))
                return self.send(200, {"ooxml": ooxml, "count": n})
            except ValueError as e:
                return self.send(400, {"error": str(e)})
        if path == "/api/word-addin/paper-text":  # the Word add-in: a cited paper's text, found if needed
            b = self.json_body()
            r = sources.word_paper_text(str(b.get("key", "")), b.get("csl") or {}, b.get("search", True) is not False,
                                        b.get("add", True) is not False)
            if b.get("text") and r["status"] != "text":  # got in the browser, with the person's access
                words = fulltext.attach(r["key"], fulltext.clean(str(b["text"])), "page")["words"]
                r = dict(r, status="text", changed=True, words=words)
            return self.send(200, r)
        if path == "/api/word-addin/texts":  # the Word add-in: which of the document's papers have their text here
            return self.send(200, {"status": sources.word_texts([p for p in self.json_body().get("papers") or [] if isinstance(p, dict)][:2000])})
        if path == "/api/word-addin/claim-item":  # the Word add-in: what Claude reads for the citation clicked
            b = self.json_body()
            return self.send(200, sources.word_claim_item(str(b.get("paragraph", ""))[:20000], b.get("at", 0),
                                                          [str(k) for k in b.get("keys", [])][:20]))
        if path == "/api/word-addin/items":  # the Word add-in: what a citation stores about each paper
            data = library.load()
            out = []
            for k in [str(k) for k in self.json_body().get("keys", [])][:50]:
                it = library.get(data, k)
                if it:
                    out.append({"key": it["key"], "csl": it["csl"]})
            return self.send(200, {"items": out})
        if path == "/api/word-addin/render":  # the Word add-in: every citation in the document, and its reference list
            b = self.json_body()
            try:
                return self.send(200, word_render(str(b.get("style") or load_config().get("style") or "apa"),
                                                  b.get("citations") or []))
            except ValueError as e:
                return self.send(400, {"error": str(e)})
        if path == "/api/sources/library-candidates":  # papers in the library that may support a sentence
            b = self.json_body()
            return self.send(200, {"papers": sources.library_candidates(str(b.get("claim", ""))[:1200], [str(k) for k in b.get("exclude", [])])})
        if path == "/api/sources/open-candidates":  # open-access papers that may support it (Find another reference)
            b = self.json_body()
            many = lambda k: [str(x)[:300] for x in b.get(k) or []][:80]  # noqa: E731
            try:
                return self.send(200, {"papers": sources.open_candidates(str(b.get("claim", ""))[:1200], many("queries"),
                                                                         many("exclude"), many("seen"))})
            except ValueError as e:
                return self.send(502, {"error": str(e)})
        if path == "/api/sources/open-keep":  # the one the person chose
            b = self.json_body()
            try:
                return self.send(200, sources.open_keep(str(b.get("doi", "")), b.get("library") is True,
                                                        str(b.get("project") or "").strip()[:120] or None,
                                                        [str(k) for k in (b.get("avoid") or [])[:3000]]))
            except ValueError as e:
                return self.send(400, {"error": str(e)})
        if path == "/api/sources/open-read":  # its free copy (the PDF is the body, if there is one): what Claude reads of it
            head = lambda k: urllib.parse.unquote(self.headers.get(k, ""))  # noqa: E731
            return self.send(200, sources.open_read(head("X-Doi"), head("X-Claim")[:1200], self.body()))
        m = re.fullmatch(r"/api/doccheck/(\w+)/free-text", path)
        if m and load_check(m.group(1)) and CHECKS[m.group(1)].get("report"):
            # a cited paper's free copy, found before anyone asks to check a claim: kept beside the library, not in it
            title = core.norm(str(self.json_body().get("title", "")))
            csl = next((r["csl"] for r in CHECKS[m.group(1)]["report"]["refs"]
                        if title and core.norm(r["csl"].get("title", "")) == title), None)
            if not csl or not csl.get("DOI"):
                return self.send(200, {"status": "none"})
            return self.send(200, {"status": sources.word_paper_text("", csl)["status"]})
        m = re.fullmatch(r"/api/doccheck/(\w+)/ai-items", path)
        if m and load_check(m.group(1)) and CHECKS[m.group(1)].get("sources"):  # what Claude reads for each cited sentence
            return self.send(200, {"items": sources.ai_items(CHECKS[m.group(1)]["sources"])})
        m = re.fullmatch(r"/api/doccheck/(\w+)/sources", path)
        if m and load_check(m.group(1)) and CHECKS[m.group(1)].get("report"):  # each cited sentence and its paper's text
            c = CHECKS[m.group(1)]
            b = self.json_body()
            if b.get("add") and c.get("added") is None:  # the document's references go to the library first
                before = len(library.load()["items"])
                library.add_records([r for r in c["report"]["refs"] if r["csl"].get("title")], (b.get("project") or "").strip() or None)
                c["added"] = len(library.load()["items"]) - before
            try:
                c["sources"] = sources.check(c["path"], c["report"]["refs"])
            except ValueError as e:
                return self.send(400, {"error": str(e)})
            return self.send(200, check_public(m.group(1)))
        m = re.fullmatch(r"/api/doccheck/(\w+)/add", path)
        if m and load_check(m.group(1)) and CHECKS[m.group(1)].get("report"):
            c = CHECKS[m.group(1)]
            project = (self.json_body().get("project") or "").strip() or None
            before = len(library.load()["items"])
            library.add_records([r for r in c["report"]["refs"] if r["csl"].get("title")], project)
            c["added"] = len(library.load()["items"]) - before
            return self.send(200, check_public(m.group(1)))
        if path == "/api/update/install":
            try:
                return self.send(200, updater.install(store_package()))
            except ValueError as e:
                return self.send(400, {"error": str(e)})
        if path.startswith("/api/latex") or path.startswith("/api/bibexports/"):
            return self.latex_post(path)
        if path == "/api/quit":
            self.send(200, {"ok": True})
            threading.Thread(target=self.server.shutdown, daemon=True).start()
            return
        self.send(404, {"error": "not found"})


# ---- the .bib link for Overleaf, kept up to date by the desktop app too (the web app does it in web.js) ----
BIBLINK = {"on": None, "checked": 0, "timer": None}


def biblink_info(make=False):
    """The account's .bib link: {on, url, entries, signed_in}; make=True switches it on and sends the .bib at once."""
    a = bridge_client.load_account()
    if not a:
        return {"on": False, "signed_in": False}
    try:
        info = bridge_client.api("GET", "/api/biblink", token=a["token"])
        if not info.get("on") and make:
            bridge_client.api("POST", "/api/biblink", {}, token=a["token"])
            info = biblink_push(force=True) or bridge_client.api("GET", "/api/biblink", token=a["token"])
        BIBLINK.update(on=bool(info.get("on")), checked=time.time())
        return {"on": bool(info.get("on")), "url": info.get("url", ""), "entries": info.get("entries", 0),
                "saved_at": info.get("saved_at", 0), "signed_in": True}
    except bridge_client.BridgeError as e:
        return {"on": False, "signed_in": True, "error": str(e)}


def biblink_push(force=False):
    """Send the whole library's .bib to the account's link (when it's on). Returns the link's info, or None."""
    a = bridge_client.load_account()
    if not a:
        return None
    try:
        if not force and (BIBLINK["on"] is None or time.time() - BIBLINK["checked"] > 600):
            BIBLINK.update(on=bool(bridge_client.api("GET", "/api/biblink", token=a["token"]).get("on")), checked=time.time())
        if not force and not BIBLINK["on"]:
            return None
        return bridge_client.put_text("/api/biblink/bib", latex.bibtex(library.load()["items"]), a["token"])
    except Exception:
        return None


def _biblink_soon(_data=None):
    """After a change to the library: send the .bib a few seconds later (several changes, one upload)."""
    if BIBLINK["timer"]:
        BIBLINK["timer"].cancel()
    BIBLINK["timer"] = threading.Timer(5, biblink_push)
    BIBLINK["timer"].daemon = True
    BIBLINK["timer"].start()


def usage_enabled():
    return load_config().get("usage_stats") != "off" and not os.environ.get("CITRELLO_NO_USAGE")


def count_use(name):
    """One use of a feature, for the anonymous feature counts (usage.py); off with the usage switch."""
    try:
        if not name or not usage_enabled():
            return
        where = os.environ.get("CITRELLO_WHERE", "desktop")
        run = lambda: usage.note(name, bridge_client.BRIDGE, where)  # noqa: E731
        if sys.platform == "emscripten":  # the web app (no threads; the send happens once a day)
            run()
        else:
            threading.Thread(target=run, name="citrello-count", daemon=True).start()
    except Exception:
        pass


def account_status():
    """Sign-in state, the bridge connection, and (when reachable) the account details."""
    st = bridge_client.CONNECTION.status()
    if st["signed_in"]:
        try:
            st["account"] = bridge_client.account_info()
        except bridge_client.BridgeError as e:
            st["account_error"] = str(e)
        st = {**bridge_client.CONNECTION.status(), **{k: v for k, v in st.items() if k in ("account", "account_error")}}
    st["connector_url"] = bridge_client.BRIDGE + "/mcp"
    return st


class Server(ThreadingHTTPServer):
    """On Windows, SO_REUSEADDR lets a second program take a port that is still in use, so a newly started (or
    updated) Citrello would never ask the running one to quit. Claim the port exclusively instead."""
    allow_reuse_address = not sys.platform.startswith("win")

    def server_bind(self):
        if sys.platform.startswith("win") and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def main():
    ap = argparse.ArgumentParser(description="Citrello app")
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()
    library.migrate_legacy_data()
    if getattr(sys, "frozen", False) and sys.platform.startswith("win"):
        updater.cleanup_old()  # files the last update replaced while they were running
    url = f"http://localhost:{PORT}/"
    server = None
    for attempt in range(20):
        try:
            server = Server(("127.0.0.1", PORT), Handler)
            break
        except OSError:
            if attempt == 0:  # an older copy is still running: ask it to quit, then take its place
                with contextlib.suppress(Exception):
                    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
                    opener.open(urllib.request.Request(url + "api/quit", data=b"", method="POST"), timeout=3)
            time.sleep(0.5)
    if server is None:  # port held by something that would not quit
        webbrowser.open(url)
        return
    print(f"Citrello is running at {url}  (close it with the Quit button on the page)")
    if bridge_client.load_account():
        bridge_client.CONNECTION.start()  # link to ChatGPT / Claude on the web
    library.ON_SAVE.append(_biblink_soon)  # the .bib link for Overleaf follows the library
    threading.Thread(target=biblink_push, daemon=True).start()  # and catches up with changes made while closed
    # anonymous daily count (version and system only); off in Settings
    usage.start(bridge_client.BRIDGE, usage_enabled, lambda: bool(bridge_client.load_account()), store_package)
    if not args.no_browser:
        threading.Timer(0.5, webbrowser.open, [url]).start()
    try:
        server.serve_forever()
    finally:
        server.server_close()  # free the port right away for the copy that replaces this one
        for job in JOBS.values():
            shutil.rmtree(job.dir, ignore_errors=True)


if __name__ == "__main__":
    main()
