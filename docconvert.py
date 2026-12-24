"""Turning a document's citations into Citrello for Word's citations, in place.

The Word add-in checks the document with "Check and fix" (doccheck.check), then asks for a plan: which paragraphs
hold citations made some other way (Zotero, Mendeley Desktop and Mendeley Cite, EndNote, Word's own citations,
the web app's fields, [@Key] markers, typed citations with a typed list) and where the reference list is. For each
of those paragraphs the add-in sends Word's own XML of the paragraph (Office.js getOoxml); convert_paragraph() wraps
each citation in a content control tagged CITRELLO_CITATION_v1_<base64 JSON> and gives it back. The text stays as
it was: the add-in then formats everything in the chosen style with Word's Track Changes on, so what changes shows
as revisions.

Paragraphs are found again in Word by their text (sig: letters and digits only) and how many earlier paragraphs
have the same text (nth).
"""
import ast
import base64
import copy
import json
import re
import secrets
import unicodedata

import docx
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.oxml.parser import oxml_parser
from lxml import etree

import citeformat
import citrello_core as core
import doccheck
import library

TAG = "CITRELLO_CITATION_v1_"
BIB = "CITRELLO_BIBLIOGRAPHY"
W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
KEEP = ("locator", "label", "prefix", "suffix", "suppress-author")
MANAGER_OF_FIELD = (("ZOTERO_ITEM", "zotero"), ("CSL_CITATION", "mendeley"), ("EN.CITE", "endnote"))


def sig(text):
    """A paragraph's text as letters and digits (the add-in computes the same from Word's paragraph.text)."""
    s = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^0-9a-z]+", "", s)


def own_texts(p):
    """The paragraph's w:t elements, without those of a text box anchored in it (Word's paragraph.text has none)."""
    texts = list(p.iter(qn("w:t")))
    if next(p.iter(qn("w:txbxContent")), None) is None:
        return texts
    boxed = {t for b in p.iter(qn("w:txbxContent")) for t in b.iter(qn("w:t"))}  # (texts keeps the elements alive)
    return [t for t in texts if t not in boxed]


def para_text(p):
    return "".join(t.text or "" for t in own_texts(p))


def body_paras(body):
    """The body's paragraphs in order, as Word's body.paragraphs lists them (text boxes left out)."""
    return [p for p in body.iter(qn("w:p")) if not any(a.tag == qn("w:txbxContent") for a in p.iterancestors())]


def payload_tag(items):
    payload = {"citationID": secrets.token_hex(4), "citationItems": items, "properties": {"noteIndex": 0}}
    return TAG + base64.b64encode(json.dumps(payload, ensure_ascii=False).encode("utf-8")).decode()


def make_sdt(items, title="Citrello citation"):
    sdt = OxmlElement("w:sdt")
    pr = OxmlElement("w:sdtPr")
    alias = OxmlElement("w:alias")
    alias.set(qn("w:val"), title)
    tag = OxmlElement("w:tag")
    tag.set(qn("w:val"), payload_tag(items))
    ident = OxmlElement("w:id")
    ident.set(qn("w:val"), str(secrets.randbelow(2 ** 31)))
    pr.extend([alias, tag, ident])
    content = OxmlElement("w:sdtContent")
    sdt.extend([pr, content])
    return sdt, content


# ---------------------------------------------------------------------------
# The plan: which references the document cites, under which keys
# ---------------------------------------------------------------------------

