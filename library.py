"""
Citrello library - your references in one file on your computer, shared by the
Citrello app and the Claude connector.

Stored as JSON (CSL-JSON items, the open format Zotero and Mendeley also use) in
~/Citrello/library.json, or $CITRELLO_HOME/library.json. Put that folder in
OneDrive/Dropbox to have it on several computers.
"""
import contextlib
import json
import os
import re
import sys
import shutil
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone
from html.parser import HTMLParser

import citrello_core as core

HOME = os.environ.get("CITRELLO_HOME") or os.path.join(os.path.expanduser("~"), "Citrello")
# data of an earlier development version, picked up once (see migrate_legacy_data)
OLD_HOME = os.environ.get("CITRELLO_LEGACY_HOME") or os.path.join(os.path.expanduser("~"), "Refcite")


def library_path():
    return os.path.join(HOME, "library.json")


def migrate_legacy_data():
    """Copy the library, settings and Mendeley login of an earlier development version once.
    The old files are left untouched as a backup. Returns what was copied."""
    done = []
    try:
        if not os.path.exists(library_path()) and os.path.exists(os.path.join(OLD_HOME, "library.json")):
            shutil.copytree(OLD_HOME, HOME, dirs_exist_ok=True,
                            ignore=shutil.ignore_patterns(".library.lock", "*.tmp"))
            done.append("library")
        for old, new in ((".refcite_app.json", ".citrello_app.json"), (".refcite_mendeley.json", ".citrello_mendeley.json")):
            o, n = os.path.expanduser("~/" + old), os.path.expanduser("~/" + new)
            if os.path.exists(o) and not os.path.exists(n):
                shutil.copyfile(o, n)
                done.append(new)
    except OSError as e:  # never block start-up over this
        print(f"Could not copy earlier data: {e}")
    return done


# --------------------------------------------------------------------------
# Storage: reload before every read, lock + atomic replace on every write,
# so the app and the Claude connector can use the library at the same time.
# --------------------------------------------------------------------------

@contextlib.contextmanager
def _lock(timeout=10):
    os.makedirs(HOME, exist_ok=True)
    path = os.path.join(HOME, ".library.lock")
    start = time.time()
    while True:
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            break
        except FileExistsError:
            with contextlib.suppress(OSError):  # a crashed process left the lock behind
                if time.time() - os.path.getmtime(path) > 30:
                    os.remove(path)
                    continue
            if time.time() - start > timeout:
                raise RuntimeError("The library is busy; try again in a moment.")
            time.sleep(0.05)
    try:
        yield
    finally:
        os.close(fd)
        with contextlib.suppress(OSError):
            os.remove(path)


def _retry(fn, tries=40):
    """On Windows a file being replaced can't be opened for a moment (and can't be replaced while it's being read):
    wait a little instead of failing."""
    for i in range(tries):
        try:
            return fn()
        except PermissionError:
            if i == tries - 1:
                raise
            time.sleep(0.05)


def _read():
    with open(library_path(), encoding="utf-8") as f:
        return json.load(f)


def load():
    try:
        data = _retry(_read)
    except FileNotFoundError:
        data = {}
    data.setdefault("version", 1)
    data.setdefault("items", [])
    data.setdefault("projects", [])
    for it in data["items"]:  # added before the year was read from the conference's name or the DOI (core.with_year)
        if isinstance(it.get("csl"), dict) and "issued" not in (it.get("hand_fields") or []):
            it["csl"] = core.with_year(it["csl"])
    return data


def _save(data):
    os.makedirs(HOME, exist_ok=True)
    tmp = library_path() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    _retry(lambda: os.replace(tmp, library_path()))
    try:  # keep automatic .bib exports (LaTeX) up to date
        import latex
        latex.run_exports(data)
    except Exception:
        pass
    for fn in list(ON_SAVE):  # e.g. the desktop app's .bib link for Overleaf (app.py)
        try:
            fn(data)
        except Exception:
            pass


ON_SAVE = []  # functions called with the library after each save


@contextlib.contextmanager
def editing():
    """with editing() as data: ...  - changes are saved when the block ends."""
    with _lock():
        data = load()
        yield data
        _empty_old_trash(data)
        _save(data)


# Deleted references wait here for a month, with their text, so a slip (the person's, or an AI's) can be undone.
TRASH_DAYS, TRASH_MAX = 30, 3000


def _text_path(item_id):
    return os.path.join(HOME, "fulltext", re.sub(r"[^\w\-]", "_", str(item_id)) + ".txt")


def _empty_old_trash(data, days=TRASH_DAYS):
    trash = data.get("trash")
    if not trash:
        return
    keep = [t for t in trash if (t.get("at") or 0) > time.time() - days * 86400][-TRASH_MAX:] if days else []
    kept = {id(t) for t in keep}
    here = {it["id"] for it in data["items"]}
    for t in trash:
        if id(t) not in kept and t["item"]["id"] not in here:
            with contextlib.suppress(OSError):
                os.remove(_text_path(t["item"]["id"]))
    data["trash"] = keep


def to_trash(data, items):
    data["trash"] = [t for t in data.get("trash") or [] if t["item"]["id"] not in {it["id"] for it in items}] + \
        [{"at": int(time.time()), "item": it} for it in items]


def restore_deleted(ids):
    """Deleted references back in the library, as they were. Returns how many."""
    ids = set(ids)
    with editing() as data:
        back = [t["item"] for t in data.get("trash") or [] if t["item"]["id"] in ids]
        taken = {it["key"] for it in data["items"]}
        for it in back:
            if it["key"] in taken:  # its key went to another reference meanwhile
                it["key"] = make_key(it["csl"], taken)
            taken.add(it["key"])
            data["items"].append(it)
            for p in it.get("projects") or []:
                if p not in data["projects"]:
                    data["projects"].append(p)
        data["trash"] = [t for t in data.get("trash") or [] if t["item"]["id"] not in ids]
    return len(back)


def empty_trash():
    with editing() as data:
        n = len(data.get("trash") or [])
        _empty_old_trash(data, 0)
    return n


# --------------------------------------------------------------------------
# Keys, duplicates, search
# --------------------------------------------------------------------------

# letters that don't split into a plain letter plus an accent: Ørsted -> Orsted, Weiß -> Weiss, Łukasz -> Lukasz
_LATIN = str.maketrans({"ø": "o", "Ø": "O", "æ": "ae", "Æ": "Ae", "œ": "oe", "Œ": "Oe", "ß": "ss", "ł": "l", "Ł": "L",
                        "đ": "d", "Đ": "D", "ð": "d", "Ð": "D", "þ": "th", "Þ": "Th", "ı": "i", "ħ": "h", "Ħ": "H"})


def _ascii(s):
    return unicodedata.normalize("NFKD", (s or "").translate(_LATIN)).encode("ascii", "ignore").decode()


