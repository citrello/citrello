"""
Check the references of any Word document, whichever reference manager made it (or none).

Reads the citations that Zotero, Mendeley, EndNote, Citrello and Word's own citation tool store inside the
document; otherwise uses the typed reference list. Then:
- checks every reference online (retracted, DOI that doesn't exist or points to another paper, authors or year
  that don't match the publisher's record, no DOI, preprint, web page);
- finds the same paper listed twice;
- finds citation mistakes: a citation pointing to a reference that isn't in the list, references never cited,
  a reference list that doesn't match the citations (not updated);
and can add every reference to the Citrello library.
"""
import base64
import copy
import html
import json
import re
import zipfile
import xml.etree.ElementTree as ET

import docx
from docx.oxml.ns import qn

import citeformat
import citrello_core as core

MANAGERS = {"citrello": "Citrello [@Key] markers", "zotero": "Zotero", "mendeley": "Mendeley Desktop or Citrello", "mendeley_cite": "Mendeley Cite", "citrello_word": "Citrello for Word", "endnote": "EndNote", "word": "Word's own citations",
            "typed": "typed by hand", "pdf": "PDF", "other": "another reference manager"}


# ---------------------------------------------------------------------------
# Reading citation fields
# ---------------------------------------------------------------------------

def _fields(document):
    """[(instr, fldData text)] for every field in the body, footnotes included where python-docx exposes them."""
    out = []
    for f in [f for root in [document.element.body, *core.note_roots(document)] for f in citeformat.find_fields(root)]:
        data = ""
        fc = f["begin"].find(qn("w:fldChar"))
        fd = fc.find(qn("w:fldData")) if fc is not None else None
        if fd is not None and fd.text:
            raw = base64.b64decode(re.sub(r"\s+", "", fd.text) + "==")
            for enc in ("utf-8", "utf-16"):
                try:
                    data = raw.decode(enc)
                    break
                except UnicodeDecodeError:
                    continue
        out.append((f["instr"], data))
    for root in [document.element.body, *core.note_roots(document)]:
        for el in root.iter(qn("w:fldSimple")):
            out.append((el.get(qn("w:instr")) or "", ""))
    return out


def _csl_items(instr):
    """CSL items from a Zotero / Mendeley / Citrello citation field."""
    m = re.search(r"CSL_CITATION\s+(\{.*\})\s*$", instr, re.S)
    if not m:
        return []
    try:
        payload = json.loads(m.group(1))
    except ValueError:
        return []
    items = []
    for ci in payload.get("citationItems", []):
        d = dict(ci.get("itemData") or {})
        ident = (ci.get("uris") or [None])[0] or ci.get("id") or d.get("id")
        if d:
            items.append((str(ident or ""), d))
    return items


def _text(el, path):
    found = el.find(path)
    return "".join(found.itertext()).strip() if found is not None else ""


def _endnote_items(xml_text):
    """CSL items from EndNote's <EndNote><Cite>...<record> XML."""
    xml_text = html.unescape(xml_text) if "&lt;EndNote" in xml_text else xml_text
    m = re.search(r"<EndNote>.*</EndNote>", xml_text, re.S)
    if not m:
        return []
    try:
        root = core.parse_xml(m.group(0))
    except ET.ParseError:
        return []
    items = []
    for cite in root.iter("Cite"):
        rec = cite.find("record")
        if rec is None:
            continue
        ident = _text(rec, "rec-number") or _text(cite, "RecNum")
        kind = (rec.find("ref-type").get("name") if rec.find("ref-type") is not None else "") or ""
        c = {"type": {"Journal Article": "article-journal", "Book": "book", "Book Section": "chapter",
                      "Conference Proceedings": "paper-conference", "Conference Paper": "paper-conference",
                      "Thesis": "thesis", "Report": "report", "Web Page": "webpage"}.get(kind, "article-journal"),
             "title": _text(rec, "titles/title"),
             "container-title": _text(rec, "titles/secondary-title") or _text(rec, "periodical/full-title"),
             "volume": _text(rec, "volume"), "issue": _text(rec, "number"), "page": _text(rec, "pages"),
             "publisher": _text(rec, "publisher"), "DOI": core.norm_doi(_text(rec, "electronic-resource-num")),
             "URL": _text(rec, "urls/related-urls/url")}
        authors = []
        for a in rec.iter("author"):
            name = "".join(a.itertext()).strip()
            if name:
                fam, _, given = name.partition(",")
                authors.append({"family": fam.strip(), "given": given.strip()} if given else {"literal": fam.strip()})
        if authors:
            c["author"] = authors
        y = re.search(r"\d{4}", _text(rec, "dates/year") or _text(cite, "Year"))
        if y:
            c["issued"] = {"date-parts": [[int(y.group(0))]]}
        c = {k: v for k, v in c.items() if v}
        if c.get("title"):
            items.append((f"endnote:{ident}", c))
    return items


def _word_sources(path):
    """Word's built-in citation tool keeps sources in customXml (b:Sources). -> {tag: csl}"""
    ns = {"b": "http://schemas.openxmlformats.org/officeDocument/2006/bibliography"}
    out = {}
    try:
        with zipfile.ZipFile(path) as z:
            for name in z.namelist():
                if not name.startswith("customXml/item") or not name.endswith(".xml"):
                    continue
                data = z.read(name)
                if b"bibliography" not in data:
                    continue
                root = core.parse_xml(data)
                for src in root.findall("b:Source", ns):
                    t = lambda tag: (src.findtext(f"b:{tag}", default="", namespaces=ns) or "").strip()  # noqa: E731
                    c = {"type": {"JournalArticle": "article-journal", "Book": "book", "BookSection": "chapter",
                                  "ConferenceProceedings": "paper-conference", "Report": "report",
                                  "InternetSite": "webpage", "DocumentFromInternetSite": "webpage"}.get(t("SourceType"), "article"),
                         "title": t("Title"), "container-title": t("JournalName") or t("BookTitle") or t("ConferenceName"),
                         "volume": t("Volume"), "issue": t("Issue"), "page": t("Pages"), "publisher": t("Publisher"),
                         "DOI": core.norm_doi(t("DOI")), "URL": t("URL")}
                    people = src.findall(".//b:Author/b:Author/b:NameList/b:Person", ns)
                    if people:
                        c["author"] = [{"family": p.findtext("b:Last", "", ns), "given": p.findtext("b:First", "", ns)}
                                       for p in people]
                    corp = src.findtext(".//b:Author/b:Author/b:Corporate", default="", namespaces=ns)
                    if corp and not people:
                        c["author"] = [{"literal": corp}]
                    y = re.search(r"\d{4}", t("Year"))
                    if y:
                        c["issued"] = {"date-parts": [[int(y.group(0))]]}
                    if t("Tag") and c["title"]:
                        out[t("Tag")] = {k: v for k, v in c.items() if v}
    except (zipfile.BadZipFile, ET.ParseError, KeyError):
        pass
    return out