class Plan:
    def __init__(self, path, report):
        self.path, self.report = path, report
        data = library.load()
        self.library = data
        index = library._index(data["items"])
        by_id = {it["id"]: it for it in data["items"]}
        canon = {}
        for d in report.get("duplicates", []):  # the same paper listed twice: one reference
            for n in d["numbers"][1:]:
                canon[n] = d["numbers"][0]
        self.num_key, self.ident_key, self.csl = {}, {}, {}
        self.in_library = {it["key"] for it in data["items"]}
        taken = {it["key"] for it in data["items"]}
        refs = {r["number"]: r for r in report["refs"]}
        # citations that are Citrello's already keep their keys (their reference's id is its key)
        self.own_keys = set()
        for t in docx.Document(path).element.body.iter(qn("w:tag")):
            val = t.get(qn("w:val")) or ""
            if val.startswith(TAG):
                pl = doccheck._b64json(val[len(TAG):]) or {}
                self.own_keys.update(str(ci.get("id")) for ci in pl.get("citationItems", []) if ci.get("id"))
        for r in report["refs"]:
            base = refs.get(canon.get(r["number"], r["number"]), r)
            if base["number"] in self.num_key:
                key = self.num_key[base["number"]]
            elif base.get("manager_id") in self.own_keys:  # the details as checked online, under its own key
                key = base["manager_id"]
                self.csl[key] = dict(base["csl"])
                taken.add(key)
            else:
                hit, how = index.find(base["csl"])
                if hit in by_id and how == "same DOI" and doccheck.another_paper(by_id[hit]["csl"], base["csl"]):
                    hit = None  # a wrong DOI: the library's paper is another one
                if hit and hit in by_id:  # in the library: its key, and the library's details
                    key = by_id[hit]["key"]
                    self.csl[key] = dict(by_id[hit]["csl"])
                else:
                    key = library.make_key(base["csl"], taken)
                    taken.add(key)
                    self.csl[key] = dict(base["csl"])
                self.num_key[base["number"]] = key
            self.num_key[r["number"]] = key
            for ident in [r.get("manager_id")] + (r.get("other_ids") or []):
                if ident:
                    self.ident_key[ident] = key
        self.finder = None
        self.typed_notes = []
        document = docx.Document(path)
        try:
            heading, entries = core.find_bibliography(document)
        except SystemExit:
            heading, entries = None, []
        self.entries = entries
        if report["source"] == "typed" and entries:
            mode = core.detect_mode(entries)
            by_num = {r["number"]: r for r in report["refs"]}
            self.finder = core.numeric_finder(by_num, {"bracket", "superscript"}) if mode == "numeric" \
                else core.author_year_finder(report["refs"])
        elif report["source"] not in ("typed", "pdf"):  # one typed by hand among a reference manager's: "(Topham, 2017)"
            by_name = core.author_year_finder(report["refs"])
            self.finder = lambda p, full, sup, _report: by_name(p, full, sup, [])  # only the ones that match a paper
        self.document = document
        self.heading = heading
        self.word_sources = None

    def item(self, key, extra=None):
        c = dict(self.csl.get(key) or {})
        c["id"] = key
        out = {"id": key, "itemData": c}
        out.update({k: v for k, v in (extra or {}).items() if v not in (None, "", False) and k in KEEP})
        return out

    def key_for(self, ident, csl):
        if ident in self.ident_key:
            return self.ident_key[ident]
        key = library.make_key(csl, set(self.csl))  # cited but not in the report (shouldn't happen)
        self.csl[key] = dict(csl)
        self.ident_key[ident] = key
        return key

    # ----- what one citation field holds -----
    def field_items(self, instr, data):
        s = instr.strip()
        up = s.upper()
        out = []
        if "CSL_CITATION" in up:
            m = re.search(r"CSL_CITATION\s+(\{.*\})\s*$", s, re.S)
            try:
                payload = json.loads(m.group(1)) if m else {}
            except ValueError:
                payload = {}
            for ci in payload.get("citationItems", []):
                d = dict(ci.get("itemData") or {})
                ident = str((ci.get("uris") or [None])[0] or ci.get("id") or d.get("id") or "")
                if d:
                    out.append(self.item(self.key_for(ident, d), ci))
            manager = "zotero" if "ZOTERO_ITEM" in up else "mendeley"
        elif up.startswith("ADDIN EN.CITE"):
            for ident, c in doccheck._endnote_items(data or s):
                out.append(self.item(self.key_for(ident, c)))
            manager = "endnote"
        elif re.match(r"CITATION\s", s):
            if self.word_sources is None:
                self.word_sources = doccheck._word_sources(self.path)
            for tag in re.findall(r"(?:^CITATION|\\m)\s+(\S+)", s):
                if tag in self.word_sources:
                    out.append(self.item(self.key_for("word:" + tag, self.word_sources[tag])))
            manager = "word"
        else:
            return None, None
        return out, manager

    def marker_finder(self):
        def find(p, full, sup, report):
            out = []
            for m in citeformat.MARKER_RE.finditer(full):
                items = []
                for g in citeformat.parse_marker(m.group(1)) or []:
                    it = library.get(self.library, g["key"])
                    if not it:
                        items = None
                        break
                    key = self.ident_key.get("key:" + it["key"]) or it["key"]
                    self.csl.setdefault(key, dict(it["csl"]))
                    items.append({"key": key, "locator": g.get("locator"), "label": g.get("label"),
                                  "prefix": g.get("prefix"), "suppress": g.get("suppress")})
                if items:
                    out.append((m.start(), m.end(), items))
            return out
        return find