def make_key(csl, taken):
    """Readable citation key like Topham2017 (Topham2017b if taken)."""
    a = (csl.get("author") or csl.get("editor") or [{}])[0]
    name = a.get("family") or a.get("literal") or ""
    if not name and csl.get("type") == "webpage" and csl.get("container-title"):
        name = re.sub(r"^www\.", "", csl["container-title"]).split(".")[0].split()[0]  # site name: Orsted2025
    name = re.sub(r"[^A-Za-z]", "", _ascii(name.split()[-1] if " " in name and a.get("family") else
                                          (name.split()[0] if name else "")))
    if not name:
        words = [w for w in re.findall(r"[A-Za-z]+", _ascii(csl.get("title") or ""))
                 if w.lower() not in ("the", "a", "an", "on", "of")]
        name = words[0] if words else "Ref"
    base = name[:1].upper() + name[1:] + (core.year_of(csl) or "nd")
    key, n = base, 0
    while key in taken:
        n += 1
        key = base + "abcdefghijklmnopqrstuvwxyz"[(n - 1) % 26] * (1 + (n - 1) // 26)
    return key


def _index(items):
    idx = core.LibraryIndex()
    for it in items:
        idx.add(it["id"], it["csl"].get("title"), it["csl"].get("DOI"), core.year_of(it["csl"]), it["csl"].get("author"))
        for was in it.get("was") or []:  # the title and DOI it had before a fix by hand: a document that still
            idx.add(it["id"], was.get("title"), was.get("DOI"))  # cites the old details gets the fixed reference
    return idx


def find_duplicate(data, csl, index=None):
    """index: a LibraryIndex of data's items, kept up to date by the caller (import_items), so a large import
    doesn't rebuild it for every reference."""
    hit, how = (index or _index(data["items"])).find(csl)
    if hit:
        return next(it for it in data["items"] if it["id"] == hit), how
    return None, None


def get(data, key_or_id):
    k = (key_or_id or "").lstrip("@")
    return next((it for it in data["items"] if it["key"] == k or it["id"] == k), None)


# Papers whose claims are being checked in Word but that the person hasn't added: reviewing somebody's paper mustn't fill
# their library. They are kept beside it (data["checking"], same shape), only so their text isn't fetched twice, and
# nothing lists, exports or searches them. Added to the library later, a paper brings its text along (add_csl).
CHECKING_MAX, CHECKING_DAYS = 100, 30


def get_any(data, key_or_id):
    """In the library, else among the papers only being checked."""
    return get(data, key_or_id) or get({"items": data.get("checking") or []}, key_or_id)


def add_checking(data, csl, key=None, avoid=()):
    csl = core.trim_csl(dict(csl))
    kept = data.setdefault("checking", [])
    limit = time.time() - CHECKING_DAYS * 86400
    old = [it for it in kept if (it.get("at") or 0) < limit]
    old += [it for it in kept if it not in old][:-(CHECKING_MAX - 1)]
    for it in old:
        kept.remove(it)
        with contextlib.suppress(OSError):
            os.remove(os.path.join(HOME, "fulltext", it["id"] + ".txt"))
    taken = {i["key"] for i in data["items"] + kept} | set(avoid)
    if not (key and KEY_OK_RE.match(key) and key not in taken):
        key = make_key(csl, taken)
    it = {"id": str(uuid.uuid4()), "key": key, "csl": csl, "projects": [], "tags": [], "added": _now(), "source": "word",
          "at": int(time.time())}
    kept.append(it)
    return it


def other_paper(a, b):
    """Whether two records under one key are surely different papers (an edited title or a corrected DOI alone isn't one)."""
    da, db = core.norm_doi(a.get("DOI") or ""), core.norm_doi(b.get("DOI") or "")
    return bool(da and db and da != db and core.norm(a.get("title") or "") != core.norm(b.get("title") or ""))


_WHERE = ("container-title-short", "volume", "issue", "publisher", "publisher-place", "ISSN", "ISBN")


def fill_gaps(csl, other, hand=()):
    """`csl` (the library's record of a paper) with what only `other` (a document's) has: a library's copy can lack the
    volume, pages or DOI the document's list shows. Nothing that is there changes. A preprint and its article, or a
    record in another journal, are left apart; `hand`: fields the person edited, so an empty one was emptied on purpose."""
    out = dict(csl)
    if not isinstance(other, dict):
        return out
    other = core.trim_csl(dict(other))  # another program's words for it: numbers, lists...
    has = lambda k: bool(str(out.get(k) or "").strip())  # noqa: E731
    take = lambda k: out.__setitem__(k, other[k]) if other.get(k) and not out.get(k) and k not in hand else None  # noqa: E731
    da, db = core.norm_doi(out.get("DOI") or ""), core.norm_doi(other.get("DOI") or "")
    if da and db and da != db or other_paper(out, other):
        return out
    ya, yb = core.year_of(out), core.year_of(other)
    if str(ya).isdigit() and str(yb).isdigit() and abs(int(ya) - int(yb)) > 1:
        return out
    ja, jb = out.get("container-title") or "", other.get("container-title") or ""
    if ja and jb and not core.same_journal(ja, jb):
        return out
    take("author") if not out.get("editor") else None
    take("issued")
    if not ja and jb and "container-title" not in hand:
        out["container-title"] = jb
        if out.get("type") in (None, "", "article", "document") and other.get("type") and "type" not in hand:
            out["type"] = other["type"]
    if out.get("container-title") or not jb:
        for k in _WHERE:
            take(k)
        if not has("page") and not has("number"):  # an article's number is kept in either
            take("page")
            take("number")
    take("DOI")
    if not out.get("DOI") and not has("URL"):
        take("URL")
        take("accessed")
    return out


def _same_record(a, b):
    if a.get("DOI") and b.get("DOI"):
        return core.norm_doi(a["DOI"]) == core.norm_doi(b["DOI"])
    if not core.norm(a.get("title", "")):
        return False
    idx = core.LibraryIndex()  # the same rules as for duplicates: authors and year must fit too
    idx.add("a", a.get("title"), a.get("DOI"), core.year_of(a), a.get("author"))
    return idx.find(b)[1] == "same title"


def short_ref(it):
    c = it["csl"]
    names = [a.get("family") or a.get("literal", "") for a in c.get("author", [])]
    au = (names[0] + (" et al." if len(names) > 2 else f" & {names[1]}" if len(names) == 2 else "")) if names else ""
    return f"{au} ({core.year_of(c) or 'n.d.'}) {c.get('title', '')}".strip()


def search(data, query="", project=None, limit=None):
    words = core.norm(query).split()
    out = []
    for it in data["items"]:
        if project and project not in it.get("projects", []):
            continue
        c = it["csl"]
        hay = core.norm(" ".join([it["key"], c.get("title", ""), c.get("container-title", ""),
                                     core.year_of(c), c.get("DOI", ""), " ".join(it.get("tags", [])),
                                     " ".join(a.get("family") or a.get("literal", "") for a in c.get("author", []))]))
        if all(w in hay for w in words):
            out.append(it)
    out.sort(key=lambda it: it.get("added", ""), reverse=True)
    return out[:limit] if limit else out


# --------------------------------------------------------------------------
# Adding references
# --------------------------------------------------------------------------

def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


KEY_OK_RE = re.compile(r"^[A-Za-z0-9_][\w:.+\-/]{0,79}$")


def _same_but_accents(old, new):
    """`new` is `old` with its accents: "Muller" or 'M"uller' (what .bib imports once made of it) and "Müller"."""
    if not old or not new or type(old) is not type(new):
        return False
    if isinstance(old, list):
        if len(old) != len(new):
            return False
        f = lambda people: "|".join(" ".join(str(p.get(k) or "") for k in ("given", "family", "literal")) for p in people)  # noqa: E731
        old, new = f(old), f(new)
    marks = lambda t: sum(ord(ch) > 127 and ch.isalpha() for ch in t)  # noqa: E731

    def bare(t):
        t = re.sub(r"\\[uvHckdbr](?=[^\W\d_])|\\(?=[ij])", "", unicodedata.normalize("NFKD", t))
        return re.sub(r"[^a-z0-9|]", "", "".join(ch for ch in t if not unicodedata.combining(ch)).translate(_LATIN).lower())
    return marks(new) > marks(old) and bare(old) == bare(new)


def add_csl(data, csl, project=None, source="manual", raw=None, extra=None, key=None, index=None):
    """Add one CSL item (or return the existing copy). Returns (item, created, how_matched).
    `key`: the key to use if it is free (e.g. the BibTeX key from an imported .bib)."""
    csl = core.trim_csl(dict(csl)) if csl else {}
    if not csl.get("title"):
        raise ValueError("A reference needs at least a title.")
    existing, how = find_duplicate(data, csl, index)
    if existing:
        if project and project not in existing.setdefault("projects", []):
            existing["projects"].append(project)
        if project and project not in data["projects"]:  # so the project shows in the sidebar too
            data["projects"].append(project)
        for k, v in (extra or {}).items():  # e.g. remember the Mendeley/Zotero id
            existing.setdefault(k, v)
        ec = existing["csl"]  # the journal's short name (Opt. Express), for styles that print it, when it was missing
        if (csl.get("container-title-short") and not ec.get("container-title-short")
                and core.norm(csl.get("container-title")) == core.norm(ec.get("container-title"))
                and "container-title-short" not in (existing.get("hand_fields") or [])):
            ec["container-title-short"] = csl["container-title-short"]
        if core.year_of(csl) and not core.year_of(ec) and "issued" not in (existing.get("hand_fields") or []):
            ec["issued"] = csl["issued"]  # the library's copy had no year
        if csl.get("author") and not ec.get("author") and not ec.get("editor") and "author" not in (existing.get("hand_fields") or []):
            ec["author"] = csl["author"]  # ...or nobody's name
        for k in ("author", "editor", "title", "container-title"):  # ...or had lost its accents (an older .bib import)
            if k not in (existing.get("hand_fields") or []) and _same_but_accents(ec.get(k), csl.get(k)):
                ec[k] = csl[k]
        return existing, False, how
    taken = {i["key"] for i in data["items"]}
    if not (key and KEY_OK_RE.match(key) and key not in taken):
        key = make_key(csl, taken)
    it = {"id": str(uuid.uuid4()), "key": key,
          "csl": csl, "projects": [project] if project else [], "tags": [], "added": _now(),
          "source": source}
    if raw:
        it["raw"] = raw
    it.update(extra or {})
    was = next((c for c in data.get("checking") or [] if _same_record(c["csl"], csl)), None)
    if was:  # its text was read for a claim check already: it comes along
        data["checking"].remove(was)
        if was.get("fulltext") and not it.get("fulltext"):
            it.update(id=was["id"], fulltext=was["fulltext"])
    data["items"].append(it)
    if index is not None:
        index.add(it["id"], csl.get("title"), csl.get("DOI"), core.year_of(csl), csl.get("author"))
    if project and project not in data["projects"]:
        data["projects"].append(project)
    return it, True, None


# --------------------------------------------------------------------------
# Links: find the paper behind a URL
# --------------------------------------------------------------------------

BROWSER_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
              "Chrome/124.0 Safari/537.36 Citrello/2.0")
URL_ONLY_RE = re.compile(r"^\s*<?(https?://\S+?)>?\s*$", re.I)