def _b64json(text):
    text = re.sub(r"\s+", "", text or "")
    for dec in (base64.b64decode, base64.urlsafe_b64decode):
        try:
            return json.loads(dec(text + "=" * (-len(text) % 4)).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            continue
    return None


def content_controls(body):
    """Mendeley Cite keeps each citation in a content control tagged MENDELEY_CITATION_v3_<base64 JSON> and the
    reference list in one tagged MENDELEY_BIBLIOGRAPHY; Citrello for Word does the same with CITRELLO_CITATION_v1_
    and CITRELLO_BIBLIOGRAPHY. -> [(sdt element, "citation" | "bibliography", payload)]"""
    out = []
    for sdt in body.iter(qn("w:sdt")):
        tag = sdt.find(qn("w:sdtPr") + "/" + qn("w:tag"))
        val = tag.get(qn("w:val")) if tag is not None else ""
        if not val:
            continue
        if val.upper().startswith(("MENDELEY_CITATION", "CITRELLO_CITATION")):  # Citrello for Word: the same layout
            payload = _b64json(re.sub(r"^(?:MENDELEY|CITRELLO)_CITATION(?:_v\d+)?_", "", val, flags=re.I))
            if payload:
                out.append((sdt, "citation", payload))
        elif val.upper().startswith(("MENDELEY_BIBLIOGRAPHY", "CITRELLO_BIBLIOGRAPHY")):
            out.append((sdt, "bibliography", None))
    return out


def _payload_csl(payload):
    items = []
    for ci in payload.get("citationItems", []):
        d = dict(ci.get("itemData") or {})
        ident = (ci.get("uris") or [None])[0] or ci.get("id") or d.get("id")
        if d:
            items.append((str(ident or ""), d, {k: ci[k] for k in ("locator", "label", "prefix", "suffix",
                                                                    "suppress-author") if ci.get(k)}))
    return items


def read_citations(path):
    """-> {"manager", "citations": [[ids]], "items": {id: csl}, "bibliography_field": bool, "other": int}"""
    document = docx.Document(path)
    core.accept_changes(document.element.body)  # a citation taken out with tracked changes isn't cited any more
    managers, citations, items, bib_field, other = set(), [], {}, False, 0
    word_sources, kinds = None, {}  # kinds: which program each id is from
    for instr, data in _fields(document):
        s = instr.strip()
        up = s.upper()
        group = []
        if "CSL_CITATION" in up:
            managers.add("zotero" if "ZOTERO_ITEM" in up else "mendeley")
            for ident, c in _csl_items(s):
                items.setdefault(ident, c)
                group.append(ident)
        elif up.startswith("ADDIN EN.CITE"):
            managers.add("endnote")
            for ident, c in _endnote_items(data or s):
                items.setdefault(ident, c)
                group.append(ident)
        elif re.match(r"CITATION\s", s):
            managers.add("word")
            if word_sources is None:
                word_sources = _word_sources(path)
            for tag in re.findall(r"(?:^CITATION|\\m)\s+(\S+)", s):
                if tag in word_sources:
                    items.setdefault("word:" + tag, word_sources[tag])
                    group.append("word:" + tag)
        elif re.search(r"ZOTERO_BIBL|CSL_BIBLIOGRAPHY|EN\.REFLIST|^BIBLIOGRAPHY", up):
            bib_field = True
        elif re.search(r"ADDIN (RW\.|PAPERS2|REFMGR|CITAVI|F1000|EN\.)", up):
            other += 1
            managers.add("other")
        if group:
            citations.append(group)
    for sdt, kind, payload in [x for root in [document.element.body, *core.note_roots(document)] for x in content_controls(root)]:  # Mendeley Cite, Citrello for Word
        tag = sdt.find(qn("w:sdtPr") + "/" + qn("w:tag"))
        managers.add("citrello_word" if tag.get(qn("w:val"), "").upper().startswith("CITRELLO") else "mendeley_cite")
        if kind == "bibliography":
            bib_field = True
            continue
        group = []
        for ident, c, _ in _payload_csl(payload):
            items.setdefault(ident, c)
            kinds.setdefault(ident, "citrello_word" if tag.get(qn("w:val"), "").upper().startswith("CITRELLO") else "mendeley_cite")
            group.append(ident)
        if group:
            citations.append(group)
    return {"managers": sorted(managers), "citations": citations, "items": items, "kinds": kinds, "bibliography_field": bib_field,
            "other": other}


# ---------------------------------------------------------------------------
# PDF: the text of the reference list and of the body
# ---------------------------------------------------------------------------

PDF_HEADING_RE = core.BIB_HEADING_RE
NUM_START_RE = re.compile(r"^\s*(?:\[(\d{1,3})\]\s*|\((\d{1,3})\)\s+|(\d{1,3})[.)]\s+)(?=\S)")
# "Smith, J.", "Smith JA,", "van der Berg, Jan", "World Health Organization. (2016)"
STRONG_START_RE = re.compile(rf"^(?:{core.PARTICLE}{core.CAP}[\w'’\-]+(?: {core.PARTICLE}{core.CAP}[\w'’\-]+)?(?:, ?(?:{core.CAP}\.|{core.CAP}{{1,3}}[,.( ]|et al)| [A-Z]{{1,3}}(?:-[A-Z])?(?:,|\.| \(| et al))|"
                             rf"{core.CAP}[^.()]{{2,90}}?[.,]? \((?:1[5-9]|20)\d\d)")
AUTHOR_START_RE = re.compile(r"^[A-Z\u00C0-\u017F][\w\u00C0-\u017F'\u2019\-]+(?: [A-Z][\w'\-]+)?,\s+(?:[A-Z]\.|[A-Z][a-z]+)")


def pdf_text(path):
    """Text of each page, with running headers/footers and page numbers removed."""
    from pypdf import PdfReader
    reader = PdfReader(path)
    pages = [(p.extract_text() or "").splitlines() for p in reader.pages]
    counts = {}
    for lines in pages:
        for ln in set(l.strip() for l in lines):
            counts[ln] = counts.get(ln, 0) + 1
    repeated = {ln for ln, n in counts.items() if n >= 3 and len(pages) >= 4 and len(ln) < 120}
    out = []
    for lines in pages:
        for i, ln in enumerate(lines):
            t = ln.strip()  # (a number alone in the middle of a page is the end of a DOI, not the page's number)
            if not t or t in repeated or re.fullmatch(r"\d{1,4}" if min(i, len(lines) - 1 - i) < 3 else r"(?!)", t) or re.fullmatch(r"page \d+( of \d+)?", t, re.I):
                continue
            out.append(t)
    return out


def _join(text, ln):
    """The next line of a PDF put after the text so far. A link or DOI cut by the line end stays in one piece; a hyphen
    at the line end goes only from an ordinary word ("applica-tion", not "2010-2015" or "Al-Rfou")."""
    last, first = text.rsplit(None, 1)[-1], ln.split(None, 1)[0]
    link = re.search(r"https?:|www\.|10\.\d{4,9}/", last)
    if link and (re.search(r"[/\-‐–_.=?&(:]$", last) or re.match(r"[/_=?&]", first)) and not re.match(r"[A-Z\[(]?[a-zA-Z]+[,.]?$|\[", first):
        return text + ln
    if link and last.endswith(("/", "-", "_", "doi.org/")) and not first.startswith("["):
        return text + ln
    if text.endswith(("-", "‐", "\u00ad")) and not text.endswith((" -", " ‐")):
        return (text[:-1] if re.match(r"[a-zà-ÿ]", ln) else text) + ln
    return text + " " + ln


def split_pdf_references(lines):
    """-> (body lines, [(number, text)]) from the lines of a PDF."""
    return _split_pdf(lines)[:2]


def _split_pdf(lines):
    """-> (body lines, [(number, text)], are the references numbered in the PDF)"""
    start = None
    for i in range(len(lines) - 1, -1, -1):
        if PDF_HEADING_RE.match(lines[i]):
            start = i
            break
    if start is None:
        return lines, [], False
    body, rest = lines[:start], lines[start + 1:]
    for j, ln in enumerate(rest):
        if core.AFTER_LIST_RE.match(ln) or core.CAPTION_RE.match(ln):
            rest = rest[:j]
            break
    numbered = sum(1 for ln in rest if NUM_START_RE.match(ln))
    by_author = sum(1 for ln in rest if AUTHOR_START_RE.match(ln))
    use_numbers = numbered >= 2 or (numbered == 1 and not by_author)  # short lists count too
    entries, cur, expect = [], None, 1
    for ln in rest:
        m = NUM_START_RE.match(ln) if use_numbers else None
        n = int(next(g for g in m.groups() if g)) if m else None
        new = (m and n in (expect, expect + 1)) if use_numbers else (cur is None or (
            (STRONG_START_RE.match(ln) or AUTHOR_START_RE.match(ln)) and _finished(cur[1])) or (
            STRONG_START_RE.match(ln) and _dated(cur[1]) and re.search(r"\((?:19|20)\d\d[a-z]?\)", ln)))
        if new:
            if cur:
                entries.append(cur)
            if m:
                expect = n + 1
                ln = ln[m.end():].lstrip()
            cur = [n or len(entries) + 1, ln]
        elif cur:
            cur[1] = _join(cur[1], ln)
    if cur:
        entries.append(cur)
    if not use_numbers:  # "Accounting, Economics, and Law, 1(1)." looks like a name and is the end of the one before
        whole = []
        for n, t in entries:
            if whole and not _dated(t) and (not LINK_END_RE.search(whole[-1][1]) or not STRONG_START_RE.match(t)):
                whole[-1][1] = _join(whole[-1][1], t)
            else:
                whole.append([len(whole) + 1, t])
        entries = whole
    return body, [(n, re.sub(r"\s+", " ", t).strip()) for n, t in entries if len(t) > 25], use_numbers


LINK_END_RE = re.compile(r"(?:https?:|10\.\d{4,9}/)\S*$")


def _dated(text):
    return re.search(r"\b(?:1[5-9]|20)\d{2}[a-z]?\b|n\.\s?d\.|in press|forthcoming", core.DOI_RE.sub(" ", core.URL_RE.sub(" ", text)), re.I)


def _finished(text):
    """Can a reference end here? It has its year, and a full stop, a number or a link at the end."""
    return bool(LINK_END_RE.search(text) or (_dated(text) and re.search(r"[.\d)\]]\s*$", text)))


YEAR_IN = re.compile(r"\b(19|20)\d{2}[a-z]?\b")


def _pdf_cited(body_text, refs, numbered):
    """Which references the body cites: numbers in [..] for numbered lists; surname and year otherwise."""
    if numbered:
        cited = set()
        top = max(r["number"] for r in refs)
        for m in re.finditer(r"\[([\d,;\s\u2013\-]+)\]", body_text):
            nums = [int(x) for x in re.findall(r"\d+", m.group(1))]
            if not nums or 0 in nums or max(nums) > max(top + 60, 2 * top) or core._NOT_CITED_BEFORE.search(body_text[max(0, m.start() - 30):m.start()]):
                continue  # an interval, a year, an index
            for part in re.split("[,;]", m.group(1)):
                a, _, b = part.replace("\u2013", "-").strip().partition("-")
                if a.strip().isdigit():
                    lo = int(a)
                    hi = int(b) if b.strip().isdigit() else lo
                    cited.update(range(lo, min(hi, lo + 200) + 1))
        return cited
    cited, plain_text = set(), core.plain(body_text)
    for r in refs:
        fam = next((a.get("family") or str(a.get("literal") or "").split(",")[0] for a in r["csl"].get("author", []) if a), "")
        y = core.year_of(r["csl"])
        if fam and y and re.search(re.escape(core.plain(fam).split()[-1]) + r"(?:[^;()]|\((?=[12]\d{3})){0,80}?" + y, plain_text, re.I):
            cited.add(r["number"])
    return cited


# ---------------------------------------------------------------------------
# The check
# ---------------------------------------------------------------------------

def _raw(c):
    names = ", ".join((a.get("family") or a.get("literal") or "") for a in c.get("author", [])[:3])
    parts = [names, f"({core.year_of(c)})" if core.year_of(c) else "", c.get("title", ""), c.get("container-title", ""),
             c.get("volume", ""), c.get("page", ""), f"doi:{c['DOI']}" if c.get("DOI") else ""]
    return ". ".join(p for p in parts if p)


def another_paper(a, b):
    """Two records with one DOI but titles that have nothing in common: one of them has a wrong DOI."""
    x, y = core._words(a.get("title") or ""), core._words(b.get("title") or "")
    return bool(x and y) and len(x & y) / min(len(x), len(y)) < 0.3


def _same_paper(a, b):
    """The same paper in two reference managers' words (one may have a tidied DOI)."""
    if core.fold(a.get("title")) != core.fold(b.get("title")) or not core.fold(a.get("title")):
        da, db = core.norm_doi(a.get("DOI")), core.norm_doi(b.get("DOI"))
        return bool(da) and da == db and not another_paper(a, b)
    if not a.get("DOI") or not b.get("DOI"):
        fam = lambda c: core.fold(((c.get("author") or [{}])[0]).get("family") or "")  # noqa: E731
        return fam(a) == fam(b) and core.year_of(a) == core.year_of(b)
    return bool({core.norm_doi(a["DOI"]), *core.doi_candidates(a["DOI"])} & {core.norm_doi(b["DOI"]), *core.doi_candidates(b["DOI"])})


def _one_each(order, items, kinds, listed):
    """A paper cited under two ids (some citations are Citrello's and some another manager's, or a co-author's library)
    is one reference when the document's list shows it once. -> [[id, the other ids it has]]. Two of them stay two when
    the list really shows the paper twice."""
    groups = []
    for ident in order:
        g = next((g for g in groups if _same_paper(items[g[0]], items[ident])), None)
        g.append(ident) if g else groups.append([ident])
    out = []
    texts = [core.fold(t) for t in listed]
    for g in groups:
        if len(g) == 1:
            out.append(g)
            continue
        title = core.fold(items[g[0]].get("title"))
        names = [core.fold(a.get("family") or a.get("literal")) for a in (items[g[0]].get("author") or [])[:1]]
        shown = sum(title in t and all(n in t for n in names) for t in texts) if title else 0  # (another paper can share its title)
        by_kind = {k: sum(kinds.get(i) == k for i in g) for k in {kinds.get(i) for i in g}}
        keep = max(min(shown, len(g)), *by_kind.values())  # twice in one program: its list has both
        g = sorted(g, key=lambda i: kinds.get(i) != "citrello_word") if keep == 1 else g  # Citrello's own id stays
        out += [[i] for i in g[1:keep]] + [[g[0]] + g[keep:]]
    first = {i: n for n, i in enumerate(order)}
    return sorted(out, key=lambda g: min(first[i] for i in g))


def _list_differs(refs, texts):
    """-> (numbers of the cited references that aren't in the printed list, how many printed ones aren't cited)"""
    folded, used, absent = [core.fold(t) for t in texts], set(), []
    for r in refs:
        c = r["csl"]
        title, who = core.fold(c.get("title"))[:60], core.fold(next((a.get("family") or a.get("literal") for a in c.get("author") or c.get("editor") or []), ""))
        at = [i for i, t in enumerate(folded) if (len(title) >= 8 and title in t) or (who and who in t and core.year_of(c) and core.year_of(c) in t)]
        best = next((i for i in at if i not in used), None)
        if best is not None:
            used.add(best)
        elif not at:
            absent.append(r["number"])
    return absent, len(texts) - len(used) if not absent else 0


def _duplicates(refs):
    idx, groups, by_num = core.LibraryIndex(), {}, {r["number"]: r["csl"] for r in refs}
    for r in refs:
        hit, how = idx.find(r["csl"])
        if hit is not None and how == "same DOI" and another_paper(by_num[hit], r["csl"]):
            continue
        if hit is not None:
            groups.setdefault(hit, {"numbers": [hit], "how": how})["numbers"].append(r["number"])
        else:
            idx.add(r["number"], r["csl"].get("title"), r["csl"].get("DOI"), core.year_of(r["csl"]), r["csl"].get("author"))
    return list(groups.values())


PAPERS = ("article-journal", "article-magazine", "paper-conference", "chapter")  # what the registries would know


def _ask(raw, typed, email):
    """core.crossref_lookup; for a paper cited with a reference manager that it doesn't know, a second place is asked
    too, and only when neither has it is it "not found" (meta["nowhere"]). Typed references say that already."""
    csl, src, meta = core.crossref_lookup(raw, typed, email)
    if not csl and not meta and typed.get("type") in PAPERS and typed.get("title") and core._found_elsewhere(raw, typed, email) is False:
        meta = {"nowhere": True}
    return csl, src, meta


def _look_up(raw, typed, email, known):
    """core.crossref_lookup, asking online only for what `known` (the lookups of an earlier check) doesn't have: the same
    reference as it was, or one that now holds the publisher's record of its DOI."""
    if known is None:
        return _ask(raw, typed, email)
    same = json.dumps([re.sub(r"^\s*[\[(]?\d+[\]).]*\s+", "", raw), typed], sort_keys=True, default=str)
    if same in known:
        return copy.deepcopy(known[same])
    doi = core.norm_doi(typed.get("DOI")) if typed.get("DOI") else ""
    if doi and ("doi", doi) in known:
        csl, src, meta = copy.deepcopy(known[("doi", doi)])
        if not core.doi_points_elsewhere(csl, typed, raw, meta):
            return csl, src, meta
    csl, src, meta = _ask(raw, typed, email)
    if not (meta or {}).get("error"):  # no answer: asked again the next time
        known[same] = copy.deepcopy((csl, src, meta))
        if csl and csl.get("DOI"):  # what this DOI is, without what was wrong with the reference
            known[("doi", core.norm_doi(csl["DOI"]))] = copy.deepcopy((csl, "crossref-doi" if src == "crossref-search" else src, {
                k: v for k, v in (meta or {}).items() if k not in ("doi_cleaned", "doi_replaced", "right_doi", "title_not_found")}))
    return csl, src, meta


def check(path, offline=False, email=None, progress=None, known=None):
    """The full report for one .docx. known: a dict that keeps what was looked up online, so that checking the document
    again after a change only looks for what is new."""
    say = progress or (lambda *a: None)
    citation_issues, refs = [], []
    is_pdf = path.lower().endswith(".pdf")
    if is_pdf:
        body, pdf_entries, numbered = _split_pdf(pdf_text(path))
        if not pdf_entries:
            raise ValueError("No reference list was found in this PDF (a heading such as 'References' followed by "
                             "the entries). Scanned PDFs without text can't be read.")
        fields, entries = {"items": {}, "managers": [], "other": 0, "bibliography_field": False}, []
    else:
        fields = read_citations(path)
        document = docx.Document(path)
        core.accept_changes(document.element.body)
        try:
            _, entries = core.find_bibliography(document)
        except SystemExit:
            entries = []
        # [@Key] markers (text written with Claude or ChatGPT): their references come from the library
        import library
        data = library.load()
        unknown = []
        for text in [core.text_of(p._p) for p in core.body_paragraphs(document)] + \
                [core.text_of(p) for root in core.note_roots(document) for p in root.iter(qn("w:p"))]:
            for m in citeformat.MARKER_RE.finditer(text):
                group = []
                for g in citeformat.parse_marker(m.group(1)) or []:
                    it = library.get(data, g["key"])
                    if not it:
                        unknown.append(g["key"])
                        continue
                    ident = "key:" + it["key"]
                    fields["items"].setdefault(ident, dict(it["csl"]))
                    group.append(ident)
                if group:
                    fields["citations"].append(group)
                    if "citrello" not in fields["managers"]:
                        fields["managers"].append("citrello")
        if unknown:
            citation_issues.append({"level": "problem", "text": "Markers for references that aren't in your library: "
                                    + ", ".join(f"[@{k}]" for k in sorted(set(unknown))[:15]) + "."})

    if is_pdf:
        source = "pdf"
        for i, (num, text) in enumerate(pdf_entries, 1):
            refs.append({**core.resolve_reference(num, text, True), "cited": None, "typed_text": True})
        body_text = " ".join(body)
        body_text = re.sub(r"([^\W\d_])[-\u2010\u00ad] (?=[a-zà-ÿ])", r"\1", body_text)  # words cut by a line end
        body_text = re.sub(r"(\w)[-\u2010] (?=[A-ZÀ-Þ\d])", r"\1-", body_text)  # "Mares-" "Perlman"
        cited = _pdf_cited(body_text, refs, numbered)
        if len(cited & {r["number"] for r in refs}) * 2 >= len(refs):  # fewer: it cites in a way that can't be read here (raised numbers)
            for r in refs:
                r["cited"] = r["number"] in cited
            if numbered:
                listed = {r["number"] for r in refs}
                ghost = sorted(n for n in cited if n not in listed)
                if ghost:
                    citation_issues.append({"level": "problem", "text": "Cited but not in the reference list: " +
                                            ", ".join(f"[{n}]" for n in ghost[:15]) + "."})
        citation_issues.append({"level": "info", "text": "Read from a PDF: citations are matched from the text, "
                                "so check anything flagged as never cited."})
    elif fields["items"]:
        source = [m for m in fields["managers"] if m != "other"][0] if [m for m in fields["managers"] if m != "other"] else "other"
        order = []
        for group in fields["citations"]:
            for ident in group:
                if ident not in order:
                    order.append(ident)
        for n, (ident, *others) in enumerate(_one_each(order, fields["items"], fields.get("kinds") or {}, [e[2] for e in entries]), 1):
            c = dict(core.with_year(fields["items"][ident]))
            for role in ("author", "editor"):
                if isinstance(c.get(role), list):
                    c[role] = core.whole_names(c[role])
            refs.append({"number": n, "raw": _raw(c), "source": source, "csl": dict(c), "typed": dict(c), "meta": {},
                         "manager_id": ident, "cited": True, **({"other_ids": others} if others else {})})
        if entries and len(entries) != len(refs):
            absent, extra = _list_differs(refs, [e[2] for e in entries])
            if absent or extra:
                citation_issues.append({"level": "check", "text": f"The reference list has {len(entries)} entries, but the document cites "
                                        f"{len(refs)} different references. Refresh the bibliography in "
                                        f"{MANAGERS.get(source, 'your reference manager')}."
                                        + (" Not in the list: " + ", ".join(f"[{n}]" for n in absent[:10]) + "." if absent else "")})
        if not entries and not fields["bibliography_field"]:
            citation_issues.append({"level": "check", "text": "No reference list was found at the end of the document."})
        if fields["other"]:
            citation_issues.append({"level": "check", "text": f"{fields['other']} citation(s) from another reference "
                                    "manager couldn't be read and aren't checked."})
    elif entries:
        source = "typed"
        for i, (num, _, text) in enumerate(entries, 1):
            say(i, len(entries), "Reading the reference list")
            refs.append({**core.resolve_reference(num, text, True), "cited": None, "typed_text": True})
        try:
            dry = core.convert_document(path, refs)  # finds the typed citations; nothing is saved
            cited = set(dry["cited"])
            if dry["mode"] != "numeric":  # cited in words a citation reader misses: the name with the year, or the name alone (MLA)
                cited |= _pdf_cited(dry["text"], refs, False)
                if len(cited) * 2 < len(refs):
                    text = f" {core.norm(dry['text'])} "
                    cited |= {r["number"] for r in refs for a in r["csl"].get("author", [])[:1] if f" {core.norm(a.get('family') or a.get('literal'))} " in text}
            if len(cited) * 2 >= len(refs) or len(refs) < 4:
                for r in refs:
                    r["cited"] = r["number"] in cited
            elif len(refs) > len(cited):
                citation_issues.append({"level": "info", "text": "The way this document cites couldn't be read, so its citations weren't matched with the list."})
            for msg in dry["report"]:
                citation_issues.append({"level": "problem", "text": msg})
            nums = [e[0] for e in entries]
            missing = [n for n in range(min(nums), max(nums) + 1) if n not in nums] if dry["mode"] == "numeric" else []
            if dry.get("lists", 1) > 1:
                citation_issues.append({"level": "info", "text": f"This document has {dry['lists']} reference lists. The last one was checked."})
            if missing:
                citation_issues.append({"level": "problem", "text": "The numbered list skips " +
                                        ", ".join(f"[{n}]" for n in missing[:10]) + "."})
        except (SystemExit, Exception) as e:  # citations not recognised: still check the list itself
            citation_issues.append({"level": "check", "text": f"The citations in the text couldn't be matched ({e})."})
    else:
        raise ValueError("No references found. Citrello looks for citations made with Zotero, Mendeley (Desktop or "
                         "Cite), EndNote or Word's own tool, for [@Key] markers, and for a typed list under a heading "
                         "such as 'References' or 'Bibliography'. If your document has references, please send it to "
                         "us (github.com/citrello/citrello/issues) so we can support its format.")

    # online check, one reference at a time
    failures = 0
    for i, r in enumerate(refs, 1):
        say(i, len(refs), "Checking references online" if not offline else "Checking references")
        if offline:
            r["meta"] = {"error": "offline"}  # not looked for: never "not found"
            continue
        typed = core.parse_reference(r["raw"]) if r.get("typed_text") else r["typed"]
        try:
            csl, src, meta = _look_up(r["raw"], typed, email, known)
            failures = 0
        except ConnectionError:
            offline = True
            r["meta"] = {"error": "offline"}
            continue
        except Exception as e:  # one failed lookup (refused, timed out...) never stops the check
            failures += 1
            r.setdefault("lookup_error", str(e)[:200])
            r["meta"] = {"error": str(e)[:200]}
            if failures >= 3:  # several in a row: treat as offline, keep the rest of the report
                offline = True
            continue
        if csl:
            r.update(csl=csl, meta=meta, typed=typed, source=src, lookup=src)
        elif meta:  # not found, but we learnt something (e.g. the DOI doesn't exist), or there was no answer
            r["meta"] = meta
    core.assess_references(refs)

    for r in refs:  # the right DOI is another reference's: say which one
        right = core.norm_doi((r.get("meta") or {}).get("right_doi"))
        twin = right and next((x for x in refs if x is not r and core.norm_doi(x["csl"].get("DOI")) == right), None)
        if twin:
            for c in r["checks"]:
                c["text"] = re.sub(r"; this paper's DOI seems to be \S+$", f"; the paper with this title is already reference [{twin['number']}]", c["text"])

    dups = _duplicates(refs)
    never = [r["number"] for r in refs if r.get("cited") is False]
    if never:
        citation_issues.append({"level": "check", "text": "In the list but never cited: "
                                + ", ".join(f"[{n}]" for n in never[:15]) + ("…" if len(never) > 15 else "")})
    for d in dups:
        citation_issues.append({"level": "problem", "text": "The same paper is listed more than once: " +
                                " = ".join(f"[{n}]" for n in d["numbers"]) + f" ({d['how']})."})
    counts = {k: sum(r["reliability"] == k for r in refs) for k in ("verified", "check", "problem")}
    return {"source": source, "manager": MANAGERS.get(source, source), "managers": fields["managers"],
            "online": not offline and not all((r.get("meta") or {}).get("error") for r in refs), "references": len(refs), "counts": counts, "duplicates": dups,
            "citation_issues": citation_issues, "refs": refs}


# ---------------------------------------------------------------------------
# Fixing a Word document
# ---------------------------------------------------------------------------

COMPARE = (("title", "title"), ("container-title", "journal"), ("volume", "volume"), ("issue", "issue"),
           ("page", "pages"), ("DOI", "DOI"))


def _changes(before, after):
    out = []
    for k, label in COMPARE:
        a, b = str(before.get(k) or "").strip(), str(after.get(k) or "").strip()
        if k == "page" and re.match(r"\w+\s*[-–—]", a) and core.fold(re.split("[-–—]", a)[0]) == core.fold(re.split("[-–—]", b)[0]):
            x, y = (core.fold(re.split("[-–—]", t, maxsplit=1)[-1]) for t in (a, b))  # "1351–80" is 1351-1380
            same = x.endswith(y) or y.endswith(x)
        elif k in ("title", "page"):
            same = core.fold(a) == core.fold(b)
        elif k == "container-title":
            same = core.same_journal(a, b)
        else:
            same = core.norm_doi(a) == core.norm_doi(b) if k == "DOI" else core.norm(a) == core.norm(b)
        if b and not same:
            short = lambda t: t if len(t) <= 60 else t[:59].rstrip() + "…"  # noqa: E731
            out.append(f"{label} added" if not a else f"{label} corrected" if k == "title" else
                       f"{label} corrected ({short(a)} → {short(b)})")
    ya, yb = core.year_of(before), core.year_of(after)
    if yb and ya != yb:
        out.append("year added" if not ya else f"year corrected ({ya} → {yb})")
    if len(after.get("author") or []) > len(before.get("author") or []):
        out.append("authors completed")
    return out


def _payload_items(instr, data):
    """The (identifier, citationItem extras) of a citation field, in order."""
    s = instr.strip()
    up = s.upper()
    if "CSL_CITATION" in up:
        m = re.search(r"CSL_CITATION\s+(\{.*\})\s*$", s, re.S)
        try:
            payload = json.loads(m.group(1)) if m else {}
        except ValueError:
            payload = {}
        out = []
        for ci in payload.get("citationItems", []):
            d = ci.get("itemData") or {}
            ident = str((ci.get("uris") or [None])[0] or ci.get("id") or d.get("id") or "")
            extra = {k: ci[k] for k in ("locator", "label", "prefix", "suffix", "suppress-author") if ci.get(k)}
            out.append((ident, extra))
        return out
    if up.startswith("ADDIN EN.CITE"):
        return [(ident, {}) for ident, _ in _endnote_items(data or s)]
    if re.match(r"CITATION\s", s):
        return [("word:" + tag, {}) for tag in re.findall(r"(?:^CITATION|\\m)\s+(\S+)", s)]
    return None


def _set_instr(field, text):
    first = True
    for r in list(field["begin"].itersiblings()):
        if r is field["separate"] or r is field["end"]:
            break
        it = r.find(qn("w:instrText"))
        if it is not None:
            if first:
                it.text = text
                first = False
            else:
                r.getparent().remove(r)
    fc = field["begin"].find(qn("w:fldChar"))
    fd = fc.find(qn("w:fldData")) if fc is not None else None
    if fd is not None:
        fc.remove(fd)


def _field_runs(instr, result_runs):
    from docx.oxml import parse_xml
    from docx.oxml.ns import nsdecls
    from xml.sax.saxutils import escape as xesc
    w = nsdecls("w")
    runs = [parse_xml(f'<w:r {w}><w:fldChar w:fldCharType="begin"/></w:r>'),
            parse_xml(f'<w:r {w}><w:instrText xml:space="preserve">{xesc(instr)}</w:instrText></w:r>'),
            parse_xml(f'<w:r {w}><w:fldChar w:fldCharType="separate"/></w:r>')]
    runs += result_runs or [parse_xml(f'<w:r {w}><w:t>[citation]</w:t></w:r>')]
    runs.append(parse_xml(f'<w:r {w}><w:fldChar w:fldCharType="end"/></w:r>'))
    return runs


def _unwrap_mendeley_cite(body, by_ident, lib_items):
    """Replace Mendeley Cite's content controls with live citation fields (and a bibliography field)."""
    from docx.oxml import parse_xml
    from docx.oxml.ns import nsdecls
    for sdt, kind, payload in content_controls(body):
        parent = sdt.getparent()
        if parent is None:
            continue
        content = sdt.find(qn("w:sdtContent"))
        if kind == "bibliography":
            p = parse_xml(f'<w:p {nsdecls("w")}/>')
            for r in _field_runs("ADDIN Mendeley Bibliography CSL_BIBLIOGRAPHY ", None):
                p.append(r)
            if sdt.getparent().tag == qn("w:p"):  # inline: replace the paragraph holding it
                holder = sdt.getparent()
                holder.addprevious(p)
                holder.getparent().remove(holder)
            else:
                sdt.addprevious(p)
                parent.remove(sdt)
            continue
        group = []
        for ident, _, extra in _payload_csl(payload):
            key = by_ident.get(ident)
            if key and key in lib_items:
                group.append({"id": key, "itemData": dict(lib_items[key]["csl"], id=key), "citrello-key": key, **extra})
        result = [r for r in (content.iter(qn("w:r")) if content is not None else []) if r.find(qn("w:t")) is not None]
        result = [parse_xml(r.xml) for r in result]  # copies
        instr = "ADDIN CSL_CITATION " + json.dumps({"citationItems": group, "properties": {"noteIndex": 0}},
                                                   ensure_ascii=False)
        if parent.tag == qn("w:p"):  # an inline citation: put the field's runs where the control was
            for r in _field_runs(instr, result):
                sdt.addprevious(r)
            parent.remove(sdt)
        else:  # a block control holding a paragraph: unwrap its paragraphs, then fieldify the first one's runs
            paras = list(content) if content is not None else []
            for el in paras:
                sdt.addprevious(el)
            parent.remove(sdt)
            if paras and paras[0].tag == qn("w:p"):
                first = paras[0]
                runs = [r for r in first if r.tag == qn("w:r")]
                for r in runs:
                    first.remove(r)
                for r in _field_runs(instr, [parse_xml(r.xml) for r in runs]):
                    first.append(r)


def _squash(text):
    return re.sub(r"\s+", " ", text or "").strip().lower()


def _same_item(item, key, lib_items):
    """Is this citation item the library reference `key`? By its key, or (typed citations) by DOI or title."""
    if key in (item.get("citrello-key"), item.get("id")):
        return True
    ref, data = (lib_items.get(key) or {}).get("csl") or {}, item.get("itemData") or {}
    if ref.get("DOI") and data.get("DOI"):
        return core.norm_doi(ref["DOI"]) == core.norm_doi(data["DOI"])
    return bool(ref.get("title")) and core.norm(ref["title"]) == core.norm(data.get("title", ""))


def apply_replacements(path, replacements, lib_items):
    """Change citations in a document with live citations (CSL_CITATION fields): each replacement
    {"sentence", "old", "new", "keep"} finds the citation inside that sentence that cites `old` and puts `new` in its
    place (or next to it with keep). Returns how many were applied."""
    document = docx.Document(path)
    body = document.element.body
    fields = [f for f in citeformat.find_fields(body) if "CSL_CITATION" in f["instr"].upper()]
    begins = {id(f["begin"]): f for f in fields}  # the fields list keeps these elements (and their ids) alive
    placed, marks = [], []  # per paragraph: its text (squashed) and where each citation field / text piece starts
    for p in body.iter(qn("w:p")):
        text, at, ts = "", [], []
        for r in p.iter(qn("w:r")):
            if id(r) in begins:
                at.append((begins[id(r)], len(_squash(text))))
            for t in r.iter(qn("w:t")):
                if "@" in (t.text or ""):
                    ts.append((t, len(_squash(text))))
                text += t.text or ""
        if at:
            placed.append((_squash(text), at))
        if ts:
            marks.append((_squash(text), ts))
    done = 0
    for rep in replacements:
        new = lib_items.get(rep.get("new"))
        if not new:
            continue
        sent = _squash(rep.get("sentence", ""))
        probe = sent[:60]
        old_marker = re.compile(r"@" + re.escape(rep.get("old") or "\0") + r"(?![\w:.#$%&+?<>~/-])")
        hit_marker = False
        for ptext, ts in marks:  # [@Key] markers (they become live citations later)
            start = ptext.find(probe) if probe else -1
            if start < 0:
                continue
            for t, off in ts:
                for m in old_marker.finditer(t.text or ""):
                    pos = off + len(_squash(t.text[:m.start()] + "x")) - 1  # where this marker is in the paragraph
                    if start <= pos <= start + len(sent) + 2:
                        new_text = ("@" + rep["old"] + "; @" if rep.get("keep") else "@") + new["key"]
                        t.text = t.text[:m.start()] + new_text + t.text[m.end():]
                        hit_marker = True
                        break
                if hit_marker:
                    break
            if hit_marker:
                break
        if hit_marker:
            done += 1
            continue
        for ptext, at in placed:
            start = ptext.find(probe) if probe else -1
            if start < 0:
                continue
            end = start + len(sent) + 2
            for f, off in at:
                if not start <= off <= end:
                    continue
                payload = json.loads(f["instr"].split("CSL_CITATION", 1)[1].strip() or "{}")
                items = payload.get("citationItems", [])
                hit = next((i for i, it in enumerate(items) if _same_item(it, rep.get("old"), lib_items)), None)
                if hit is None:
                    continue
                item = {"id": new["key"], "itemData": dict(new["csl"], id=new["key"]), "citrello-key": new["key"]}
                if any(_same_item(it, new["key"], lib_items) for it in items):
                    pass  # already cited there
                elif rep.get("keep"):
                    items.insert(hit + 1, item)
                else:
                    items[hit] = item
                if not rep.get("keep") and any(_same_item(it, new["key"], lib_items) for i, it in enumerate(items) if i != hit):
                    items.pop(hit)  # the new one was already there: just drop the old
                payload["citationItems"] = items
                _set_instr(f, "ADDIN CSL_CITATION " + json.dumps(payload, ensure_ascii=False))
                done += 1
                break
            else:
                continue
            break
    document.save(path)
    return done


def fix(path, report, out, style_id=None, project=None, replacements=None):
    """Write a corrected copy of the document: live citations, corrected details, duplicates merged, the
    reference list rebuilt in the chosen style. The references are added to the library (they're what the live
    citations point to). Returns a summary of the changes."""
    import library
    if report["source"] == "pdf":
        raise ValueError("A PDF can't be changed. Fix the Word version of the document instead.")
    refs = [r for r in report["refs"] if r["csl"].get("title")]
    before = {r["number"]: dict(r.get("typed") or {}) for r in refs}
    in_lib = library.add_records(refs, project)
    keys = {n: it["key"] for n, it in in_lib.items()}
    data = library.load()
    work = out + ".tmp.docx"

    if report["source"] == "typed":
        core.convert_document(path, refs, ("bracket", "superscript"), "auto", work)
    else:
        by_ident = {i: keys.get(r["number"]) for r in refs for i in [r.get("manager_id")] + (r.get("other_ids") or [])}
        lib_items = {it["key"]: it for it in data["items"]}
        document = docx.Document(path)
        body = document.element.body
        _unwrap_mendeley_cite(body, by_ident, lib_items)
        for f in citeformat.find_fields(body):
            fc = f["begin"].find(qn("w:fldChar"))
            fd = fc.find(qn("w:fldData")) if fc is not None else None
            raw = ""
            if fd is not None and fd.text:
                try:
                    raw = base64.b64decode(re.sub(r"\s+", "", fd.text) + "==").decode("utf-8", "replace")
                except ValueError:
                    raw = ""
            items = _payload_items(f["instr"], raw)
            up = f["instr"].strip().upper()
            if items is None:
                if re.search(r"ZOTERO_BIBL|CSL_BIBLIOGRAPHY|EN\.REFLIST|^BIBLIOGRAPHY", up):
                    _set_instr(f, "ADDIN Mendeley Bibliography CSL_BIBLIOGRAPHY ")
                continue
            group = []
            for ident, extra in items:
                key = by_ident.get(ident)
                if key and key in lib_items:
                    group.append({"id": key, "itemData": dict(lib_items[key]["csl"], id=key), "citrello-key": key,
                                  **extra})
            if group:
                _set_instr(f, "ADDIN CSL_CITATION " + json.dumps(
                    {"citationItems": group, "properties": {"noteIndex": 0}}, ensure_ascii=False))
        document.save(work)
    replaced = apply_replacements(work, replacements, {it["key"]: it for it in library.load()["items"]}) if replacements else 0
    res = citeformat.update_document(work, out, style_id, add_missing=False)
    try:
        import os
        os.remove(work)
    except OSError:
        pass

    data = library.load()
    final = {it["key"]: it["csl"] for it in data["items"]}
    corrected, merged, seen = [], [], {}
    for r in refs:
        k = keys.get(r["number"])
        if not k:
            continue
        if k in seen:
            merged.append(f"[{r['number']}] merged into [{seen[k]}]")
            continue
        seen[k] = r["number"]
        ch = _changes(before.get(r["number"], {}), final.get(k, {}))
        if ch:
            corrected.append({"number": r["number"], "title": final[k].get("title", ""), "changes": ch})
    cited_keys = set(res["keys"])
    dropped = [r["number"] for r in refs if r.get("cited") is False and keys.get(r["number"]) not in cited_keys]
    still = [{"number": r["number"], "title": r["csl"].get("title", ""),
              "text": "; ".join(c["text"] for c in r.get("checks", []) if c["level"] == "problem")}
             for r in refs if r.get("reliability") == "problem"]
    # what rebuilding can't fix: citations to references that aren't in the list, citations not recognised
    unfixable = [i["text"] for i in report["citation_issues"] if i["level"] == "problem"
                 and not re.search(r"listed more than once|Refresh the bibliography|skips", i["text"])]
    return {"style": res["style"]["title"], "citations": res["citations"], "entries": res["entries"],
            "corrected": corrected, "merged": merged, "dropped_uncited": dropped, "still_problems": still, "replaced": replaced,
            "unfixable": unfixable + [m for m in res["report"] if "not found" in m.lower()]}


# ---------------------------------------------------------------------------
# The sample paper: a short Word document with typical mistakes planted in it, so people can see what the check
# finds before they upload their own work.

SAMPLE_NAME = "Citrello sample paper.docx"
SAMPLE_BODY = [
    ("Decommissioning offshore wind farms", "Title"),
    ("An example paper with mistakes planted in its references, to show what Citrello finds.", None),
    ("Introduction", "Heading 1"),
    ("The first generation of offshore wind farms is reaching the end of its design life, and decommissioning them "
     "sustainably is now an urgent question [1]. Reviews of end-of-life options compare repowering, life extension "
     "and full removal [2].", None),
    ("Cable recovery is often the most expensive part of removal [4], although the costs reported vary widely "
     "between projects [5]. Public trust in the evidence also matters: one widely cited study was later retracted "
     "[3], and claims built on it no longer hold [7].", None),
    ("References", "Heading 1"),
    ("1. Topham, E. and McMillan, D. (2017) Sustainable decommissioning of an offshore wind farm. Renewable Energy, "
     "102, pp. 470-480. doi:10.1016/j.renene.2016.10.066", None),
    ("2. Vetters, J., Thomassen, G. and Van Passel, S. (2023) Sailing through end-of-life challenges: A comprehensive "
     "review for offshore wind. Renewable and Sustainable Energy Reviews, 199, 114486. doi:10.1016/j.rser.2024.114486",
     None),
    ("3. Wakefield, A.J. et al. (1998) Ileal-lymphoid-nodular hyperplasia, non-specific colitis, and pervasive "
     "developmental disorder in children. The Lancet, 351(9103), pp. 637-641. doi:10.1016/S0140-6736(97)11096-0", None),
    ("4. Jensen, P. and Ortiz, L. (2021) Recovery costs of subsea export cables. Renewable Energy, 170, pp. 1-12. "
     "doi:10.1016/j.renene.2099.01.001", None),
    ("5. Topham, E. and McMillan, D. (2017) Sustainable decommissioning of an offshore wind farm. Renewable Energy, "
     "102, pp. 470-480. doi:10.1016/j.renene.2016.10.066", None),
    ("6. Burton, T., Jenkins, N., Sharpe, D. and Bossanyi, E. (2011) Wind Energy Handbook. 2nd edn. Chichester: Wiley.",
     None),
]
SAMPLE_MISTAKES = [  # what was planted, for the tours and the tests
    "[3] is a retracted paper",
    "[4] has a DOI that doesn't exist",
    "[5] is the same paper as [1]",
    "[2] has the wrong year (2023; the publisher says 2024)",
    "[7] is cited but there is no reference 7",
    "[6] is in the list but never cited",
]


def sample_paper():
    """The sample paper as .docx bytes."""
    import io
    d = docx.Document()
    for text, style in SAMPLE_BODY:
        d.add_paragraph(text, style=style) if style else d.add_paragraph(text)
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def is_web_page(r):
    """A web page listed with its link and the day it was opened: that is a complete reference without a date or author."""
    c = r["csl"]
    return c.get("type") == "webpage" and bool(c.get("URL") and c.get("accessed"))