# ---------------------------------------------------------------------------
# One paragraph
# ---------------------------------------------------------------------------

def _fld(el):
    fc = el.find(qn("w:fldChar")) if el.tag == qn("w:r") else None
    return (fc.get(qn("w:fldCharType")), fc) if fc is not None else (None, None)


def _fld_data(fc):
    fd = fc.find(qn("w:fldData")) if fc is not None else None
    if fd is None or not fd.text:
        return ""
    raw = base64.b64decode(re.sub(r"\s+", "", fd.text) + "==")
    for enc in ("utf-8", "utf-16"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return ""


def _fields(parent, plan, counts, notes):
    """Citation fields among `parent`'s children -> content controls (the result text kept). Returns the count."""
    n = 0
    children = list(parent)
    i = 0
    while i < len(children):
        kind, fc = _fld(children[i])
        if kind != "begin":
            i += 1
            continue
        depth, j, instr, sep = 1, i + 1, "", None
        while j < len(children) and depth:
            k, _ = _fld(children[j])
            if k == "begin":
                depth += 1
            elif k == "end":
                depth -= 1
            elif k == "separate" and depth == 1 and sep is None:
                sep = j
            if depth == 1 and sep is None and children[j].tag == qn("w:r"):
                instr += "".join(t.text or "" for t in children[j].findall(qn("w:instrText")))
            j += 1
        if depth:  # the field goes on in another paragraph (a reference list): not a citation
            break
        end = j - 1
        items, manager = plan.field_items(instr, _fld_data(fc))
        if items:
            sdt, content = make_sdt(items)
            for el in children[(sep + 1 if sep else end):end]:
                if el.tag == qn("w:r") and _fld(el)[0] is None and el.find(qn("w:instrText")) is None:
                    content.append(copy.deepcopy(el))
            children[i].addprevious(sdt)
            for el in children[i:end + 1]:
                parent.remove(el)
            counts[manager] = counts.get(manager, 0) + 1
            n += 1
        elif manager:
            notes.append("A citation without its papers' details was left as it is.")
        i = end + 1
    for el in list(parent.findall(qn("w:fldSimple"))):
        items, manager = plan.field_items(el.get(qn("w:instr")) or "", "")
        if items:
            sdt, content = make_sdt(items)
            for r in el.findall(qn("w:r")):
                content.append(copy.deepcopy(r))
            el.addprevious(sdt)
            parent.remove(el)
            counts[manager] = counts.get(manager, 0) + 1
            n += 1
    return n


def _mendeley_cite(parent, plan, counts):
    n = 0
    for sdt in list(parent.findall(qn("w:sdt"))):
        tag = sdt.find(qn("w:sdtPr") + "/" + qn("w:tag"))
        val = tag.get(qn("w:val")) if tag is not None else ""
        if not val.upper().startswith("MENDELEY_CITATION"):
            continue
        payload = doccheck._b64json(re.sub(r"^MENDELEY_CITATION(?:_v\d+)?_", "", val, flags=re.I)) or {}
        items = []
        for ci in payload.get("citationItems", []):
            d = dict(ci.get("itemData") or {})
            ident = str((ci.get("uris") or [None])[0] or ci.get("id") or d.get("id") or "")
            if d:
                items.append(plan.item(plan.key_for(ident, d), ci))
        if not items:
            continue
        tag.set(qn("w:val"), payload_tag(items))
        pr = sdt.find(qn("w:sdtPr"))
        alias = pr.find(qn("w:alias"))
        if alias is None:
            alias = OxmlElement("w:alias")
            pr.insert(0, alias)
        alias.set(qn("w:val"), "Citrello citation")
        counts["mendeley_cite"] = counts.get("mendeley_cite", 0) + 1
        n += 1
    return n


def _wrap_spans(p, finder, make_items, manager, counts, notes):
    """Typed citations and [@Key] markers: the runs holding each one go into a content control."""
    segs = core.segments(p)
    full = "".join(s[3] for s in segs)
    sup = "".join(("1" if s[4] else "0") * len(s[3]) for s in segs)
    report = []
    found = sorted(finder(p, full, sup, report), key=lambda f: f[0])
    notes += report
    n = 0
    for s, e, items in reversed(found):
        covered = [seg for seg in segs if seg[1] < e and seg[2] > s]
        if not covered or any(seg[0] is None for seg in covered) or len({seg[0].getparent() for seg in covered}) > 1:
            notes.append(f"Left as it is (inside another field): {full[s:e]!r}")
            continue
        first, last = covered[0], covered[-1]
        runs = [seg[0] for seg in covered]
        if last[2] > e:
            core.split_run(last[0], e - last[1])
        if first[1] < s:
            right = core.split_run(first[0], s - first[1])
            runs = [right] if first[0] is last[0] else [right] + runs[1:]
        sdt, content = make_sdt(make_items(items))
        runs[0].addprevious(sdt)
        for r in runs:
            content.append(r)
        n += 1
    if n:
        counts[manager] = counts.get(manager, 0) + n
    return n


def convert_p(p, plan, notes=None):
    """Convert the citations in one w:p element (changed in place). -> {manager: count}"""
    counts, notes = {}, notes if notes is not None else []
    for parent in [p] + p.findall(qn("w:hyperlink")):
        _fields(parent, plan, counts, notes)
        _mendeley_cite(parent, plan, counts)
    if plan.finder:
        def typed(items):
            return [plan.item(plan.num_key[it["ref"]["number"]],
                              {"locator": it.get("locator"), "label": it.get("label"), "prefix": it.get("prefix"),
                               "suppress-author": it.get("suppress")}) for it in items]
        _wrap_spans(p, plan.finder, typed, "typed", counts, notes)
    _wrap_spans(p, plan.marker_finder(),
                lambda items: [plan.item(it["key"], {"locator": it["locator"], "label": it["label"], "prefix": it["prefix"],
                                                     "suppress-author": it["suppress"]}) for it in items],
                "citrello", counts, notes)
    return counts


def look(path):
    """A quick first look, before the references are checked online: does the document have citations that aren't
    Citrello for Word's, and any that are?"""
    fields = doccheck.read_citations(path)
    foreign = any(m != "citrello_word" for m in fields["managers"])
    if not foreign:
        document = docx.Document(path)
        foreign = any(citeformat.MARKER_RE.search(para_text(p)) for p in body_paras(document.element.body))
        if not foreign and not fields["items"]:
            try:
                foreign = bool(core.find_bibliography(document)[1])
            except SystemExit:
                pass
    return {"foreign": foreign, "own": "citrello_word" in fields["managers"]}


def _tag(sdt):
    tag = sdt.find(qn("w:sdtPr") + "/" + qn("w:tag"))
    return (tag.get(qn("w:val")) or "") if tag is not None else ""


def _cites(p, own):
    """Where each citation just converted is in the paragraph (counted in sig() characters, which Word's text and the
    file's share) and what it cites, so a click on it in Word finds its papers. `own`: tags that were there before."""
    out, texts, at = [], [], 0
    for t in own_texts(p):
        n = len(sig(t.text))
        texts.append((t, at, at + n))
        at += n
    for sdt in p.iter(qn("w:sdt")):
        tag = _tag(sdt)
        if not tag.startswith(TAG) or tag in own:
            continue
        inside = [(s, e) for t, s, e in texts if any(a is sdt for a in t.iterancestors())]
        if not inside:
            continue
        before = "".join(t.text or "" for t, s, e in texts if e <= inside[0][0])[-60:]
        items = (doccheck._b64json(tag[len(TAG):]) or {}).get("citationItems", [])
        out.append({"s": inside[0][0], "e": inside[-1][1], "text": para_text(sdt), "before": before,
                    "items": [{k: v for k, v in ci.items() if k != "itemData"} for ci in items]})
    return out


def unmatched(report):
    """Typed citations that couldn't be matched to one paper: [{"text" (as in the document), "why", "q" (what to
    search the library for)}]."""
    out = []

    def add(text, why, q=""):
        if text and all(x["text"] != text for x in out):
            out.append({"text": text, "why": why, "q": q})
    for i in report["citation_issues"]:
        t = i["text"]
        m = re.match(r"Citation (.+?) points to a reference that isn't in the list", t)
        if m:
            add(m.group(1), "Not in the reference list. Which paper is it?")
            continue
        m = re.match(r"NOT CONVERTED \((.*)\): (['\"].+['\"])$", t, re.S)
        if m:
            try:
                text = ast.literal_eval(m.group(2))
            except (ValueError, SyntaxError):
                continue
            if m.group(1).startswith("year without"):
                text = text[text.rfind("("):]
            name = re.search(r"[^\W\d_][\w'’-]+", text)
            several = "more than one" in m.group(1)
            add(text, "More than one paper matches. Which one?" if several else "No paper in the list matches it",
                name.group(0) if name else "")
        elif t.startswith("Markers for references that aren't in your library:"):
            for k in re.findall(r"\[@([^\]]+)\]", t):
                add(f"[@{k}]", "Not in your library. Which paper is it?", re.sub(r"\d.*$", "", k))
    return out[:30]


def not_found(r):
    """No online record of this reference (a web page or a report has none to find, so it isn't counted)."""
    said = [c["text"] for c in r.get("checks") or []]
    return any("may not exist" in t for t in said) or (
        any(t.startswith("Not found online") for t in said) and not any(t.startswith("Web page") for t in said))


def papers(plan):
    """The document's papers, as the citations will hold them: {key: {"csl", "lib" (in the library already), "numbers" (in the
    report), "missing" (not found online: it may not exist)}}."""
    out = {}
    for r in plan.report["refs"]:
        key = plan.num_key.get(r["number"], r.get("manager_id"))
        if key in plan.csl and plan.csl[key].get("title"):
            x = out.setdefault(key, {"csl": plan.csl[key], "lib": key in plan.in_library, "numbers": [], "missing": True})
            x["numbers"].append(r["number"])
            x["missing"] = x["missing"] and not_found(r)
    return out


def add_papers(plan, keys=None, project=None):
    """The document's papers go to the library (all, or `keys`), under the keys the citations use. -> {"added",
    "keys": {old key: the library's}} (they differ when the paper got into the library since the plan)"""
    checks = {plan.num_key.get(r["number"], r.get("manager_id")): r for r in reversed(plan.report["refs"])}
    want = [k for k in papers(plan) if keys is None or k in keys]
    added, moved = 0, {}
    with library.editing() as data:
        index = library._index(data["items"])
        for key in want:
            r = checks[key]
            it, created, _ = library.add_csl(data, dict(plan.csl[key]), project, "document", raw=r.get("raw"), key=key, index=index,
                                             extra={k: r[k] for k in ("checks", "reliability") if r.get(k)})
            added += created
            plan.in_library.add(it["key"])
            if it["key"] != key and key not in plan.own_keys:
                moved[key] = it["key"]
                plan.csl[it["key"]] = dict(it["csl"])
                for m in (plan.num_key, plan.ident_key):
                    m.update({k: it["key"] for k, v in m.items() if v == key})
    return {"added": added, "keys": moved}


def make_plan(path, report):
    """-> (Plan, summary for the add-in)"""
    plan = Plan(path, report)
    body = plan.document.element.body
    paras = body_paras(body)
    bib_ids = {id(e[1]._p) for e in plan.entries}
    heading_at = next((i for i, p in enumerate(paras) if plan.heading is not None and p is plan.heading._p), None)
    seen, targets, counts, notes, already = {}, [], {}, [], 0
    for i, p in enumerate(paras):
        s = sig(para_text(p))
        nth = seen.get(s, 0)
        seen[s] = nth + 1
        already += sum(1 for t in p.iter(qn("w:tag")) if (t.get(qn("w:val")) or "").startswith(TAG))
        if not s or id(p) in bib_ids:
            continue
        saved = plan.finder
        if heading_at is not None and i >= heading_at:
            plan.finder = None  # typed citations live before the reference list
        q, own = copy.deepcopy(p), {_tag(x) for x in p.iter(qn("w:sdt"))}
        c = convert_p(q, plan, notes)
        plan.finder = saved
        if c:
            targets.append({"sig": s, "nth": nth, "count": sum(c.values()), "cites": _cites(q, own)})
            for k, v in c.items():
                counts[k] = counts.get(k, 0) + v
    # the reference list
    bib = None
    tags = [(t.get(qn("w:val")) or "") for t in body.iter(qn("w:tag"))]
    if any(t.upper().startswith("CITRELLO_BIBLIOGRAPHY") for t in tags):
        bib = {"kind": "done"}
    elif any(t.upper().startswith("MENDELEY_BIBLIOGRAPHY") for t in tags):
        bib = {"kind": "cc", "tag": "MENDELEY_BIBLIOGRAPHY"}
    elif plan.entries:
        def where(p_el):
            s = sig(para_text(p_el))
            return {"sig": s, "nth": sum(1 for q in paras[:paras.index(p_el)] if sig(para_text(q)) == s)}
        bib = {"kind": "paragraphs", "first": where(plan.entries[0][1]._p), "last": where(plan.entries[-1][1]._p),
               "count": len(plan.entries)}
    names = {k: doccheck.MANAGERS.get(k, k) for k in counts}
    names["typed"] = "typed by hand"
    names["citrello"] = "[@Key] markers"
    return plan, {"citations": sum(counts.values()), "by": {names[k]: v for k, v in counts.items()},
                  "already": already, "paragraphs": targets, "bibliography": bib, "notes": notes[:20],
                  "papers": papers(plan), "unmatched": unmatched(report)}


def convert_ooxml(plan, pkg):
    """Word's XML of a paragraph (flat OPC from getOoxml) -> (the same with citations converted, count)."""
    try:
        root = etree.fromstring(pkg.encode("utf-8") if isinstance(pkg, str) else pkg, oxml_parser)
    except etree.XMLSyntaxError:
        raise ValueError("Word's copy of the paragraph couldn't be read.")
    total = 0
    for body in root.iter(f"{{{W}}}body"):
        for p in body.findall(f"{{{W}}}p"):
            total += sum(convert_p(p, plan).values())
    _slim(root)
    return etree.tostring(root, encoding="unicode"), total


PKG = "http://schemas.microsoft.com/office/2006/xmlPackage"
_NOT_NEEDED = re.compile(r"^/(word/webSettings\.xml|docProps/|customXml/|word/glossary/|word/webextensions/)", re.I)


def _slim(root):
    """Word sends each paragraph with parts of the whole document in tow (one had 27 MB of web settings, more than Word
    takes back at a time): the ones a paragraph never needs don't go back."""
    for part in root.findall(f"{{{PKG}}}part"):
        name = part.get(f"{{{PKG}}}name") or ""
        if _NOT_NEEDED.match(name):
            root.remove(part)
        elif name.endswith(".rels"):
            folder = "/word/" if name.startswith("/word/") else "/"
            for rels in part.iter("{http://schemas.openxmlformats.org/package/2006/relationships}Relationships"):
                for rel in list(rels):
                    to = rel.get("Target") or ""
                    path = to if to.startswith("/") else "/" + to[3:] if to.startswith("../") else folder + to
                    if rel.get("TargetMode") != "External" and _NOT_NEEDED.match(path):
                        rels.remove(rel)


# ---------------------------------------------------------------------------
# Documents whose citations are Citrello's already: what "Fix them" changes, and what only the writer can fix
# ---------------------------------------------------------------------------

FIXED_BY_REBUILDING = re.compile(r"listed more than once|reference list has \d+ entries|Refresh the bibliography|"
                                 r"No reference list|Listed twice", re.I)
# corrected by "Fix them" / converting (the details found online are used) when the paper was found online
FIXED_BY_CORRECTING = re.compile(r"^(Title differs|Authors differ|Year differs)|was not found; the paper was found by its title")
MINOR = re.compile(r"^(No DOI|Preprint|Web page)")  # worth knowing, not worth a comment in the text


def fixes(plan):
    """For each Citrello citation's paper: the details checked online (when they differ) and the reference it merges
    into (the same paper listed twice). -> {"changes": {key: {"into", "csl", "what"}}, "corrected", "merged", "others":
    {"corrected", "merged"}, "list": [{"paper", "what"}]}: `others` counts what making the other citations Citrello's
    corrects on the way; `list` says what each correction is, before anything is changed (a reviewer reads it too)"""
    changes, corrected, merged = {}, 0, 0
    todo = lambda what: re.sub(r"\bcorrected\b", "to correct", re.sub(r"\badded\b", "to add", re.sub(r"\bcompleted\b", "to complete", "; ".join(what))))  # noqa: E731
    listed = [{"paper": _label(next(r for r in plan.report["refs"] if r["number"] == d["numbers"][0])),
               "what": f"listed {len(d['numbers'])} times ({', '.join(f'[{n}]' for n in d['numbers'])})", "numbers": d["numbers"]}
              for d in plan.report.get("duplicates") or []]

    def say(r, what):  # a paper listed twice has one line
        same = next((x for x in listed if r["number"] in x["numbers"]), None)
        if not same:
            listed.append({"paper": _label(r), "what": what, "numbers": [r["number"]]})
        elif what not in same["what"]:
            same["what"] += "; " + what
    others, dups = set(), sum(len(d["numbers"]) - 1 for d in plan.report.get("duplicates") or [])
    for r in plan.report["refs"]:
        old = r.get("manager_id")
        for x in r.get("other_ids") or []:  # the same paper under another of Citrello's keys: one key
            if x in plan.own_keys and x != plan.num_key.get(r["number"]):
                k = plan.num_key[r["number"]]
                changes[x] = {"into": k, "csl": dict(plan.csl.get(k) or r["csl"], id=k), "what": ["merged with the same paper"]}
        if old not in plan.own_keys:
            if r.get("typed_text"):  # its details were read from a line of text: only what the check calls different
                differs = [c["text"] for c in r.get("checks", []) if FIXED_BY_CORRECTING.search(c["text"])]
            else:
                differs = [todo(doccheck._changes(r.get("typed") or {}, r["csl"]))] if r.get("lookup") else []
            if any(differs):
                say(r, " ".join(differs))
                others.add(plan.num_key.get(r["number"], old))  # a paper listed twice counts once
            continue
        new = plan.num_key.get(r["number"], old)
        what = doccheck._changes(r.get("typed") or {}, r["csl"]) if r.get("lookup") else []
        if new == old and not what:
            continue
        csl = dict(plan.csl.get(new) or r["csl"], id=new)
        changes[old] = {"into": new, "csl": csl, "what": (["merged with the same paper"] if new != old else []) + what}
        merged += new != old
        corrected += bool(what) and new == old
        if what:
            say(r, todo(what))
    return {"changes": changes, "corrected": corrected, "merged": merged,
            "others": {"corrected": len(others), "merged": max(0, dups - merged)}, "list": listed}


def _label(r):
    c = r["csl"]
    names = [a.get("family") or a.get("literal") or "" for a in c.get("author", [])]
    who = names[0] + " et al." if len(names) > 2 else " & ".join(n for n in names if n)
    who = who or str(c.get("title") or "")[:40]
    return f"[{r['number']}] {who or c.get('title', '')[:40]} ({core.year_of(c) or 'n.d.'})"


def _web_page(r):
    """A web page listed with its link and the day it was opened: that is a complete reference without a date or author."""
    c = r["csl"]
    return c.get("type") == "webpage" and bool(c.get("URL") and c.get("accessed"))


def notes(plan):
    """What only the writer can fix, each with where it is in the text: [{"text", "at": {"kind": "citation", "key"} |
    {"kind": "search", "text"} | {"kind": "bibliography"}}]. The add-in turns them into Word comments."""
    out = []
    for r in plan.report["refs"]:
        found = bool(r.get("lookup"))
        checks = [c["text"] for c in r.get("checks", []) if not FIXED_BY_REBUILDING.search(c["text"])
                  and not MINOR.search(c["text"]) and not (_web_page(r) and re.match(r"No (date|author)", c["text"])) and not (found and FIXED_BY_CORRECTING.search(c["text"]))]
        if r.get("reliability") not in ("problem", "check") or not checks:
            continue
        text = f"Citrello: {_label(r)}: " + " ".join(checks)
        if r.get("cited") is False:
            out.append({"text": text + " It's in the reference list but never cited.",
                        "at": {"kind": "search", "text": (r.get("raw") or "")[:60]}})
        else:
            out.append({"text": text, "at": {"kind": "citation", "key": plan.num_key.get(r["number"], r.get("manager_id"))}})
    for i in plan.report["citation_issues"]:
        t = i["text"]
        if i["level"] == "info" or FIXED_BY_REBUILDING.search(t):
            continue
        m = re.match(r"Citation (.+?) points to a reference that isn't in the list", t)
        if m:
            out.append({"text": f"Citrello: citation {m.group(1)} points to a reference that isn't in the list. Which "
                                "paper is it? Cite it from your library, or add it to the list.",
                        "at": {"kind": "search", "text": m.group(1)}})
            continue
        m = re.match(r"NOT CONVERTED \((.*?)\): ['\"](.+)['\"]$", t)
        if m:
            out.append({"text": f"Citrello: this citation couldn't be matched to a reference ({m.group(1)}).",
                        "at": {"kind": "search", "text": m.group(2)[:120]}})
            continue
        if t.startswith("Markers for references that aren't in your library:"):
            for k in re.findall(r"\[@([^\]]+)\]", t):
                out.append({"text": f"Citrello: [@{k}] isn't in your library. Add the paper, or cite another one.",
                            "at": {"kind": "search", "text": "[@" + k}})
            continue
        if t.startswith("In the list but never cited:"):
            continue  # one note per reference, above (its own problems), or nothing: the rebuilt list leaves them out
        out.append({"text": "Citrello: " + t, "at": {"kind": "bibliography"}})
    for r in plan.report["refs"]:  # never cited, with nothing else wrong: one note on its entry in the list
        if r.get("cited") is False and not any(n["text"].startswith(f"Citrello: {_label(r)}") for n in out):
            out.append({"text": f"Citrello: {_label(r)} is in the reference list but never cited.",
                        "at": {"kind": "search", "text": (r.get("raw") or "")[:60]}})
    return out