def doi_from_url(url):
    """DOI hidden in a publisher link, or None. Nature and arXiv IDs are turned into their DOIs."""
    u = urllib.parse.unquote(url)
    path = re.split(r"[?#]", u)[0]
    m = core.DOI_RE.search(path)
    if m:
        d = re.sub(r"/(full|abstract|abs|pdf|epdf|html|fulltext|references|figures)$", "", m.group(1), flags=re.I)
        return core.clean_doi(re.sub(r"\.pdf$", "", d, flags=re.I))
    m = re.search(r"nature\.com/articles/([a-z0-9][a-z0-9.\-]+?)(?:\.pdf)?/?$", path, re.I)
    if m:
        return "10.1038/" + m.group(1).lower()
    m = re.search(r"arxiv\.org/(?:abs|pdf)/(\d{4}\.\d{4,5}|[a-z\-]+(?:\.[A-Z]{2})?/\d{7})(?:v\d+)?(?:\.pdf)?", path, re.I)
    if m:
        return "10.48550/arxiv." + m.group(1).lower()
    return None


def _doi_from_pii(url, email):
    """ScienceDirect links carry Elsevier's PII; Crossref knows the matching DOI."""
    m = re.search(r"/pii/(S?[0-9X()\-]{15,22})", url, re.I)
    if not m:
        return None
    pii = re.sub(r"[()\-]", "", m.group(1)).upper()
    headers = {"User-Agent": core.USER_AGENT.format(email=email or core.CONTACT)}
    res, _ = core.http_json(core.CROSSREF + "/works?" + urllib.parse.urlencode(
        {"filter": f"alternative-id:{pii}", "rows": 1}), headers)
    items = res.get("message", {}).get("items", [])
    return items[0]["DOI"] if items else None


class _Meta(HTMLParser):
    """Collects <meta> tags (citation_*, dc.*, og:*, prism.*) and the <title>."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.meta, self.title, self._in_title = {}, "", False

    def handle_starttag(self, tag, attrs):
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag == "meta":
            name = (a.get("name") or a.get("property") or "").lower()
            if name and a.get("content"):
                self.meta.setdefault(name, []).append(a["content"].strip())
        elif tag == "title":
            self._in_title = True

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._in_title:
            self.title += data


def _fetch_page(url):
    req = urllib.request.Request(url, headers={"User-Agent": BROWSER_UA, "Accept": "text/html,*/*;q=0.8",
                                               "Accept-Language": "en"})
    with core.open_public(req, 20) as r:
        raw = r.read(3_000_000)
        charset = r.headers.get_content_charset() or "utf-8"
        final = r.geturl()
    p = _Meta()
    p.feed(raw.decode(charset, errors="replace"))
    return p.meta, re.sub(r"\s+", " ", p.title).strip(), final


def _first(meta, *names):
    for n in names:
        if meta.get(n):
            return meta[n][0]
    return ""


def _csl_from_meta(meta, title, url):
    """Scholarly page without a usable DOI, or an ordinary web page -> CSL."""
    scholarly = bool(_first(meta, "citation_title", "dc.title", "prism.publicationname", "citation_journal_title"))
    c = {"title": _first(meta, "citation_title", "dc.title", "og:title", "twitter:title") or title, "URL": url}
    authors = meta.get("citation_author") or meta.get("dc.creator") or meta.get("author") or []
    c["author"] = [p for p in (core.parse_name(a) if "," not in a else
                               {"family": a.split(",")[0].strip(), "given": a.split(",", 1)[1].strip()} for a in authors) if p]
    date = _first(meta, "citation_publication_date", "citation_date", "citation_online_date", "dc.date",
                  "article:published_time", "prism.publicationdate", "date")
    y = re.search(r"(1[6-9]|20)\d{2}", date)
    if y:
        c["issued"] = {"date-parts": [[int(y.group(0))]]}
    if scholarly:
        c["type"] = "paper-conference" if _first(meta, "citation_conference_title") else "article-journal"
        c["container-title"] = _first(meta, "citation_journal_title", "citation_conference_title", "prism.publicationname")
        for k, n in (("volume", "citation_volume"), ("issue", "citation_issue"), ("publisher", "citation_publisher")):
            if _first(meta, n):
                c[k] = _first(meta, n)
        fp, lp = _first(meta, "citation_firstpage"), _first(meta, "citation_lastpage")
        if fp:
            c["page"] = fp + (f"-{lp}" if lp and lp != fp else "")
    else:
        c["type"] = "webpage"
        c["container-title"] = _first(meta, "og:site_name", "application-name") or urllib.parse.urlparse(url).netloc
    c["title"] = re.sub(r"\s+[|\-–]\s+" + re.escape(c.get("container-title") or "~~") + r"\s*$", "", c["title"] or "")
    return {k: v for k, v in c.items() if v}, scholarly


def resolve_url(url, email=None):
    """A link -> ("doi", doi) or ("csl", csl, scholarly). Raises ValueError when nothing usable is found."""
    doi = doi_from_url(url)
    if doi:
        return ("doi", doi)
    try:
        doi = _doi_from_pii(url, email)
    except Exception:
        doi = None
    if doi:
        return ("doi", doi)
    try:
        meta, title, final = _fetch_page(url)
    except urllib.error.HTTPError as e:
        raise ValueError(f"The website refused to show the page to Citrello (HTTP {e.code}). "
                         "Paste the paper's DOI or its title instead.")
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        raise ValueError(f"Could not open the link ({e}). Check the internet connection, or paste the DOI or title.")
    doi = doi_from_url(final) or core.clean_doi(_first(meta, "citation_doi", "dc.identifier", "dc.identifier.doi",
                                                          "prism.doi", "bepress_citation_doi", "doi"))
    if doi and re.match(r"^10\.\d{4,9}/\S+$", doi):
        return ("doi", doi)
    csl, scholarly = _csl_from_meta(meta, title, final)
    if not csl.get("title"):
        raise ValueError("No paper details were found on that page. Paste the DOI or the title instead.")
    return ("csl", csl, scholarly)


def _rec_from_page_csl(csl, scholarly, raw, email):
    if scholarly:  # a paper without a DOI on its page: let Crossref confirm it by title
        rec = core.resolve_reference(1, f"{csl.get('title', '')}. {csl.get('container-title', '')}", False, email)
        if rec["source"] != "parsed":
            core.assess_references([rec])
            return rec
    rec = {"number": 1, "raw": raw, "source": "web", "csl": csl, "typed": {}, "meta": {}}
    core.assess_references([rec])
    return rec


def resolve(text, offline=False, email=None):
    """A DOI, a link (doi.org or a publisher's page), or a typed reference -> resolved record with checks."""
    text = text.strip()
    m = URL_ONLY_RE.match(text)
    if m and not re.search(r"(dx\.)?doi\.org/", text, re.I) and not offline:
        found = resolve_url(m.group(1), email)
        if found[0] == "doi":
            text = "doi:" + found[1]
        else:
            return _rec_from_page_csl(found[1], found[2], text, email)
    m = core.DOI_RE.search(text)
    if m and len(text) < len(m.group(0)) + 25:  # just a DOI (or doi.org link)
        text = "doi:" + m.group(1).rstrip(".,;)")
    rec = core.resolve_reference(1, text, offline, email)
    core.assess_references([rec])
    return rec


def resolve_clip(url, title="", meta=None, selection="", email=None):
    """What the browser button sends (the page's address, title, citation <meta> tags and any selected text)
    -> resolved record. The page was read in the user's own browser, so sites that block robots still work."""
    meta = {k.lower(): (v if isinstance(v, list) else [v]) for k, v in (meta or {}).items()}
    sel = re.sub(r"\s+", " ", selection or "").strip()
    if len(sel) >= 15:  # the user selected a reference (or just its title) on the page: that is what they want
        rec = resolve(sel, email=email)
        if rec["source"] == "parsed" and not (rec["csl"].get("author") and core.year_of(rec["csl"])):
            raise ValueError(f"Could not find the selected text online: “{sel[:120]}”. Select the whole reference "
                             "(authors, year and title), or clear the selection to add this page's paper.")
        return rec
    doi = core.clean_doi(_first(meta, "citation_doi", "dc.identifier.doi", "prism.doi", "bepress_citation_doi"))
    if not re.match(r"^10\.\d{4,9}/\S+$", doi or ""):
        ident = core.DOI_RE.search(" ".join(meta.get("dc.identifier", [])))
        doi = core.clean_doi(ident.group(1)) if ident else None
    doi = doi or doi_from_url(url)
    if not doi:
        try:
            doi = _doi_from_pii(url, email)
        except Exception:
            doi = None
    if doi:
        rec = resolve("doi:" + doi, email=email)
        if not rec["csl"].get("title"):  # Crossref didn't answer: the page itself says what the paper is
            csl, scholarly = _csl_from_meta(meta, title, url)
            if scholarly and csl.get("title"):
                rec["csl"] = {**csl, **{k: v for k, v in rec["csl"].items() if v}, "DOI": doi}
                core.assess_references([rec])
        return rec
    csl, scholarly = _csl_from_meta(meta, title, url)
    if not csl.get("title"):
        raise ValueError("No paper details were found on this page. Select the reference text and click the button again.")
    return _rec_from_page_csl(csl, scholarly, url, email)


def add_reference(text, project=None, offline=False, email=None):
    """Resolve and add. Returns (item, created, how_matched)."""
    rec = resolve(text, offline, email)
    if not rec["csl"].get("title"):
        raise ValueError("Could not find this reference online (no internet, or the DOI is not registered with "
                         "Crossref). Add it with the full reference text instead.")
    with editing() as data:
        it, created, how = add_csl(data, rec["csl"], project, rec["source"], raw=text,
                                   extra={"checks": rec["checks"], "reliability": rec["reliability"]})
        return it, created, how


def add_records(records, project=None):
    """Bulk add resolved records (from a converted document). Returns {number: item}."""
    out = {}
    with editing() as data:
        for r in records:
            it, _, _ = add_csl(data, r["csl"], project, r.get("source", "document"), raw=r.get("raw"),
                               extra={k: r[k] for k in ("checks", "reliability", "mendeley_id") if r.get(k)})
            out[r["number"]] = it
    return out


# --------------------------------------------------------------------------
# Import: RIS, BibTeX, CSL-JSON (Zotero and Mendeley export all three)
# --------------------------------------------------------------------------

RIS_TO_CSL = {"JOUR": "article-journal", "JFULL": "article-journal", "MGZN": "article-magazine",
              "NEWS": "article-newspaper", "BOOK": "book", "EBOOK": "book", "EDBOOK": "book",
              "CHAP": "chapter", "ECHAP": "chapter", "CONF": "paper-conference", "CPAPER": "paper-conference",
              "THES": "thesis", "RPRT": "report", "ELEC": "webpage", "WEB": "webpage", "DATA": "dataset",
              "PAT": "patent", "STAT": "legislation", "BILL": "bill", "GEN": "article"}


def _person(name):
    name = name.strip().strip(",")
    if not name:
        return None
    if "," in name:
        fam, giv = name.split(",", 1)
        return {"family": fam.strip(), "given": giv.strip()}
    p = core.parse_name(name)
    return p if p and p.get("family") else {"literal": name}


def parse_ris(text):
    items, cur = [], None
    for line in text.splitlines():
        m = re.match(r"^([A-Z][A-Z0-9])  -\s?(.*)$", line.strip("\ufeff"))
        if not m:
            continue
        tag, val = m.group(1), m.group(2).strip()
        if tag == "TY":
            cur = {"type": RIS_TO_CSL.get(val, "article"), "author": [], "editor": []}
            continue
        if cur is None:
            continue
        if tag == "ER":
            items.append(cur)
            cur = None
        elif tag in ("AU", "A1") and _person(val):
            cur["author"].append(_person(val))
        elif tag in ("ED", "A2", "A3") and _person(val):
            cur["editor"].append(_person(val))
        elif tag in ("TI", "T1", "CT") and not cur.get("title"):
            cur["title"] = val
        elif tag in ("T2", "JO", "JF", "BT") and not cur.get("container-title"):
            cur["container-title"] = val
        elif tag == "JA" and not cur.get("container-title"):
            cur["container-title"] = val
        elif tag in ("PY", "Y1", "DA") and "issued" not in cur:
            y = re.search(r"\d{4}", val)
            if y:
                cur["issued"] = {"date-parts": [[int(y.group(0))]]}
        elif tag == "VL":
            cur["volume"] = val
        elif tag in ("IS", "CP"):
            cur["issue"] = val
        elif tag == "SP":
            cur["page"] = val
        elif tag == "EP" and cur.get("page"):
            cur["page"] += "-" + val
        elif tag in ("DO",):
            cur["DOI"] = core.norm_doi(val)
        elif tag in ("UR", "L2") and not cur.get("URL"):
            cur["URL"] = val
        elif tag == "PB":
            cur["publisher"] = val
        elif tag == "CY":
            cur["publisher-place"] = val
        elif tag == "SN":
            cur["ISBN" if re.sub(r"[^0-9Xx]", "", val).__len__() in (10, 13) else "ISSN"] = val
        elif tag == "ET":
            cur["edition"] = val
        elif tag == "AB":
            cur["abstract"] = val
        elif tag == "N1" and not cur.get("DOI"):
            d = core.DOI_RE.search(val)
            if d:
                cur["DOI"] = core.norm_doi(d.group(1))
    return [{k: v for k, v in c.items() if v} for c in items]


BIB_TO_CSL = {"article": "article-journal", "book": "book", "inbook": "chapter", "incollection": "chapter",
              "inproceedings": "paper-conference", "conference": "paper-conference", "phdthesis": "thesis",
              "mastersthesis": "thesis", "techreport": "report", "online": "webpage", "misc": "article",
              "unpublished": "manuscript", "proceedings": "book", "manual": "book", "dataset": "dataset"}
# LaTeX accents (\"{u}, {\"u}, \"u, {\v s}, \'{\i}...) as the marks Unicode puts after a letter
_ACCENTS = {'"': "\u0308", "'": "\u0301", "`": "\u0300", "^": "\u0302", "~": "\u0303", "=": "\u0304", ".": "\u0307",
            "u": "\u0306", "v": "\u030c", "H": "\u030b", "c": "\u0327", "k": "\u0328", "d": "\u0323", "b": "\u0331", "r": "\u030a"}
_COMMANDS = {"ss": "ß", "o": "ø", "O": "Ø", "l": "ł", "L": "Ł", "aa": "å", "AA": "Å", "ae": "æ", "AE": "Æ", "oe": "œ", "OE": "Œ",
             "i": "ı", "j": "ȷ", "dh": "ð", "DH": "Ð", "dj": "đ", "DJ": "Đ", "th": "þ", "TH": "Þ", "ng": "ŋ", "NG": "Ŋ",
             "textendash": "–", "textemdash": "—", "textquoteright": "’", "textquoteleft": "‘", "textquotedblleft": "“",
             "textquotedblright": "”", "textquotesingle": "'", "textdegree": "°", "textregistered": "®", "texttrademark": "™",
             "ldots": "…", "dots": "…", "textunderscore": "_", "textasciitilde": "\0t", "slash": "/"}
_ACCENT_RE = re.compile(r"""\\(?:([\"'`^~=.])\s*(?:\{\s*(\\[ij]|[^\W\d_])\s*\}|(\\[ij])(?![A-Za-z])\s*|([^\W\d_]))
                            |([uvHckdbr])(?:\s*\{\s*(\\[ij]|[^\W\d_])\s*\}|\s*(\\[ij])(?![A-Za-z])\s*|\s+([^\W\d_])))""", re.X)
_COMMAND_RE = re.compile(r"\\(" + "|".join(sorted(_COMMANDS, key=len, reverse=True)) + r")(?![A-Za-z])(?:\{\}|\s*)")
_ESCAPED = {"{": "\0o", "}": "\0c"}


def _accent(m):
    mark, letter = m.group(1) or m.group(5), next(g for g in m.group(2, 3, 4, 6, 7, 8) if g)
    return unicodedata.normalize("NFC", letter.lstrip("\\") + _ACCENTS[mark])


def _delatex(s):
    """The text a BibTeX field prints: accents and special letters as real letters, no braces or formatting."""
    parts = re.split(r"((?<!\\)\$[^$]*\$)", s)
    for i in range(0, len(parts), 2):  # not inside $formulas$
        t = parts[i]
        while True:  # twice for a letter with two accents: \'{\^e}
            new = _ACCENT_RE.sub(_accent, t)
            if new == t:
                break
            t = new
        t = re.sub(r"\\~\{\s*\}", "\0t", t)
        t = _COMMAND_RE.sub(lambda m: _COMMANDS[m.group(1)], t)
        t = re.sub(r"\\text(super|sub)script\s*\{([^{}]*)\}", lambda m: "<{0}>{1}</{0}>".format(m.group(1)[:3], m.group(2)), t)
        t = re.sub(r"\\(?:emph|text(?:it|bf|sc|rm|tt|sf|up|sl|normal)|[mh]box|url)\s*(?=\{)", "", t)
        t = re.sub(r"\\(?:em|it|bf|sc|rm|tt|sf|sl)(?![A-Za-z])\s*", "", t)
        t = re.sub(r"\\([&%$#_{}])", lambda m: _ESCAPED.get(m.group(1), m.group(1)), t)
        t = re.sub(r"\\[-/]", "", t)
        t = re.sub(r"\\[ ,;:\\]", " ", t)
        parts[i] = re.sub(r"\{\\([A-Za-z]+)\s*\}", r"\1", t)
    s = "".join(parts).replace("---", "—").replace("--", "–").replace("~", " ").replace("{", "").replace("}", "")
    return re.sub(r"\s+", " ", s.replace("\0t", "~").replace("\0o", "{").replace("\0c", "}")).strip()


def _address(s):
    """A link or DOI from a BibTeX field: only LaTeX's escapes go ("--" and "~" belong to the address)."""
    s = re.sub(r"^\s*\\url\s*(?=\{)", "", s)
    s = re.sub(r"\{?\\textasciitilde(?:\{\})?\s*\}?|\\~\{\s*\}|\$\\sim\$", "~", s)
    s = re.sub(r"\{?\\textunderscore(?:\{\})?\s*\}?", "_", s)
    return re.sub(r"\s+", " ", re.sub(r"\\([&%$#_~])", r"\1", s).replace("{", "").replace("}", "")).strip()


def parse_bibtex(text):
    items, i = [], 0
    for m in re.finditer(r"@(\w+)\s*\{\s*([^,\s]*)\s*,", text):
        etype = m.group(1).lower()
        if etype in ("comment", "string", "preamble"):
            continue
        pos, depth, fields, start = m.end(), 1, {}, m.end()
        while pos < len(text) and depth:  # find the closing brace of the entry
            depth += {"{": 1, "}": -1}.get(text[pos], 0)
            pos += 1
        body = text[start:pos - 1]
        for fm in re.finditer(r"(\w[\w\-]*)\s*=\s*", body):
            j, val = fm.end(), ""
            if j < len(body) and body[j] == "{":
                d, k = 1, j + 1
                while k < len(body) and d:
                    d += {"{": 1, "}": -1}.get(body[k], 0)
                    k += 1
                val = body[j + 1:k - 1]
            elif j < len(body) and body[j] == '"':
                d, k = 0, j + 1
                while k < len(body) and (d or body[k] != '"' or body[k - 1] == "\\"):  # {\"u} doesn't end it
                    d = max(0, d + {"{": 1, "}": -1}.get(body[k], 0))
                    k += 1
                val = body[j + 1:k]
            else:
                val = re.match(r"[^,\n]*", body[j:]).group(0)
            field = fm.group(1).lower()
            fields.setdefault(field, (_address if field in ("url", "doi") else _delatex)(val))
        c = {"type": BIB_TO_CSL.get(etype, "article"), "title": fields.get("title"),
             "container-title": fields.get("journal") or fields.get("journaltitle") or fields.get("booktitle"),
             "volume": fields.get("volume"), "issue": fields.get("number") or fields.get("issue"),
             "page": (fields.get("pages") or "").replace("–", "-"), "DOI": core.norm_doi(fields.get("doi")),
             "URL": fields.get("url"), "publisher": fields.get("publisher") or fields.get("institution")
             or fields.get("school"), "ISBN": fields.get("isbn"), "ISSN": fields.get("issn"),
             "abstract": fields.get("abstract")}
        for role in ("author", "editor"):
            if fields.get(role):
                c[role] = [p for p in (_person(n) for n in re.split(r"\s+and\s+", fields[role])) if p]
        y = re.search(r"\d{4}", fields.get("year") or fields.get("date") or "")
        if y:
            c["issued"] = {"date-parts": [[int(y.group(0))]]}
        c = {k: v for k, v in c.items() if v}
        c["_key"], c["_raw"] = m.group(2), text[m.start():pos]  # for LaTeX checks; dropped on import
        items.append(c)
        i += 1
    return items


ENDNOTE_TYPES = {"journal article": "article-journal", "book": "book", "book section": "chapter",
                 "edited book": "book", "conference proceedings": "paper-conference", "conference paper": "paper-conference",
                 "thesis": "thesis", "report": "report", "government document": "report", "web page": "webpage",
                 "electronic article": "article-journal", "magazine article": "article-magazine",
                 "newspaper article": "article-newspaper", "patent": "patent", "dataset": "dataset"}


def parse_endnote_xml(text):
    """EndNote's own export (File → Export → XML): <xml><records><record>… -> CSL items."""
    import xml.etree.ElementTree as ET
    try:
        root = core.parse_xml(text.lstrip("\ufeff \n\r\t"))
    except ET.ParseError as e:
        raise ValueError(f"This EndNote XML file couldn't be read ({e}).")

    def txt(rec, path):
        el = rec.find(path)
        return re.sub(r"\s+", " ", "".join(el.itertext())).strip() if el is not None else ""

    def names(rec, path):
        out = []
        for el in rec.findall(path):
            n = re.sub(r"\s+", " ", "".join(el.itertext())).strip().rstrip(",")
            if not n:
                continue
            fam, _, given = n.partition(",")
            out.append({"family": fam.strip(), "given": given.strip()} if given.strip() else {"literal": fam.strip()})
        return out

    items = []
    for rec in root.iter("record"):
        rt = rec.find("ref-type")
        kind = ENDNOTE_TYPES.get(((rt.get("name") if rt is not None else "") or "").strip().lower(), "article")
        c = {"type": kind, "title": txt(rec, "titles/title"),
             "container-title": txt(rec, "titles/secondary-title") or txt(rec, "periodical/full-title"),
             "volume": txt(rec, "volume"), "issue": txt(rec, "number"), "page": txt(rec, "pages"),
             "publisher": txt(rec, "publisher"), "publisher-place": txt(rec, "pub-location"),
             "ISBN": txt(rec, "isbn") if kind in ("book", "chapter") else "",
             "ISSN": txt(rec, "isbn") if kind not in ("book", "chapter") else "",
             "URL": txt(rec, "urls/related-urls/url"), "abstract": txt(rec, "abstract")}
        doi = core.clean_doi(txt(rec, "electronic-resource-num"))
        if doi and doi.startswith("10."):
            c["DOI"] = doi
        authors, editors = names(rec, "contributors/authors/author"), names(rec, "contributors/secondary-authors/author")
        if authors:
            c["author"] = authors
        if editors:
            c["editor"] = editors
        year = re.search(r"\d{4}", txt(rec, "dates/year"))
        if year:
            c["issued"] = {"date-parts": [[int(year.group())]]}
        c = {k: v for k, v in c.items() if v}
        if c.get("title"):
            items.append(c)
    return items


def parse_any(text, filename=""):
    name = filename.lower()
    t = text.lstrip("\ufeff \n\r\t")
    if name.endswith(".xml") or (t.startswith("<") and "<record" in t[:5000]):
        return parse_endnote_xml(text)
    if name.endswith(".json") or t.startswith("[") or t.startswith("{"):
        data = json.loads(t)
        if isinstance(data, dict):
            data = data.get("items", [data])
        return [it.get("csl", it) for it in data]  # also accepts a Citrello library file
    if name.endswith(".bib") or t.startswith("@") or re.search(r"^\s*@\w+\s*\{", t, re.M):
        return parse_bibtex(text)
    if re.search(r"^TY  -", t, re.M):
        return parse_ris(text)
    raise ValueError("Unrecognised file. Use RIS (.ris), BibTeX (.bib), CSL-JSON (.json) or EndNote XML (.xml).")


def import_items(cslist, project=None, source="import", extra_key=None, keymap=None):
    """Add many CSL items, skipping duplicates. Returns (added, skipped).
    BibTeX keys are kept when free; `keymap` (a dict) collects {bib key: library key} where they differ."""
    added = skipped = 0
    with editing() as data:
        index = _index(data["items"])  # built once, updated as items are added
        for c in cslist:
            extra = {}
            if extra_key and c.get("_id"):
                extra[extra_key] = c["_id"]
            want = c.get("_key")
            more = [p for p in (c.get("_projects") or []) if p]  # e.g. the item's Zotero collections
            c = {k: v for k, v in c.items() if not k.startswith("_")}
            rec = {"number": 0, "raw": "", "source": source, "csl": c, "typed": {}}
            try:
                core.assess_references([rec])  # offline checks: DOI, date, author, web page, preprint
                extra.update(checks=rec["checks"], reliability=rec["reliability"])
            except Exception:
                extra.update(checks=[], reliability="check")
            try:
                it, created, _ = add_csl(data, c, project, source, extra=extra, key=want, index=index)
            except Exception as e:  # one odd reference (no title, unusual data) never stops a whole import
                if not isinstance(e, ValueError):
                    print(f"Skipped a reference that couldn't be read: {e!r}", file=sys.stderr)
                skipped += 1
                continue
            if keymap is not None and want and it["key"] != want:
                keymap[want] = it["key"]
            for p in more:
                if p not in it.setdefault("projects", []):
                    it["projects"].append(p)
                if p not in data["projects"]:
                    data["projects"].append(p)
            added += created
            skipped += not created
    return added, skipped


# --------------------------------------------------------------------------
# Accounts: Mendeley (via citrello's connector) and Zotero (web API key)
# --------------------------------------------------------------------------

def mendeley_to_csl(d):
    types = {v: k for k, v in core.MENDELEY_TYPES.items()}
    c = {"type": types.get(d.get("type"), "article"), "title": d.get("title"),
         "container-title": d.get("source"), "volume": d.get("volume"), "issue": d.get("issue"),
         "page": d.get("pages"), "publisher": d.get("publisher"), "publisher-place": d.get("city"),
         "DOI": (d.get("identifiers") or {}).get("doi"), "ISBN": (d.get("identifiers") or {}).get("isbn"),
         "ISSN": (d.get("identifiers") or {}).get("issn"), "URL": (d.get("websites") or [None])[0],
         "_id": d.get("id")}
    for role, key in (("author", "authors"), ("editor", "editors")):
        if d.get(key):
            c[role] = [{"family": p.get("last_name", ""), "given": p.get("first_name", "")} for p in d[key]]
    if d.get("year"):
        c["issued"] = {"date-parts": [[int(d["year"])]]}
    return {k: v for k, v in c.items() if v}


def import_from_mendeley(project=None):
    items, url = [], "/documents?limit=500&view=bib"
    while url:
        docs, headers = core.mendeley_call(url, media=core.DOC_MEDIA)
        items += [mendeley_to_csl(d) for d in docs]
        nxt = re.search(r'<([^>]+)>;\s*rel="next"', headers.get("Link", "") or "")
        url = nxt.group(1) if nxt else None
    return import_items(items, project, "mendeley", extra_key="mendeley_id")


def export_to_mendeley(items):
    """Add library items missing from the Mendeley account. Returns (added, already_there)."""
    import contextlib as _c
    import io
    with _c.redirect_stdout(io.StringIO()):
        idx = core.library_index()
    added = present = 0
    with editing() as data:
        for it in data["items"]:
            if it["id"] not in {i["id"] for i in items}:
                continue
            hit, _ = idx.find(it["csl"])
            if hit:
                it["mendeley_id"] = hit
                present += 1
                continue
            doc, _ = core.mendeley_call("/documents", "POST", core.csl_to_mendeley(it["csl"]),
                                           core.DOC_MEDIA)
            it["mendeley_id"] = doc["id"]
            idx.add(doc["id"], it["csl"].get("title"), it["csl"].get("DOI"), core.year_of(it["csl"]), it["csl"].get("author"))
            added += 1
    return added, present


ZOTERO_API = os.environ.get("CITRELLO_ZOTERO_API", "https://api.zotero.org")


def _zotero_get(url, api_key, tries=6):
    """One page from Zotero's web API, waiting when Zotero asks to slow down (429/503, Backoff, Retry-After)."""
    wait = 2
    for attempt in range(tries):
        try:
            res, headers = core.http_json(url, {"Zotero-API-Key": api_key, "Zotero-API-Version": "3"}, timeout=60)
            backoff = headers.get("Backoff")
            if backoff and backoff.isdigit():
                time.sleep(min(int(backoff), 30))
            return res, headers
        except urllib.error.HTTPError as e:
            if e.code in (403, 401):
                raise ValueError("Zotero refused the API key. Create a key at zotero.org/settings/keys with "
                                 "\u201cAllow library access\u201d ticked, then paste it in Settings \u2192 Zotero.")
            if e.code == 404:
                raise ValueError("Zotero didn't find that user ID. Use the number shown as \u201cYour user ID for use in "
                                 "API calls\u201d at zotero.org/settings/keys (not your username).")
            if e.code in (429, 500, 502, 503, 504) and attempt < tries - 1:
                retry = e.headers.get("Retry-After") if e.headers else None
                time.sleep(min(int(retry), 60) if retry and retry.isdigit() else wait)
                wait = min(wait * 2, 30)
                continue
            raise ValueError(f"Zotero answered with an error ({e.code}). Please try again in a few minutes.")
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            if attempt < tries - 1:
                time.sleep(wait)
                wait = min(wait * 2, 30)
                continue
            raise ValueError(f"Couldn't reach Zotero ({getattr(e, 'reason', e)}). Check your internet connection.")


def _zotero_csl(batch, paths=None):
    """Entries of Zotero's API (api.zotero.org, or the local API of the open Zotero 7) -> CSL items for import_items,
    each with its collections as projects ("Parent / Child", as the Zotero file import names them)."""
    out = []
    for entry in batch or []:
        data = entry.get("data") or {}
        if data.get("itemType") in ("attachment", "note", "annotation"):
            continue  # a PDF or note on its own, not a reference
        c = entry.get("csljson") or {}
        if isinstance(c, str):  # the local API (Zotero's export) sends it as text: a JSON list of one item
            try:
                c = json.loads(c)
            except ValueError:
                c = {}
        if isinstance(c, list):
            c = c[0] if c and isinstance(c[0], dict) else {}
        c = dict(c) if isinstance(c, dict) else {}
        if not c:
            continue
        c["_id"] = entry.get("key") or (c.get("id") or "").split("/")[-1]
        c.pop("id", None)
        projects = sorted({paths[k] for k in data.get("collections") or [] if paths and paths.get(k)})
        if projects:
            c["_projects"] = projects
        out.append(c)
    return out


def _zotero_paths(collections):
    """{collection key: "Parent / Child"} from Zotero's API collections."""
    names = {}
    for col in collections or []:
        d = col.get("data") or col
        if d.get("key"):
            names[d["key"]] = (str(d.get("name") or ""), d.get("parentCollection") or None)

    def path_of(k, depth=0):
        name, parent = names.get(k, ("", None))
        return name if not parent or parent not in names or depth > 10 else f"{path_of(parent, depth + 1)} / {name}"
    return {k: path_of(k) for k in names}


def import_zotero_entries(entries, collections=None, project=None):
    """The open Zotero's library, read by the browser extension through Zotero's local API: references with their
    collections as projects. Returns the counts and {Zotero key: Citrello key}, for the PDFs' text that follows."""
    paths = _zotero_paths(collections)
    csl = _zotero_csl(entries, paths)
    added, skipped = import_items(csl, project, "zotero", extra_key="zotero_key")
    items = load()["items"]
    keys = {it["zotero_key"]: it["key"] for it in items if it.get("zotero_key")}
    by_doi = {core.norm_doi(it["csl"].get("DOI") or ""): it["key"] for it in items if it["csl"].get("DOI")}
    for c in csl:  # already in the library before (a duplicate, skipped): found by its DOI
        if c["_id"] not in keys and by_doi.get(core.norm_doi(c.get("DOI") or "")):
            keys[c["_id"]] = by_doi[core.norm_doi(c.get("DOI") or "")]
    return {"added": added, "skipped": skipped, "collections": len(paths), "keys": keys}


def import_from_zotero(user_id, api_key, project=None):
    """Zotero web library -> Citrello (key from zotero.org/settings/keys, read access). Any size: 100 per page."""
    user_id = str(user_id).strip()
    items, start, total = [], 0, None
    while True:
        url = f"{ZOTERO_API}/users/{urllib.parse.quote(user_id)}/items/top?format=json&include=csljson&limit=100&start={start}"
        res, headers = _zotero_get(url, api_key)
        batch = res if isinstance(res, list) else (res or {}).get("items", [])
        items += _zotero_csl(batch)
        if total is None:
            try:
                total = int(headers.get("Total-Results") or 0)
            except ValueError:
                total = 0
        start += 100
        if not batch or start >= total:
            break
    return import_items(items, project, "zotero", extra_key="zotero_key")


# --------------------------------------------------------------------------
# Export
# --------------------------------------------------------------------------

def export(items, fmt, path):
    recs = [{"number": i + 1, "csl": it["csl"]} for i, it in enumerate(items)]
    if fmt == "ris":
        core.write_ris(recs, path)
    elif fmt in ("bib", "biblatex"):
        import latex  # clean BibTeX/biblatex with Citrello's keys, so [@Key] and \cite{Key} both work
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(latex.bibtex(items, "biblatex" if fmt == "biblatex" else "bibtex"))
    elif fmt == "json":
        out = []
        for it in items:
            c = dict(it["csl"])
            c["id"] = it["key"]
            out.append(c)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)
    else:
        raise ValueError("Format must be ris, bib, biblatex or json")
    return path


def delete(keys):
    keys = {k.lstrip("@") for k in keys}
    with editing() as data:
        before = len(data["items"])
        gone = [it for it in data["items"] if it["key"] in keys or it["id"] in keys]
        data["items"] = [it for it in data["items"] if it["key"] not in keys and it["id"] not in keys]
        to_trash(data, gone)
    return before - len(data["items"])


def set_projects(key, projects):
    with editing() as data:
        it = get(data, key)
        if not it:
            raise KeyError(key)
        it["projects"] = sorted({p for p in projects if p})
        for p in it["projects"]:
            if p not in data["projects"]:
                data["projects"].append(p)
        return it


def _project_name(name):
    name = str(name or "").strip()
    if not name or name in ("*", "-"):
        raise ValueError("Type a project name.")
    return name


def rename_project(old, new):
    """Rename a project everywhere (its references, the sidebar, .bib files kept up to date for it). A name that is
    already a project merges the two. Returns how many references changed."""
    old, new = _project_name(old), _project_name(new)
    if old == new:
        return 0
    d = load()
    if old not in d["projects"] and not any(old in it.get("projects", []) for it in d["items"]):
        raise ValueError(f"There is no project called {old}.")
    import latex
    latex.rename_export_project(old, new)  # first, so the save below writes its .bib under the new name (never empty)
    changed = 0
    with editing() as data:
        for it in data["items"]:
            ps = it.get("projects", [])
            if old in ps:
                it["projects"] = list(dict.fromkeys(new if p == old else p for p in ps))
                changed += 1
        data["projects"] = list(dict.fromkeys(new if p == old else p for p in data["projects"] + [new]))
    return changed


def delete_project(name):
    """Delete a project: its references stay in the library, only the project goes (and any .bib file kept up to date
    for it stops being updated, as it is). Returns how many references were in it."""
    name = _project_name(name)
    import latex
    latex.drop_export_project(name)  # first, so the save below doesn't empty its .bib
    changed = 0
    with editing() as data:
        for it in data["items"]:
            if name in it.get("projects", []):
                it["projects"] = [p for p in it["projects"] if p != name]
                changed += 1
        data["projects"] = [p for p in data["projects"] if p != name]
    return changed


def change_projects(keys, add=(), remove=(), replace=None):
    """Many references at once: add them to projects, take them out of projects, or (replace) give them exactly
    these projects. Returns how many references changed."""
    keys = {k.lstrip("@") for k in keys}
    add = [p.strip() for p in add if p and p.strip()]
    remove = {p.strip() for p in remove if p and p.strip()}
    changed = 0
    with editing() as data:
        for it in data["items"]:
            if it["key"] not in keys and it["id"] not in keys:
                continue
            before = list(it.get("projects", []))
            projects = [p.strip() for p in replace if p and p.strip()] if replace is not None else list(before)
            projects = [p for p in projects if p not in remove]
            for p in add:
                if p not in projects:
                    projects.append(p)
            if projects != before:
                it["projects"] = projects
                changed += 1
            for p in projects:
                if p not in data["projects"]:
                    data["projects"].append(p)
    return changed


# what update_reference accepts, in plain words, and the CSL field each one sets
EDIT_FIELDS = {"title": "title", "journal": "container-title", "journal_short": "container-title-short",
               "book_title": "container-title", "volume": "volume", "issue": "issue", "pages": "page",
               "doi": "DOI", "url": "URL", "publisher": "publisher", "place": "publisher-place", "type": "type",
               "genre": "genre", "edition": "edition", "number": "number", "series": "collection-title",
               "isbn": "ISBN", "issn": "ISSN", "year": "issued", "date": "issued", "accessed": "accessed",
               "authors": "author", "editors": "editor"}
CSL_TYPES = {"article-journal", "article", "book", "chapter", "paper-conference", "thesis", "report", "webpage",
             "patent", "dataset", "standard", "legislation", "manuscript", "speech", "software", "motion_picture",
             "post", "post-weblog", "article-newspaper", "article-magazine", "entry-encyclopedia", "entry-dictionary",
             "map", "interview", "personal_communication", "broadcast", "review", "review-book", "graphic", "song",
             "treaty", "bill", "regulation", "hearing", "legal_case"}


def _date(v, field):
    if isinstance(v, dict):
        return v
    m = re.match(r"^\s*(\d{4})(?:-(\d{1,2}))?(?:-(\d{1,2}))?\s*$", str(v))
    if not m:
        raise ValueError(f"{field}: write the date as YYYY, YYYY-MM or YYYY-MM-DD (got {v!r}).")
    return {"date-parts": [[int(x) for x in m.groups() if x]]}


def _people(v, field):
    if not isinstance(v, list):
        raise ValueError(f"{field}: give a list of names, e.g. [\"Hsu, Liyi\", \"Dupré, Matthieu\"].")
    out = []
    for p in v:
        if isinstance(p, dict):
            out.append({k: str(p[k]).strip() for k in ("family", "given", "literal") if p.get(k)})
        elif isinstance(p, str) and p.strip():
            p = p.strip()
            if p.startswith("{") and p.endswith("}"):  # {Organisation name}: kept whole
                out.append({"literal": p[1:-1].strip()})
            elif "," in p:
                fam, giv = p.split(",", 1)
                out.append({"family": fam.strip(), "given": giv.strip()} if giv.strip() else {"family": fam.strip()})
            else:  # "Liyi Hsu": the last word is the family name
                parts = p.rsplit(" ", 1)
                out.append({"family": parts[-1], "given": parts[0]} if len(parts) == 2 else {"literal": p})
    return [p for p in out if p]


def _set_fields(csl, changes):
    """Puts {field: value} (names in EDIT_FIELDS, or CSL names) into `csl`; an empty value removes the field.
    Returns the CSL fields set."""
    done = []
    for name, v in changes.items():
        field = EDIT_FIELDS.get(str(name).lower(), name if name in core.CSL_KEEP else None)
        if not field:
            raise ValueError(f"Unknown field {name!r}. Fields: {', '.join(sorted(EDIT_FIELDS))}.")
        if v is None or v == "" or v == []:
            csl.pop(field, None)
        elif field in ("author", "editor"):
            csl[field] = _people(v, name)
        elif field in ("issued", "accessed"):
            csl[field] = _date(v, name)
        elif field == "type":
            if str(v) not in CSL_TYPES:
                raise ValueError(f"type: one of {', '.join(sorted(CSL_TYPES))}.")
            csl[field] = str(v)
        elif field == "DOI":
            csl[field] = core.clean_doi(str(v)) or str(v).strip()
        else:
            csl[field] = str(v).strip()
        done.append(field)
    return done


def edit_item(key, changes):
    """Change a reference's details by hand (from the connector: Claude or ChatGPT fixing what the user asked).
    `changes`: {field: value} with the names in EDIT_FIELDS (or CSL names); an empty value removes the field.
    The fields set here are kept when the reference is later checked online, and a document that cites the old
    title or DOI still finds this reference. Returns (item, list of "field: old → new")."""
    if not isinstance(changes, dict) or not changes:
        raise ValueError("Give the fields to change, e.g. {\"authors\": [\"Hsu, Liyi\"], \"year\": 2017}.")
    with editing() as data:
        it = get(data, key)
        if not it:
            raise ValueError(f"No reference with key {key!r}. Use search_references.")
        old = dict(it["csl"])
        csl = dict(old)
        done = _set_fields(csl, changes)
        new = core.trim_csl(csl)
        if not new.get("title"):
            raise ValueError("A reference needs a title.")
        hand = set(it.get("hand_fields") or [])
        hand.update(done)
        if new.get("container-title") != old.get("container-title") and "container-title-short" not in done:
            new.pop("container-title-short", None)  # the old journal's short name doesn't belong to the new one
        if (core.norm_doi(old.get("DOI")) != core.norm_doi(new.get("DOI")) or core.norm(old.get("title")) !=
                core.norm(new.get("title"))) and (old.get("title") or old.get("DOI")):
            was = {k: old[k] for k in ("title", "DOI") if old.get(k)}
            if was not in (it.get("was") or []):
                it.setdefault("was", []).append(was)
        it.setdefault("before_edit", old)  # the details as they were before any fix by hand
        it["csl"] = new
        it["hand_fields"] = sorted(hand)
        it["edited"] = _now()
        # the checks were about the old details; what the user fixed by hand is theirs to vouch for
        it["checks"] = [c for c in it.get("checks") or [] if c.get("text", "").startswith("Preprint")]
        it["reliability"] = "check" if it["checks"] else "complete"
        changes_out = []
        for field in dict.fromkeys(done):
            a, b = _show(field, old.get(field)), _show(field, new.get(field))
            if field in ("author", "editor"):
                a = "; ".join(_name(p) for p in old.get(field) or []) or "none"
                b = "; ".join(_name(p) for p in new.get(field) or []) or "none"
            changes_out.append(f"{field}: {a} → {b}")
        return it, changes_out


def _name(p):
    return p.get("literal") or ", ".join(x for x in (p.get("family"), p.get("given")) if x)


def update_item(key, csl):
    with editing() as data:
        it = get(data, key)
        if not it:
            raise KeyError(key)
        it["csl"] = core.trim_csl(csl)
        return it


# --------------------------------------------------------------------------
# Verify online: check library items against Crossref
# --------------------------------------------------------------------------

CORE_FIELDS = ("type", "title", "author", "editor", "container-title", "volume", "issue", "page",
               "issued", "DOI", "publisher", "ISSN")
DIFF_FIELDS = (("title", "title"), ("author", "authors"), ("container-title", "journal/book"),
               ("volume", "volume"), ("issue", "issue"), ("page", "pages"), ("issued", "year"), ("DOI", "DOI"))


def _as_text(c):
    """A library item written out as a reference, for Crossref's search and the checks."""
    names = ", ".join(a.get("literal") or f"{a.get('family', '')}, {a.get('given', '')}".strip(", ")
                      for a in c.get("author", [])[:6])
    parts = [f"{names} ({core.year_of(c) or 'n.d.'})." if names else f"({core.year_of(c) or 'n.d.'}).",
             c.get("title", "") + ".", c.get("container-title") or c.get("publisher") or ""]
    for k in ("volume", "issue", "page"):
        if c.get(k):
            parts.append(str(c[k]))
    if c.get("DOI"):
        parts.append("doi:" + c["DOI"])
    return " ".join(p for p in parts if p)


def _show(field, v):
    if field == "author":
        return f"{len(v)} author(s)" if v else "none"
    if field == "issued":
        try:
            return str(v["date-parts"][0][0])
        except (KeyError, IndexError, TypeError):
            return "none"
    return str(v) if v else "none"


def verify_item(it, email=None):
    """Check one library item online. Returns (new_csl, checks, reliability, changes, found_online)."""
    old = dict(it["csl"])
    raw = _as_text(old)
    csl, source, meta = core.crossref_lookup(raw, {k: old[k] for k in ("title", "DOI") if old.get(k)}, email)
    if meta.get("error"):
        raise ConnectionError(meta["error"])  # leave the item as it is
    rec = {"number": 0, "raw": raw, "source": source or "library", "csl": csl or old, "typed": old, "meta": meta}
    core.assess_references([rec])
    new = rec["csl"]
    if source and new is not old:  # the publisher record is the authority for the bibliographic core...
        merged = dict(old)
        merged.update({k: v for k, v in new.items() if v})
        # ...but keep what it does not have (article numbers, "SSRN Electronic Journal", ...) and
        # don't shorten "8214-8229" to "8214"
        op, np_ = str(old.get("page") or ""), str(new.get("page") or "")
        if op and np_ and "-" not in np_ and re.match(re.escape(np_) + r"\s*[-–]", op):
            merged["page"] = old["page"]
        new = core.trim_csl(merged)
    else:
        new = dict(old)
        if meta.get("doi_cleaned"):
            new["DOI"] = meta["doi_cleaned"][1]
    def same_text(x, y):  # ignore case, accents, hyphen/dash variants and punctuation
        f = lambda t: re.sub(r"[\W_]+", " ", "".join(ch for ch in unicodedata.normalize("NFKD", t or "")
                                                     if not unicodedata.combining(ch)).lower()).strip()
        return f(x) == f(y)

    changes = []
    for field, label in DIFF_FIELDS:
        a, b = _show(field, old.get(field)), _show(field, new.get(field))
        if field == "DOI":
            if core.norm_doi(old.get("DOI")) != core.norm_doi(new.get("DOI")):
                changes.append(f"{label}: {a} → {b}")
            continue
        if field == "author" and old.get(field) and new.get(field):
            a = ", ".join(x.get("family") or x.get("literal", "") for x in old[field][:3])
            b = ", ".join(x.get("family") or x.get("literal", "") for x in new[field][:3])
        if field == "title":
            if not same_text(a, b):
                changes.append(f"{label}: “{a[:60]}” → “{b[:60]}”")
        elif field in ("container-title", "page") and same_text(a, b):
            continue
        elif a != b:
            changes.append(f"{label}: {a} → {b}")
    checks = [c for c in rec["checks"] if c["text"] != "Not found online; the details were read from your text"]
    if not source:
        checks.insert(0, {"level": "check", "text": "Not found on Crossref (common for web pages, reports and books)"})
    reliability = ("problem" if any(c["level"] == "problem" for c in checks)
                   else "check" if checks else "verified" if source else "complete")
    return new, checks, reliability, changes, bool(source)


def repair_verified():
    """Earlier versions of verify dropped details the publisher record lacked and shortened page ranges.
    Restore them from the copy kept before verification. Returns how many references were repaired."""
    fixed = 0
    with editing() as data:
        for it in data["items"]:
            prev, cur = it.get("previous_csl"), it["csl"]
            if not prev:
                continue
            changed = False
            hand = set(it.get("hand_fields") or [])
            for k, v in prev.items():
                if v and not cur.get(k) and k not in hand:
                    cur[k] = v
                    changed = True
            op, cp = str(prev.get("page") or ""), str(cur.get("page") or "")
            if op and cp and "-" not in cp and re.match(re.escape(cp) + r"\s*[-–]", op) and "page" not in hand:
                cur["page"] = prev["page"]
                changed = True
            fixed += changed
    return fixed


NO_ANSWER = "The publishers' service isn't answering right now. That says nothing about these references: nothing was changed. Try again later."


GIVEN_MAX = 100
GIVEN_FIELDS = "title, authors (each \"Family, Given\"), year, journal, volume, issue, pages, doi"


def _given_name(p):
    """A name as people write it in a list: "Page MJ" is Page, M. J.; "et al." is nobody."""
    if not isinstance(p, str):
        return p
    p = re.sub(r"(^|[\s,]+)(et al\.?|and others)\s*$", "", p.strip(), flags=re.I)
    m = re.match(r"^([^,{]+?)\s+((?:[A-Z]\.?[ -]?){1,4})$", p)
    return f"{m.group(1)}, {m.group(2)}" if m else p


def given_csl(ref):
    """A reference the user pasted in a chat, split into fields by the AI -> CSL. Raises ValueError."""
    if not isinstance(ref, dict):
        raise ValueError(f"Give this reference's details as fields: {GIVEN_FIELDS}.")
    ref = {k: v for k, v in ref.items() if v not in (None, "", [])}
    for k in ("authors", "editors"):
        if isinstance(ref.get(k), list):
            ref[k] = [n for n in map(_given_name, ref[k]) if n]
    if not re.match(r"\s*\d{4}(-\d{1,2}){0,2}\s*$", str(ref.get("year", "2000"))):  # "n.d.", "in press"
        del ref["year"]
    csl = {}
    _set_fields(csl, ref)
    csl = core.trim_csl(csl)
    if not csl.get("title") and not csl.get("DOI"):
        raise ValueError("This reference needs at least a title or a DOI.")
    return csl


def verify_given(refs, email=None, seconds=None):
    """Check references that aren't in the library (pasted in a chat). Nothing is added or saved.

    Returns {"checked", "results": [{number, reference, verdict, issues, differences}], "not_checked": [numbers]}, with
    "remaining": [numbers] when time ran out."""
    out = {"checked": 0, "results": [], "not_checked": []}
    failures, started = 0, time.monotonic()
    for n, ref in enumerate(refs[:GIVEN_MAX], 1):
        if seconds is not None and n > 1 and time.monotonic() - started > seconds:
            out["remaining"] = list(range(n, len(refs) + 1))
            return out
        try:
            csl = given_csl(ref)
        except ValueError as e:
            out["results"].append({"number": n, "error": str(e)})
            continue
        try:
            new, checks, rel, changes, found = verify_item({"csl": csl}, email)
        except ConnectionError:
            failures += 1
            if failures >= 3:
                out["stopped"] = NO_ANSWER
                out["not_checked"] += list(range(n, len(refs) + 1))
                return out
            out["not_checked"].append(n)
            continue
        failures = 0
        out["checked"] += 1
        r = {"number": n, "reference": short_ref({"csl": csl if csl.get("title") else new}), "verdict": rel,
             "issues": [c["text"] for c in checks]}
        # where the list and the publisher's record disagree; a detail the list leaves out isn't a mistake
        wrong = [c for c in changes if c.startswith(("journal/book:", "volume:", "issue:", "pages:")) and ": none →" not in c]
        if found and wrong:
            r["differences"] = wrong
        out["results"].append(r)
    if len(refs) > GIVEN_MAX:
        out["remaining"] = list(range(GIVEN_MAX + 1, len(refs) + 1))
    return out


def verify(keys=None, include_verified=False, email=None, progress=None, seconds=None):
    """Verify library items (all, or the given keys). Saves after each item. After `seconds` it stops before the next
    item, and "remaining_keys" lists the ones not looked at.

    Returns {"checked", "verified", "check", "problem", "not_found", "changed": [{key, changes}], "not_checked": [keys]}.
    """
    repaired = repair_verified()
    data = load()
    items = [it for it in data["items"] if (not keys or it["key"] in keys)
             and (include_verified or it.get("reliability") != "verified")]
    out = {"checked": 0, "verified": 0, "check": 0, "problem": 0, "not_found": 0, "changed": [], "problems": [],
           "to_check": len(items), "stopped": None, "repaired": repaired}
    out["not_checked"] = []  # no answer for these (no internet, a busy service): that's never a problem with the paper
    failures, started = 0, time.monotonic()
    for i, it in enumerate(items, 1):
        if seconds is not None and i > 1 and time.monotonic() - started > seconds:
            out["remaining_keys"] = [x["key"] for x in items[i - 1:]]
            break
        if progress:
            progress(i, len(items), it["key"])
        try:
            new, checks, rel, changes, found = verify_item(it, email)
        except ConnectionError:
            failures += 1
            if failures >= 2 and out["checked"] == 0 or failures >= 5:
                out["stopped"] = NO_ANSWER
                out["not_checked"] += [x["key"] for x in items[i - 1:]]
                break
            out["not_checked"].append(it["key"])
            continue
        except Exception:  # anything else: say it wasn't checked and carry on
            out["not_checked"].append(it["key"])
            continue
        failures = 0
        hand = it.get("hand_fields") or []
        if hand:  # fixed by hand: the online record doesn't overrule the user
            for f in hand:
                if it["csl"].get(f):
                    new[f] = it["csl"][f]
                else:
                    new.pop(f, None)
            labels = dict(DIFF_FIELDS)
            changes = [c for c in changes if not any(c.startswith(labels[f] + ":") for f in hand if f in labels)]
        with editing() as d:
            cur = get(d, it["id"])
            if cur:
                if changes:
                    cur.setdefault("previous_csl", cur["csl"])
                cur.update(csl=new, checks=checks, reliability=rel, checked_online=_now())
        out["checked"] += 1
        out[rel if rel in ("verified", "check", "problem") else "check"] += 1
        out["not_found"] += not found
        if changes:
            out["changed"].append({"key": it["key"], "changes": changes})
        if rel == "problem":
            out["problems"].append({"key": it["key"], "issues": [c["text"] for c in checks if c["level"] == "problem"]})
        time.sleep(0.05)  # be gentle with Crossref
    return out
