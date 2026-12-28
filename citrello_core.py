#!/usr/bin/env python3
"""
citrello - turn a Word article with hand-typed numbered citations into a
Mendeley-managed document.

  extract   Read the bibliography of a .docx, resolve every entry to structured
            metadata (Crossref when online, local parser otherwise) and write
            refs.json (editable), refs.ris and refs.bib (import into Mendeley).
  auth      One-time OAuth login to your Mendeley account (official API).
  push      Add the references in refs.json to your Mendeley library and store
            each document's Mendeley ID back in refs.json.
  convert   Replace typed citations ([1], [2-4], [1, 3], superscript 1,2 ...)
            with Mendeley citation fields and turn the reference list into a
            Mendeley bibliography field.
  all       extract + convert in one go (add --push to also push).

Requires: python-docx  (pip install python-docx)
"""
import argparse
import base64
import copy
import datetime
import difflib
import html
import http.server
import io
import json
import os
import re
import secrets
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import uuid
import webbrowser

try:
    import docx
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
except ImportError:  # pragma: no cover
    sys.exit("python-docx is required:  pip install python-docx")


class _Nowhere(str):
    """Where a link inside a Word file points when there's nothing there (Word itself writes "NULL")."""


def _read_past_broken_links():
    """Word opens a file with a link to a part it doesn't have (a lost picture, say); python-docx stops at it. Here such
    a link is stepped over when reading, and written back as it was when saving."""
    from docx.opc import pkgreader, rel
    from docx.opc.constants import RELATIONSHIP_TARGET_MODE as mode
    from docx.opc.oxml import CT_Relationships
    if getattr(pkgreader.PackageReader, "_citrello", False):
        return
    read = pkgreader.PackageReader._srels_for

    def srels_for(phys_reader, source_uri):
        srels = read(phys_reader, source_uri)
        for r in srels:
            if r.is_external:
                continue
            try:
                there = not r.target_ref.startswith("#") and _has_part(phys_reader, r.target_partname)
            except ValueError:
                there = False
            if not there:
                r._target_mode, r._target_ref = mode.EXTERNAL, _Nowhere(r.target_ref)
        return srels

    def xml(self):
        out = CT_Relationships.new()
        for r in self.values():
            out.add_rel(r.rId, r.reltype, r.target_ref, r.is_external and not isinstance(r.target_ref, _Nowhere))
        return out.xml

    pkgreader.PackageReader._srels_for = staticmethod(srels_for)
    pkgreader.PackageReader._citrello = True
    rel.Relationships.xml = property(xml)


def _has_part(phys_reader, partname):
    z = getattr(phys_reader, "_zipf", None)
    if z is None:  # an unpacked folder
        return True
    try:
        z.getinfo(partname.membername)
        return True
    except KeyError:
        return False


_read_past_broken_links()


# The Mac app's bundled Python has no system certificates: use certifi's for HTTPS (Crossref, doi.org...).
if sys.platform == "darwin" and getattr(sys, "frozen", False) and not os.environ.get("SSL_CERT_FILE"):
    try:
        import certifi
        os.environ["SSL_CERT_FILE"] = certifi.where()
    except ImportError:
        pass

VERSION = "1.0.3"  # the one place the version is set

USER_AGENT = "Citrello/" + VERSION + " (https://citrello.app; mailto:{email})"
CSL_KEEP = {"type", "title", "author", "editor", "container-title", "issued", "volume",
            "issue", "page", "DOI", "URL", "publisher", "publisher-place", "ISSN",
            "ISBN", "edition", "collection-title", "number", "genre", "container-title-short", "accessed"}

# --------------------------------------------------------------------------
# Locating the bibliography
# --------------------------------------------------------------------------

HEADING_NUM = r"(?:(?:chapter|section)\s+)?(?:\d+(?:\.\d+)*|[ivx]+)?\s*[.):\-–—]?\s*"
BIB_WORDS = (r"references?(?:\s+(?:cited|list|and\s+notes|and\s+further\s+reading))?|(?:cited|main|list\s+of)\s+references?|references?\s*/\s*bibliography|"
             r"(?:selected\s+|full\s+)?bibliography|(?:literature|works)(?:\s+cited)|cited\s+literature|reference\s+list|literature|sources|"
             r"r[ée]f[ée]rences?(?:\s+bibliographiques)?|bibliographie|literatur(?:verzeichnis|liste)?|quellen(?:verzeichnis)?|"
             r"referencias(?:\s+bibliogr[áa]ficas)?|bibliograf[íi]a|refer[êe]ncias(?:\s+bibliogr[áa]ficas)?|bibliografia|"
             r"riferimenti(?:\s+bibliografici)?|literatuur(?:lijst)?|referenties|referenser|litteratur(?:lista|liste)?|referanser|referencer|"
             r"l[äa]hteet|viitteet|literatura|bibliogr[aá]fie|kaynak[çc]a|kaynaklar|irodalom(?:jegyz[ée]k)?|bibliografie|daftar\s+pustaka|"
             r"список\s+(?:использованн\w+\s+)?(?:литературы|источников)|литература|библиография|список\s+використаних\s+джерел|література|"
             r"βιβλιογραφ[ίι]α|αναφορ[έε]ς|参考文献|參考文獻|引用文献|참고\s*문헌|المراجع|المصادر|مراجع|منابع|فهرست\s+منابع")
BIB_HEADING_RE = re.compile(rf"^\s*{HEADING_NUM}(?:{BIB_WORDS})\s*[:.]?\s*$", re.I)
# what comes after a reference list: the next section, or the tables and figures many journals want there
AFTER_LIST_RE = re.compile(rf"^\s*{HEADING_NUM}(?:appendi(?:x|ces)|annex(?:es)?|acknowledge?ments?|supplementa\w+|supporting information|"
                           r"authors?['’]?\s+contributions?|author information|declarations?|conflicts? of interest|competing interests?|"
                           r"data availability|funding|biograph(?:y|ies)|about the authors?|figure (?:legends|captions)|tables?|figures?|"
                           r"anhang|annexes|anexos?|ap[êée]ndices?)\b(?=.{0,60}$)", re.I)
CAPTION_RE = re.compile(r"^\s*(?:(?:supplementary|extended data|appendix)\s+)?(?:table|figure|fig\.|scheme|box|appendix|tabelle|abbildung|tableau|tabla|figura)\s+"
                        r"(?:[A-Z]\.?)?\d{0,2}[a-z]?\s*(?:[.:|–—\-]|$|\s[A-Z])", re.I)
NUM_PREFIX_RE = re.compile(r"^\s*(?:\[(\d+)\]|\((\d+)\)|(\d+)[\.\)](?!\d))\s*")


def is_heading(p):
    style = (p.style.name or "").lower() if p.style is not None else ""
    return style.startswith("heading") or style == "title"


def has_numbering(p):
    ppr = p._p.pPr
    return ppr is not None and ppr.numPr is not None


def body_paragraphs(document):
    """Every paragraph of the main text in order, including those inside content controls (Mendeley Cite and
    Word's own bibliography keep the reference list in one) - python-docx's document.paragraphs skips them."""
    from docx.text.paragraph import Paragraph
    out = []
    for p in document.element.body.iter(qn("w:p")):
        anc = p.getparent()
        skip = False
        while anc is not None:  # a text box's fallback copy would count twice
            if anc.tag.endswith("}Fallback") or anc.tag == qn("w:txbxContent"):
                skip = True
                break
            anc = anc.getparent()
        if not skip:
            out.append(Paragraph(p, document._body))
    return out


NOT_READ = {qn("w:del"), qn("w:moveFrom"), "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback", qn("w:txbxContent")}


def text_of(p_el):
    """A paragraph's text as it reads now: text put in with tracked changes counts, text taken out doesn't (python-docx's
    paragraph.text leaves out the first and what is in content controls)."""
    out = []

    def walk(el):
        for ch in el:
            if ch.tag in NOT_READ or ch.tag in (qn("w:pPr"), qn("w:rPr"), qn("w:sdtPr")):
                continue
            if ch.tag == qn("w:t"):
                out.append(ch.text or "")
            elif ch.tag in (qn("w:tab"), qn("w:br"), qn("w:cr")):
                out.append(" ")
            elif ch.tag == qn("w:noBreakHyphen"):
                out.append("-")
            elif isinstance(ch.tag, str):
                walk(ch)
    walk(p_el)
    return "".join(out)


def accept_changes(root):
    """Leave the text as it reads with every tracked change accepted, and take away wrappers that only mark it (smart
    tags, plain content controls inside a line): for reading a document, never for saving it."""
    for el in list(root.iter(qn("w:del"), qn("w:moveFrom"))):
        if el.getparent() is not None and el.getparent().tag not in (qn("w:rPr"), qn("w:trPr")):
            el.getparent().remove(el)
    for el in list(root.iter(qn("w:ins"), qn("w:moveTo"), qn("w:smartTag"), qn("w:sdt"))):
        parent, kids = el.getparent(), list(el)
        if parent is None or parent.tag in (qn("w:rPr"), qn("w:trPr")):
            continue
        if el.tag == qn("w:sdt"):
            tag, content = el.find(qn("w:sdtPr") + "/" + qn("w:tag")), el.find(qn("w:sdtContent"))
            if content is None or parent.tag not in (qn("w:p"), qn("w:hyperlink")) or re.search("citation|bibliography", tag.get(qn("w:val")) or "" if tag is not None else "", re.I):
                continue
            kids = list(content)
        for k in kids:
            if k.tag != qn("w:smartTagPr"):
                el.addprevious(k)
        parent.remove(el)


def note_roots(document):
    """The footnotes' and endnotes' XML: citations are there too."""
    from docx.oxml import parse_xml
    out = []
    for rel in document.part.rels.values():
        if not rel.is_external and rel.reltype.endswith(("/footnotes", "/endnotes")):
            try:
                out.append(parse_xml(rel.target_part.blob))
            except Exception:  # damaged notes never stop a check
                continue
    return out


class Entry(tuple):
    """(number, paragraph, text) of one reference; `last` is its last paragraph (its DOI may be in one of its own)."""
    last = None


_CONT_RE = re.compile(r"^\s*(?:https?:|www\.|doi\b|10\.\d{4,9}/|available\b|retrieved\b|accessed\b|\[?online|url\b|pmid|isbn|in:?\s|vol\.?\s|pp\.?\s|[a-zà-ÿ(,;&]|\d+\s*[(:,\-–])", re.I)
_CONT_CASE = re.compile(r"^\s*[a-zà-ÿ]")
_REFLIKE = re.compile(r"\b(?:1[5-9]|20)\d{2}[a-z]?\b|\b10\.\d{4,9}/|https?://|\bn\.\s?d\.|in press|forthcoming|arxiv", re.I)


def _list_after(paras, start):
    """The references below the heading paras[start] -> [Entry]"""
    entries, seq, typed = [], 0, False
    rest = [(p, re.sub(r"\s+", " ", text_of(p._p)).strip()) for p in paras[start + 1:]]
    rest = [(p, t) for p, t in rest if t]

    def add(num, p, text):
        e = Entry((num, p, text))
        e.last = p
        entries.append(e)

    for i, (p, text) in enumerate(rest):
        m = NUM_PREFIX_RE.match(text)
        num = int(next(g for g in m.groups() if g)) if m else None
        if m and (num > 1500 or (entries and typed and num < 1000 and abs(num - seq) > 200)):
            m = num = None  # "2019. Journal of ...": a year or a volume, not the number of a reference
        if (is_heading(p) and not m) or CAPTION_RE.match(text) or (AFTER_LIST_RE.match(text) and not m) or (BIB_HEADING_RE.match(text) and not m):
            break
        if m:
            typed = typed or not entries
            text = text[m.end():].strip()
            if not text:
                continue
            seq = num
            add(num, p, text)
            continue
        auto = has_numbering(p)
        if entries and not auto:
            prev = entries[-1]
            goes_on = _CONT_CASE.match(text) or (_CONT_RE.match(text) and (typed or has_numbering(prev[1]) or re.match(r"\s*(?:https?:|www\.|doi\b|10\.\d|available|retrieved|accessed)", text, re.I)))
            if goes_on and not (_CONT_CASE.match(text) and re.search(r"\((?:1[5-9]|20)\d\d[a-z]?\)", text) and _REFLIKE.search(prev[2])) and not re.match(r"\s*(?:van|von|de|der|den|di|da|du|la|le|el|al|ten|ter|bin|ibn|d['’])\b", text):  # "de Vries, J. (2020)" starts one
                e = Entry((prev[0], prev[1], f"{prev[2]} {text}"))
                e.last = p
                entries[-1] = e
                continue
            if not _REFLIKE.search(text):
                more = [t for _, t in rest[i + 1:i + 3]]
                if len(text) < 40:  # "Books", "B": a heading inside the list, or its end
                    if any(_REFLIKE.search(t) and len(t) > 30 for t in more):
                        if not re.search(r"[.,]\s", text):
                            continue
                    else:
                        break
                elif not any(_REFLIKE.search(t) for t in more) and (len(text) > 300 or len(more) == 2):
                    break  # the text goes on after the list, with no heading of its own
            elif len(text) > 900 and len(re.findall(r"[a-z]{3,}\. [A-Z]", text)) > 5:
                break
        elif not entries and len(text) < 40 and not _REFLIKE.search(text):
            continue
        seq += 1
        add(seq, p, text)
    return entries


def find_bibliographies(document):
    """[(heading paragraph, [Entry])] for every reference list of the document (a thesis can have one per chapter)."""
    paras, out = body_paragraphs(document), []
    for i, p in enumerate(paras):
        if len(p._p.xpath(".//w:t")) < 40 and BIB_HEADING_RE.match(text_of(p._p)):
            entries = _list_after(paras, i)
            if entries:
                out.append((p, entries, sum(1 for e in entries if _REFLIKE.search(e[2])) * 2 >= len(entries)))
    return [(h, e) for h, e, good in out if good] or [(h, e) for h, e, _ in out]


def find_bibliography(document):
    """Return (heading_paragraph, [(number, paragraph, text), ...])."""
    lists = find_bibliographies(document)
    if lists:
        return lists[-1]
    if any(BIB_HEADING_RE.match(text_of(p._p)) for p in body_paragraphs(document)):
        raise SystemExit("Found the references heading but no entries below it.")
    raise SystemExit("Could not find a 'References' / 'Bibliography' heading.")


# --------------------------------------------------------------------------
# Parsing a reference string (offline fallback)
# --------------------------------------------------------------------------

# ("...020<0130:DNF>2.0.CO;2": older journals' DOIs have < and > in them)
DOI_RE = re.compile(r"(?<![\d.])(10\.\d{4,9}/(?:[^\s\"<>]+<[\w:.\-]+>[\w.;\-]+|[^\s\"<>\u2329\u232a\u3008-\u3011\u201c\u201d]+))", re.I)
URL_RE = re.compile(r"https?://\S+")
YEAR_RE = re.compile(r"\b(1[6-9]\d{2}|20\d{2})[a-z]?\b")
INITIAL_RE = re.compile(r"^(?:[A-ZÀ-ÖØ-ÞĀ-Ž]\.?-?){1,4}$|^[A-Z][a-z]?\.$")


def _clean(s):
    return re.sub(r"\s+", " ", s or "").strip(" .,;:")


def parse_name(raw):
    raw = _clean(raw)
    raw = re.sub(r"^(and|&)\s+", "", raw)
    if not raw or raw.lower() in ("et al", "et al."):
        return None
    if "," in raw:  # "Smith, J. A."
        fam, giv = raw.split(",", 1)
        return {"family": _clean(fam), "given": _clean(giv)}
    toks = raw.split()
    if len(toks) == 1:
        glued = re.fullmatch(r"((?:[A-Z]\.-?)+)([^\W\d_][\w'’\-]+)", raw)  # "J.Smith"
        return {"family": glued.group(2), "given": glued.group(1)} if glued else {"family": toks[0], "given": ""}
    if INITIAL_RE.match(toks[0]):  # "J. A. Smith"
        i = 0
        while i < len(toks) - 1 and INITIAL_RE.match(toks[i]):
            i += 1
        return {"family": " ".join(toks[i:]), "given": " ".join(toks[:i])}
    end = len(toks)
    while end > 1 and (re.fullmatch(r"(?:[^\W\d_]\.?-?){1,4}", toks[end - 1]) and toks[end - 1].isupper() or toks[end - 1].rstrip(".") in ("Jr", "Sr")):
        end -= 1
    if end < len(toks):  # Vancouver "Smith JA", "Micklitz H-W", "Kashanina T. V."
        return {"family": " ".join(toks[:end]), "given": " ".join(toks[end:])}
    return {"family": toks[-1], "given": " ".join(toks[:-1])}


_INITIALS_AFTER = re.compile(r"[^\W\d_][\w'’\- ]*?[^\W_]\s+[A-Z](?:[A-Z\-]{0,3}|\.(?:\s?-?[A-Z]\.?){0,3})(?:\s+(?:Jr|Sr)\.?)?")


def parse_authors(seg, style):
    seg = re.sub(r"\bet\.? al\b\.?|\band others\b", "", re.sub(r"\s+", " ", seg))
    seg = re.sub(r"[\s,(]*\b(?:eds?|editors?|hrsg)\b\.?\)?\s*$", "", seg.strip(" ,;:"), flags=re.I)
    parts = [x.strip(" .,") + ("." if x.strip(" ,").endswith(".") else "") for x in re.split(r"[,;]\s*(?:and\s+|&\s*)?|\s+and\s+|\s*&\s*", seg) if x.strip(" .,")]
    if parts and all(_INITIALS_AFTER.fullmatch(x) for x in parts):  # "Shorten C, Khoshgoftaar TM": every part a whole name
        return [n for n in (parse_name(x) for x in parts) if n]
    full = re.match(r"^([A-Z][^\s,.]+(?: [A-Z][^\s,.]+)?),\s+([A-Z][^\W\d_]+(?: [A-Z][^\W\d_]*\.?| (?:von|van|de|der|den|di|da|la|le|du))*)(?:,\s*(?:and\s+|&\s*)?|\s+and\s+|\s*&\s*|\s*$)", seg)
    if style != "apa" and full and (" " not in full.group(2).split(".")[0].strip() or not seg[full.end():].strip()) and not re.search(r"\b[A-Z]\.", full.group(1)) \
            and (not seg[full.end():].strip() or " " in re.split(r",|\band\b|&", seg[full.end():].strip())[0].strip()):
        rest = parse_authors(seg[full.end():], "ieee") if seg[full.end():].strip() else []  # "Siemer, Michael, and Ann Lee" (Chicago, MLA)
        return [{"family": full.group(1), "given": _clean(full.group(2))}] + rest
    whole = _clean(seg)
    if re.match(r"(Institute|International|National|Ministry|Department|European|World|Association|Society|Organi[sz]ation) "
                r"(?!.*(,|\b[A-Z]\.))", whole):  # "Institute of Electrical and Electronics Engineers": one name, not two people
        return [{"literal": whole, "family": ""}]
    if style == "apa":  # Harvard/APA: "Smith, J.A., Lee, K. and Liv Stranddorf"
        toks = [x.strip() for x in re.split(r",|;|\s+and\s+|\s*&\s*", seg) if x.strip(" .")]
        # "J.", "D.-C.", "A. M.", "D. K.", "M.Jr.", "JA" - but not short surnames like "Hu" or "Li"
        initials = re.compile(r"(?:[A-Z][a-z]?\.\s*-?\s*)+(?:[A-Z]\.?)?(?:\s*(?:Jr|Sr)\.?)?|[A-Z]{1,3}")
        if not any(initials.fullmatch(x) for x in toks):
            seg = _clean(seg)  # no initials at all: an organisation or a single full name
            if len(seg.split()) <= 3 and not re.search(r",|&|\band\b", seg):
                return [n for n in [parse_name(seg)] if n]  # nothing left (only "et al."): no author
            return [{"literal": seg, "family": ""}] if seg else []
        names, i = [], 0
        while i < len(toks):
            if i + 1 < len(toks) and initials.fullmatch(toks[i + 1]) and not initials.fullmatch(toks[i]):
                names.append({"family": _clean(toks[i]), "given": _clean(toks[i + 1])})
                i += 2
            else:
                names.append(parse_name(toks[i]))
                i += 1
    else:
        parts = re.split(r",\s*(?:and\s+|&\s*)?|\s+and\s+|\s*&\s*|;\s*", seg)
        names = [parse_name(p) for p in parts]
    return [n for n in names if n and (n.get("family") or n.get("literal"))]


def _year_in(t):
    """The year of publication in a reference: not a page ("12:1705-9"), an article number or an arXiv number."""
    now = datetime.date.today().year + 2
    found = [m for m in re.finditer(r"(?<![\w.:/\-\u2013])((?:1[6-9]|20)\d{2})[a-z]?(?![\w/\-\u2013]|\.\d|:\d+\s*\()", t) if int(m.group(1)) <= now]
    found = [m for m in found if not re.search(r"\b(?:pp?|pages?|no|vol|art(?:icle)?|№)\.?\s*$", t[:m.start()], re.I)] or found
    if not found:
        loose = [int(y) for y in re.findall(r"(?<!\d)((?:1[89]|20)\d{2})(?=[;:,)]|\b)", t) if int(y) <= now]
        return loose[0] if loose else None
    best = next((m for m in found if t[m.start() - 1:m.start()] in "([" and t[m.start() - 1:m.start()]), None) \
        or next((m for m in found if re.match(r"\s*;\s*\d", t[m.end():])), None) or found[-1]
    return int(best.group(1))


def parse_reference(text):
    item = {"type": "article-journal"}
    text = re.sub(r"[\u2010\u2011]", "-", re.sub(r"[\u200b-\u200f\u00ad\ufeff]", "", re.sub(r"\s+", " ", text or "")))
    t = re.sub(r"^(?:\[\d{1,4}\]|\(\d{1,4}\)\.?|\d{1,3}[.)])\s+", "", text.strip())  # "[29] R. Winston, ...": its number in the list
    t = re.sub(r"\s*\[(?:J|C|M|D|R|S|N|P|J/OL|EB/OL|C/OL)\](?=[.,\s]|$)", "", t)  # the kind of work, in Chinese lists
    m = DOI_RE.search(t)
    if m:
        item["DOI"] = clean_doi(m.group(1))
        t = (t[:m.start()] + t[m.end():])
    t = re.sub(r"\b(doi|DOI)\s*:?\s*$", "", t.strip())
    m = URL_RE.search(t)
    if m:
        item["URL"] = m.group(0).rstrip(".,;)")
        t = t[:m.start()] + t[m.end():]
    t = re.sub(r"\[\s*(?:online|accessed[^\]]*|viewed[^\]]*|cited[^\]]*)\]\.?", " ", t, flags=re.I)
    t = re.sub(r"[(\[]\s*(?:last\s+)?(?:accessed|visited|viewed|retrieved|date of access|дата обращения)[^)\]]*[)\]]\.?", " ", t, flags=re.I)
    t = re.sub(r"\b(Available (at|from)|Retrieved from|\[Online\]\.?|(?:Last )?[Aa]ccessed[^.]*)\s*:?", "", t)
    t = _clean(t)

    vip = None
    m = re.search(r"vol\.\s*(\w+)(?:,\s*no\.\s*(\w+))?(?:,\s*pp?\.\s*([\w–\-]+))?", t)
    if m:
        vip = m.groups()
    else:
        m = re.search(r"(\d+)\s*\(([\w\-–/ ]+)\)\s*[:,]\s*([A-Za-z]?\d+(?:\s*[–\-]\s*[A-Za-z]?\d+)?)", t) \
            or re.search(r";\s*(\d+)\s*:\s*([A-Za-z]?\d+(?:[–\-][A-Za-z]?\d+)?)", t) \
            or re.search(r",\s*(\d+),\s*(?:pp?\.\s*)?([A-Za-z]?\d+\s*[–\-]\s*[A-Za-z]?\d+)", t)
        if m:
            g = m.groups()
            vip = (g[0], g[1], g[2]) if len(g) == 3 else (g[0], None, g[1])
    if not vip:
        m = re.search(r"[,\]]\s*(\d{1,4})\s*\((\d[\w\-–/]*)\)\s*[,.]?\s*$", t)
        if m:
            vip = (m.group(1), m.group(2), None)
    if vip:
        if vip[0]:
            item["volume"] = vip[0]
        if vip[1]:
            item["issue"] = vip[1].strip()
        if vip[2]:
            item["page"] = vip[2].replace("–", "-").replace(" ", "")

    guess = _year_in(t)
    q = re.search(r"[\"“‘](.+?)[,.]?[\"”’](?=[\s,.(]|$)", t)
    apa = re.match(r"^([^\d\"“‘]+?)\s*\(((?:1[6-9]|20)\d{2}|n\.\s?d\.?)[a-z]?(?:,[^)]*)?\)\.?\s*(.+)$", t)
    law = re.match(r"^([A-Z][\w ,'’&()-]*?\b(?:Act|Regulations?|Directive|Order)\s+((?:1[6-9]|20)\d{2}))\b", t)
    # "Marmot M. and Allen J., Health Equity, International Journal of Health Services. (2020) 50, no. 3, 309-315" (Hindawi, Wiley)
    hin = re.match(r"^((?:[^\W\d_][\w'’\- ]*?\s(?:[A-Z]\.[ \-]?){1,3}(?:,\s*(?:and\s+)?|\s*,?\s+and\s+|\s*&\s*))+)([^\W\d_][^()]{15,}?),\s([^,()]+?)\.?\s*"
                   r"\(((?:1[6-9]|20)\d{2})\)\s*(\d+)?", t)
    if hin and not q:
        item["author"], item["title"], item["container-title"] = parse_authors(hin.group(1), "vancouver"), _clean(hin.group(2)), _clean(hin.group(3))
        item["issued"] = {"date-parts": [[int(hin.group(4))]]}
        if hin.group(5):
            item["volume"] = hin.group(5)
        return {k: v for k, v in item.items() if v}
    if law and not apa:  # legislation: "Energy Act 2004, c. 20, Part 2"
        item.update(type="legislation", title=_clean(law.group(1)),
                    issued={"date-parts": [[int(law.group(2))]]})
        rest = _clean(t[law.end():])
        if rest:
            item["number"] = rest[:80]
        return item
    if apa:  # Harvard/APA: Authors (Year). Title. Journal, vol(issue), pages.  |  ... (Year) 'Title', Journal
        item["author"] = parse_authors(apa.group(1), "apa")
        if apa.group(2)[0].isdigit():
            item["issued"] = {"date-parts": [[int(apa.group(2))]]}
        rest = apa.group(3)
        qt = re.match(r"^[\"“‘](.+?)[,.]?[\"”’](?=[\s,.(]|$)\s*,?\s*(.*)$", rest)
        if qt:
            item["title"] = _clean(qt.group(1))
            cont = re.split(r",\s*(?:\[online\]\s*)?\d|\.\s|\bAvailable\b", qt.group(2), maxsplit=1)[0]
        else:
            parts = re.split(r"(?<=[a-z0-9\)\]?!])\.\s+", rest, maxsplit=1)
            item["title"] = _clean(parts[0])
            cont = re.split(r",\s*(?:\[online\]\s*)?\d|\.\s|\bAvailable\b", parts[1], maxsplit=1)[0] if len(parts) > 1 else ""
        cont = _clean(re.sub(r"\[online\]", "", cont))
        if cont:
            item["container-title"] = cont
    elif q:  # IEEE / ACS style: authors, "Title," Journal, ...   (or a reference that starts with its title)
        before = re.sub(r"[\s.,(]*\b(?:1[6-9]|20)\d{2}[a-z]?\b[).,:\s]*$", "", t[:q.start()])  # Chicago: Smith, Ann. 2015. "Title."
        item["author"] = parse_authors(before, "ieee") if not re.search(r"\d", before) and len(before) < 400 else []
        item["title"] = _clean(q.group(1))
        rest = t[q.end():]
        rest = re.sub(r"^[\s,]*in\s+", "", rest)
        ty = re.match(r"^[\s,]*\(((?:1[6-9]|20)\d{2})[a-z]?\)\s*", rest)  # 'Title' (2025) Journal, ...
        if ty:
            item["issued"] = {"date-parts": [[int(ty.group(1))]]}
            rest = rest[ty.end():]
        # Optica/AIP style: Journal 13, 5721 (2020)  |  Journal (2017)
        op = re.match(r"^\s*(.+?)(?:\s+(\d+[A-Za-z]?)(?:,\s*([A-Za-z]?\d+(?:\s*[–\-]\s*[A-Za-z]?\d+)?))?)?"
                      r"\s*\([^)]*?((?:1[6-9]|20)\d{2})\)", rest.strip(" ,"))
        if op:
            cont = op.group(1)
            if op.group(2):
                item["volume"] = op.group(2)
            if op.group(3):
                item["page"] = op.group(3).replace("–", "-").replace(" ", "")
            tr = re.match(r"^(.+?)\s+Tech(?:nical)?\.?\s+Rep(?:ort)?\.?$", _clean(cont))
            if tr:
                item["type"], item["publisher"] = "report", tr.group(1)
                if item.pop("volume", None):
                    item["number"] = op.group(2)
                cont = ""
        else:
            cont = re.split(r",|\bvol\.", rest.strip(" ,"), maxsplit=1)[0]
        if _clean(cont):  # keep the final "." of abbreviated journal names
            item["container-title"] = re.sub(r"\s+", " ", cont).strip(" ,;:")
    elif re.match(r"^(.+?),\s+([^,]+?)\s*\(([^()]+),\s*((?:1[6-9]|20)\d{2})\)", t):
        bk = re.match(r"^(.+?),\s+([^,]+?)\s*\(([^()]+),\s*((?:1[6-9]|20)\d{2})\)", t)
        item.update(type="book", title=_clean(bk.group(2)), publisher=_clean(bk.group(3)),
                    issued={"date-parts": [[int(bk.group(4))]]})
        item["author"] = parse_authors(bk.group(1), "ieee")
    else:  # Vancouver: Authors. Title. Journal. Year;Vol(Issue):Pages.
        parts = re.split(r"(?<=[\w\)\]?!])\.\s+", t)
        while len(parts) > 2 and (re.fullmatch(r"(?:[^\W\d_]\.?-?){1,2}", parts[1]) or re.match(r"(?:[^\W\d_]{1,2}\.?,|&|and\b|et al\b)", parts[1])
                                  or re.fullmatch(r".*(?:,|&|\band) (?:[^\W\d_]\.?-?){1,2}", parts[0]) and _INITIALS_AFTER.match(parts[1] + ".")):
            parts[:2] = [parts[0] + ". " + parts[1]]  # still the authors: "Kashanina T. V. Title", "Shirai, Y. & Miyasaka, T. Title"
        if len(parts) >= 2:
            alone = re.fullmatch(r"\(?((?:1[6-9]|20)\d{2})[a-z]?\)?", parts[1].strip())
            if alone and len(parts) >= 3:  # Smith, Ann. 2015. Title. Publisher
                guess = int(alone.group(1))
                del parts[1]
            seg = parts[0]
            tail = re.match(r"^(.*?)[\s,(]+((?:1[6-9]|20)\d{2})[a-z]?\)?$", seg)  # Smith, A., Lee, B., 2018. Title. (Elsevier)
            if tail and re.search(r"[^\W\d_]", tail.group(1)):
                seg, guess = tail.group(1), int(tail.group(2))
            if "," not in seg and not re.search(r"\b[A-Z]{1,3}\b", seg) and len(seg.split()) > 1:
                item["author"] = [{"literal": _clean(seg)}]  # organisation as author
            else:
                item["author"] = parse_authors(seg, "apa" if re.search(r"[^\W\d_]{2,},\s*[A-Z]\.?(?=$|[\s,&.-])", seg) else "vancouver")
            title, *rest = re.split(r"\s+//\s+|(?<=[?!])\s+(?=[^\W\d_a-z])", parts[1], maxsplit=1)
            names = item["author"]  # "Khan H.A.; Sobki S.H.; Title. Journal": the last of them is the title
            if len(names) > 2 and seg.count(";") >= len(names) - 1 and len(seg.rsplit(";", 1)[1].split()) >= 4:
                item["author"], (title, *rest) = parse_authors(seg.rsplit(";", 1)[0], "vancouver"), (seg.rsplit(";", 1)[1], parts[1])
            item["title"] = _clean(title)
            parts[2:2] = rest
            if len(parts) >= 3:
                while len(parts) > 3 and len(parts[2].rsplit(". ", 1)[-1]) <= 5 and not re.search(r"\d", parts[2]):
                    parts[2:4] = [parts[2] + ". " + parts[3]]  # "J. Am. Chem. Soc."
                cont = re.split(r"[;,]?\s*\(?(?:1[6-9]|20)\d{2}|\s\d", parts[2].strip(" —–-"))[0]
                pub = re.match(r"^([^:]{2,40}):\s*(.+)$", _clean(cont))
                if pub and "volume" not in item:
                    item["publisher-place"], item["publisher"] = pub.group(1), pub.group(2)
                    item["type"] = "book"
                else:
                    item["container-title"] = _clean(cont)
        else:
            item["title"] = t

    if "issued" not in item and not (apa and not apa.group(2)[0].isdigit()):  # keep "n.d." undated
        if guess:
            item["issued"] = {"date-parts": [[guess]]}
    lowered = text.lower()
    if item.get("type") in ("report", "book"):
        pass
    elif re.search(r"\b(proc\.(?!\s*natl)|proceedings\b(?! of the national)|conference\b|symposium\b|workshop\b)", lowered):
        item["type"] = "paper-conference"
    elif re.search(r"\b(thesis|dissertation)\b", lowered):
        item["type"] = "thesis"
    elif item.get("type") == "book" or (re.search(r"\b(eds?\.|edition\b|press\b|publisher\b)", lowered)
                                        and "container-title" not in item):
        item["type"] = "book"
    elif "volume" not in item and "DOI" not in item and "container-title" not in item and (
            "URL" in item or re.search(r"\[online\]|\baccessed\b", lowered)):
        item["type"] = "webpage"
    return {k: v for k, v in item.items() if v}


# --------------------------------------------------------------------------
# Crossref enrichment
# --------------------------------------------------------------------------

CONTACT = "hello@citrello.app"


def polite_crossref(url, headers=None):
    """Crossref answers requests that name a contact from its faster "polite" pool. The User-Agent says who we are, but
    browsers (the web app) don't send it, so the contact also goes in the address: the user's email when they gave one
    for lookups, otherwise Citrello's."""
    if not url.startswith(CROSSREF) or "mailto=" in url:
        return url
    m = re.search(r"mailto:([^\s;)]+)", (headers or {}).get("User-Agent", ""))
    who = m.group(1) if m and not m.group(1).endswith("@example.com") else CONTACT
    return url + ("&" if "?" in url else "?") + "mailto=" + urllib.parse.quote(who, safe="@")


def http_json(url, headers=None, data=None, method=None, timeout=30):
    headers = dict(headers or {})
    url = polite_crossref(url, headers)
    # some API firewalls (Mendeley's included) reject Python's default User-Agent
    headers.setdefault("User-Agent", "citrello/1.0 (reference converter)")
    headers.setdefault("Accept", "application/json")
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    tries = 4  # Crossref now often answers "too many requests"; a few patient retries get through
    for attempt in range(1, tries + 1):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                body = r.read()
                # in the web app (pyodide-http), a 404 or 500 comes back as an ordinary answer: make it the same
                # error as in Python ("not found" must stay different from a broken answer)
                status = getattr(r, "status", None) or (r.getcode() if hasattr(r, "getcode") else None) or 200
                if status >= 400:
                    raise urllib.error.HTTPError(url, status, f"HTTP {status}", r.headers, io.BytesIO(body))
                return json.loads(body) if body else None, r.headers
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < tries:  # "too many requests": wait as asked (a little), then again
                try:
                    wait = min(float(e.headers.get("Retry-After") or 2 * attempt), 10)
                except (TypeError, ValueError, AttributeError):
                    wait = 2
                time.sleep(wait)
                continue
            raise  # the server answered (404...): not a connection problem
        except Exception as e:
            # a dropped connection or a timeout, or in the web app a browser "NetworkError": try again, then report
            # it as "no connection" (callers tell that apart from "not found"). In the browser, Crossref's "too many
            # requests" answer lacks the header browsers need, so it shows up here as a NetworkError: retry those
            # a few times, waiting longer each time; other failures get one more try.
            browser = "NetworkError" in str(e) or e.__class__.__name__ == "JsException"
            refused = isinstance(e, urllib.error.URLError) and isinstance(getattr(e, "reason", None), ConnectionRefusedError)
            if (attempt < tries if browser else attempt == 1) and (browser or isinstance(e, TimeoutError) or
                                 (isinstance(e, (urllib.error.URLError, OSError)) and not refused)):
                time.sleep(1.5 * attempt)
                continue
            if browser:
                raise urllib.error.URLError(str(e)) from e
            raise


# letters that don't come apart into a plain letter and an accent
LATIN = str.maketrans({"ø": "o", "Ø": "O", "æ": "ae", "Æ": "Ae", "œ": "oe", "Œ": "Oe", "ß": "ss", "ł": "l", "Ł": "L",
                       "đ": "d", "Đ": "D", "ð": "d", "Ð": "D", "þ": "th", "Þ": "Th", "ı": "i"})
_APOSTROPHES = re.compile("['\u2018\u2019\u02bc\u02b9\u2032`\u00b4]")


def plain(s):
    """The text without accents, with its capitals: "Bergstr\u00f6m" -> "Bergstrom"."""
    s = str(s or "")
    if s.isascii():
        return s
    return "".join(ch for ch in unicodedata.normalize("NFKD", s.translate(LATIN)) if not unicodedata.category(ch).startswith("M"))


def norm(s):
    """Words in small letters without accents or punctuation, for comparing. Letters of every script stay: a title in
    Chinese or Russian must not become empty (then all of them would look the same)."""
    s = _APOSTROPHES.sub("", str(s or ""))
    if s.isascii():
        return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()
    return " ".join("".join(ch if ch.isalnum() else " " for ch in plain(s).lower()).split())


def norm_ascii(s):
    """Only a-z and 0-9 (for BibTeX keys, and for the browser extension, which compares titles this way)."""
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def trim_csl(csl):
    out = {k: v for k, v in csl.items() if k in CSL_KEEP and v}
    for k, v in list(out.items()):  # other tools send numbers for volume, issue, page...: keep text
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            out[k] = str(v)
    for k in ("container-title", "title", "ISSN", "ISBN"):
        if isinstance(out.get(k), list):
            out[k] = out[k][0] if out[k] else ""
    for k in ("author", "editor"):
        if k in out:
            out[k] = [{x: str(a[x]) for x in ("family", "given", "literal", *PARTICLES) if a.get(x)} for a in out[k]
                      if isinstance(a, dict)]
    for k in ("issued", "accessed"):
        if k in out:
            iss = out[k] if isinstance(out[k], dict) else {}
            parts = iss.get("date-parts") or [[None]]
            if not parts[0] or parts[0] == [None]:
                y = re.search(r"\b(1[5-9]|20)\d{2}\b", str(iss.get("raw") or iss.get("literal") or ""))
                parts = [[int(y.group(0))]] if y else [[None]]
            out[k] = {"date-parts": [[int(p) if str(p).isdigit() else p for p in parts[0][:3]]]}
            if out[k]["date-parts"] == [[None]]:
                del out[k]
    for k in ("author", "editor"):
        if out.get(k):
            out[k] = tidy_people(out[k])
    return {k: v for k, v in out.items() if v}


# --------------------------------------------------------------------------
# Tidying names that publishers' records get wrong
# --------------------------------------------------------------------------

# titles in front of a name ("Eng Dr. Emifoniye Elvis", "Prof. Jane Smith")
_HONORIFICS = {"dr", "prof", "professor", "eng", "engr", "tech", "mr", "mrs", "ms", "miss", "sir", "assoc", "asst",
               "phd", "msc", "dipl", "ing", "dr ing", "dott", "arch"}
# words that make an "author" an organisation, not a person (a report's lab, office or funder; a department)
_ORG_RE = re.compile(r"\b(laborator(y|ies)|lab|department|dept|office|institute|institut|university|universit[éey]|"
                     r"college|school|faculty|centre|center|ministry|agency|council|foundation|programme|program|"
                     r"corporation|company|inc|ltd|llc|gmbh|association|society|committee|consortium|"
                     r"administration|commission|united states|usdoe|nrel|nasa|government)\b", re.I)
# common Chinese family names, and the syllables of pinyin, to spot "Hongli Yu" stored as family Hongli, given Yu
_CN_FAMILY = set("""li wang zhang liu chen yang huang zhao wu zhou xu sun ma zhu hu guo he lin luo gao zheng liang xie
song tang han feng deng cao peng zeng xiao tian dong pan yuan cai jiang yu du ye cheng wei su lu ding ren yao shen jin
cui fan fu qin shi xue lei hou long duan hao kong shao meng qiu bai mao jia xiong qian yin gu wan dai mo kang zou xia
fang tan lai cen zhong yan zhan jiao niu ou lv lyu qi tao ji liao""".split())
_PINYIN = sorted(set("""a ai an ang ao ba bai ban bang bao bei ben beng bi bian biao bie bin bing bo bu ca cai can cang
cao ce cen ceng cha chai chan chang chao che chen cheng chi chong chou chu chuai chuan chuang chui chun chuo ci cong cou
cu cuan cui cun cuo da dai dan dang dao de dei deng di dian diao die ding diu dong dou du duan dui dun duo e ei en er fa
fan fang fei fen feng fo fou fu ga gai gan gang gao ge gei gen geng gong gou gu gua guai guan guang gui gun guo ha hai
han hang hao he hei hen heng hong hou hu hua huai huan huang hui hun huo ji jia jian jiang jiao jie jin jing jiong jiu
ju juan jue jun ka kai kan kang kao ke ken keng kong kou ku kua kuai kuan kuang kui kun kuo la lai lan lang lao le lei
leng li lia lian liang liao lie lin ling liu long lou lu luan lun luo lv lyu lve ma mai man mang mao me mei men meng mi
mian miao mie min ming miu mo mou mu na nai nan nang nao ne nei nen neng ni nian niang niao nie nin ning niu nong nou nu
nuan nuo nv o ou pa pai pan pang pao pei pen peng pi pian piao pie pin ping po pou pu qi qia qian qiang qiao qie qin qing
qiong qiu qu quan que qun ran rang rao re ren reng ri rong rou ru ruan rui run ruo sa sai san sang sao se sen seng sha
shai shan shang shao she shei shen sheng shi shou shu shua shuai shuan shuang shui shun shuo si song sou su suan sui sun
suo ta tai tan tang tao te teng ti tian tiao tie ting tong tou tu tuan tui tun tuo wa wai wan wang wei wen weng wo wu xi
xia xian xiang xiao xie xin xing xiong xiu xu xuan xue xun ya yan yang yao ye yi yin ying yo yong you yu yuan yue yun za
zai zan zang zao ze zei zen zeng zha zhai zhan zhang zhao zhe zhen zheng zhi zhong zhou zhu zhua zhuai zhuan zhuang zhui
zhun zhuo zi zong zou zu zuan zui zun zuo""".split()), key=len, reverse=True)
_CN_COMPOUND = {"ouyang", "sima", "zhuge", "shangguan", "situ", "huangfu", "dongfang", "murong", "linghu", "gongsun"}


def _pinyin_syllables(word):
    """How many pinyin syllables the word splits into (0 if it doesn't). Shortest split."""
    w = word.lower().replace("'", "")
    best = {0: 0}
    for i in range(len(w)):
        if i not in best:
            continue
        for syl in _PINYIN:
            if w.startswith(syl, i):
                j = i + len(syl)
                if j not in best or best[j] > best[i] + 1:
                    best[j] = best[i] + 1
    return best.get(len(w), 0)


def _looks_swapped(p):
    """family 'Hongli', given 'Yu': a two-syllable Chinese given name stored as the family name."""
    fam, giv = (p.get("family") or "").strip(), (p.get("given") or "").strip()
    if not fam or not giv or " " in fam or " " in giv or not fam.isalpha() or not giv.isalpha():
        return False
    return (giv.lower() in _CN_FAMILY and fam.lower() not in _CN_FAMILY and fam.lower() not in _CN_COMPOUND
            and _pinyin_syllables(fam) == 2)


def _strip_honorifics(text):
    words = text.split()
    while len(words) > 2 and re.sub(r"[.\s]", "", words[0]).lower() in _HONORIFICS:
        words = words[1:]
    return " ".join(words)


def _is_org(p):
    if p.get("given"):
        return False
    name = p.get("literal") or p.get("family") or ""
    return bool(_ORG_RE.search(name)) or "(" in name or len(name.split()) > 5


PARTICLES = ("dropping-particle", "non-dropping-particle")  # Mendeley and Zotero keep "van der" apart from "Berg"


def whole_names(people):
    """Family names with their particle ("van der Berg"), which the reference lists would otherwise leave out."""
    out = []
    for p in people:
        if isinstance(p, dict) and any(k in p for k in PARTICLES):
            before = " ".join(str(p[k]).strip() for k in PARTICLES if p.get(k) and str(p[k]).strip())
            p = {k: v for k, v in p.items() if k not in PARTICLES}
            fam = str(p.get("family") or "")
            if before and fam and not fam.lower().startswith(before.lower() + " "):
                p["family"] = before + ("" if before[-1] in "'\u2019-" else " ") + fam
        out.append(p)
    return out


def tidy_people(people):
    """Family names in one piece (whole_names), and what publishers' records often get wrong in author lists fixed:
    - titles in front of names ("Eng Dr. Emifoniye Elvis" -> "Emifoniye Elvis", "Dr. Jane" -> "Jane");
    - organisations listed among the people (a report's laboratory, office and funder; a university department):
      dropped when there are people too;
    - Chinese names with family and given swapped ("Y. Hongli" for Hongli Yu): swapped back, but only when every
      person in the list looks swapped, so one real name is never turned around."""
    out = []
    for p in whole_names(people):
        if not isinstance(p, dict):
            continue
        p = dict(p)
        for k in ("literal", "given"):
            if p.get(k):
                cleaned = _strip_honorifics(p[k]) if k == "literal" else " ".join(
                    w for w in p[k].split() if re.sub(r"[.\s]", "", w).lower() not in _HONORIFICS or len(p[k].split()) == 1)
                p[k] = cleaned or p[k]
        out.append(p)
    people_ = [p for p in out if not _is_org(p)]
    if people_ and len(people_) < len(out):
        out = people_
    named = [p for p in out if p.get("family") and p.get("given")]
    if named and all(_looks_swapped(p) for p in named):
        out = [{**p, "family": p["given"], "given": p["family"]} if p in named else p for p in out]
    return out


CROSSREF = os.environ.get("CITRELLO_CROSSREF", "https://api.crossref.org")
CR_TYPES = {"journal-article": "article-journal", "proceedings-article": "paper-conference",
            "book-chapter": "chapter", "book": "book", "monograph": "book", "edited-book": "book",
            "reference-book": "book", "posted-content": "article", "report": "report",
            "dataset": "dataset", "dissertation": "thesis", "standard": "standard"}


def _first(v):
    return (v[0] if v else "") if isinstance(v, list) else (v or "")


def with_year(csl):
    """The same record with its year, when the publisher's record has none (many older conference papers): the one in
    the conference's name ("... Specialists Conference, 2005.") or in an IEEE DOI (10.1109/iecec.1997.658216). A whole
    proceedings has it in its title ("2020 Conference on Lasers and Electro-Optics: proceedings ... 10-15 May 2020")."""
    if not csl or year_of(csl):
        return csl
    title = csl.get("title") if isinstance(csl.get("title"), str) else ""
    if re.search(r"\b(proceedings|conference|symposium|congress)\b", title, re.I):
        years = set(re.findall(r"(?<![\d-])(?:19|20)\d{2}(?![\d-])", title))
        if len(years) == 1:  # two different years: one of them is not its date
            return dict(csl, issued={"date-parts": [[int(years.pop())]]})
    if csl.get("type") not in ("paper-conference", "chapter"):
        return csl
    year = (re.search(r"^10\.1109/[a-z\-]+\.((?:19|20)\d{2})\.", csl.get("DOI") or "", re.I)
            or re.search(r"\b((?:19|20)\d{2})\b", csl.get("container-title") or ""))
    return dict(csl, issued={"date-parts": [[int(year.group(1))]]}) if year else csl


def names_before_title(raw, title):
    """The authors of a typed reference whose title is known: "[29] R. Winston and P. Benítez, Nonimaging Optics. ..."."""
    words = re.findall(r"\w+", title or "")
    m = re.search(r"\W+".join(map(re.escape, words)), raw or "", re.I) if words else None
    if not m:
        return []
    seg = re.sub(r"^\s*(?:\[\d+\]|\(\d+\)|\d+[.)])\s*", "", raw[:m.start()])
    seg = re.sub(r"\(?\b(?:19|20)\d{2}[a-z]?\b\)?\W*$", "", seg).strip(" \t,.:;\"'“”‘’(")
    if not seg or re.search(r"\d|https?:", seg):  # more than names stands before it
        return []
    return parse_authors(seg, "apa" if re.match(r"(?![A-Z]\.)[^\s,]+(?: [^\s,]+)?,\s*[A-Z]\.", seg) else "ieee")


def crossref_to_csl(m):
    """Crossref /works record -> CSL-JSON (the subset Mendeley uses)."""
    people = lambda lst: [{"family": p["family"], "given": p.get("given", "")} if p.get("family")
                          else {"literal": p.get("name", "")} for p in lst or []]
    # the year of the volume it's in (what reference lists give), not the day it first went online
    printed = [(m.get("journal-issue") or {}).get("published-print"), m.get("published-print")] if m.get("volume") else []
    date = next((d["date-parts"] for d in printed + [m.get(k) for k in ("issued", "published-print", "published-online")]
                 if d and (d.get("date-parts") or [[None]])[0][0]), None)
    csl = {"type": CR_TYPES.get(m.get("type"), "article"), "title": _first(m.get("title")),
           "container-title": _first(m.get("container-title")), "DOI": m.get("DOI"), "URL": m.get("URL"),
           "volume": m.get("volume"), "issue": m.get("issue"), "page": m.get("page") or m.get("article-number"),
           "publisher": m.get("publisher"), "ISSN": _first(m.get("ISSN")), "ISBN": _first(m.get("ISBN")),
           "author": people(m.get("author")), "editor": people(m.get("editor")),
           "container-title-short": _first(m.get("short-container-title"))}
    for k in ("title", "container-title", "container-title-short", "publisher"):  # "&amp;", and hyphens of another kind
        if csl.get(k):
            csl[k] = html.unescape(str(csl[k]).replace("&lt;", "&amp;lt;")).replace("\u2010", "-").replace("\u2011", "-")
    if csl.get("issue"):
        csl["issue"] = re.sub(r"^0+(?=\d)", "", str(csl["issue"]))
    if date:
        csl["issued"] = {"date-parts": date}
    return with_year(trim_csl(csl))


def crossref_meta(m):
    """Facts about the online record used by the reliability check."""
    updates = [u.get("type", "") for u in m.get("updated-by") or []]
    title = _first(m.get("title"))
    dates = [m.get(k) for k in ("issued", "published-print", "published-online")] + [(m.get("journal-issue") or {}).get("published-print")]
    years = sorted({str(d["date-parts"][0][0]) for d in dates if d and (d.get("date-parts") or [[None]])[0][0]})
    in_print = any(d and (d.get("date-parts") or [[None]])[0][0] for d in (m.get("published-print"), (m.get("journal-issue") or {}).get("published-print")))
    return {"years": years, "in_print": in_print, "other_titles": [t for t in m.get("original-title") or [] if t],
            "retracted": any("retraction" in u for u in updates) or bool(re.match(r"^\s*retracted\b", title, re.I)),
            "is_notice": any("retraction" in u.get("type", "") for u in m.get("update-to") or [])
                         or bool(re.match(r"^\s*(retraction|withdrawal)( notice)?\s*[:\-]", title, re.I)),
            "undated": not any(m.get(k, {}).get("date-parts", [[None]])[0][0] for k in ("issued", "published-print", "published-online")),
            "preprint": m.get("type") == "posted-content" or m.get("subtype") == "preprint",
            "corrected": any(u in ("correction", "erratum", "corrigendum") for u in updates)}


def fold(t):
    """Text without what isn't a real difference: case, accents, any hyphen or dash, spaces, punctuation, "&" / "and"."""
    t = unicodedata.normalize("NFKD", html.unescape(re.sub(r"</?(?:i|b|sub|sup|em|scp)>", "", str(t or ""))))
    return "".join(ch for ch in t.lower().replace("&", " and ") if ch.isalnum())


# what some importers put in a journal's place: "Wind Letters, Vol. 9, Issue 4, pp. 1201-1215", "Turbines 2019, Vol. 7,
# Page 88", "Nature Wind 2018 3:2", or a link
_JUNK_JOURNAL = re.compile(r"^\s*https?://|\bvol(?:ume)?\.?\s*\d+\b.*\b(?:issue|pages?|pp)\b|\s(?:19|20)\d{2}\s+\d+:\d+\s*$", re.I)


def same_journal(a, b):
    """The same journal or conference, written another way: "Appl. Phys. Lett." / "Applied Physics Letters"."""
    fa, fb = fold(a), fold(b)
    if fa == fb:
        return True
    words = lambda t: [w for w in re.findall(r"[^\W\d_]+", unicodedata.normalize("NFKD", t.lower())) if w not in ("of", "the", "and", "in", "on", "for")]  # noqa: E731
    wa, wb = words(str(a)), words(str(b))
    return "." in str(a) + str(b) and len(wa) == len(wb) > 0 and all(x.startswith(y) or y.startswith(x) for x, y in zip(wa, wb))


def keep_right(typed, csl, meta, line=False):
    """The publisher's record, with the writer's own details where those are right and the record's are only shorter,
    odd or another way of saying it. `line`: read from a line of text (its journal may be misread)."""
    out = dict(csl)
    page, theirs = str(typed.get("page") or "").strip(), str(csl.get("page") or "").strip()
    if page and theirs and page != theirs:
        first = re.match(r"\s*(\w+)\s*[-\u2010-\u2015]+\s*(\w+)\s*$", page)
        whole = first and re.sub(r"^0+", "", first.group(1).lower()) == re.sub(r"^0+", "", theirs.lower())
        # an article's number ("012345") where the record counts its pages ("1-12"), or a place in a volume ("3")
        number = re.fullmatch(r"[A-Za-z]?\d{4,}", page) and (re.match(r"1\s*[-\u2010-\u2015]", theirs) or re.fullmatch(r"\d{1,2}", theirs))
        if whole or number:
            out["page"] = typed["page"]
    vol, theirs = str(typed.get("volume") or ""), str(csl.get("volume") or "")
    if theirs and re.fullmatch(r"\d+\s*[-\u2010-\u2015]\s*\d+", vol) and theirs in re.findall(r"\d+", vol):  # "3-4"
        out["volume"] = typed["volume"]
    if year_of(typed) and year_of(typed) != year_of(csl) and year_of(typed) in (meta.get("years") or []):  # online or in print
        out["issued"] = typed["issued"]
    mine, theirs = str(typed.get("container-title") or "").strip(), str(csl.get("container-title") or "").strip()
    if not line and mine and theirs and mine != theirs and not _JUNK_JOURNAL.search(mine):
        meeting = "conference" in str(csl.get("type")) or "conference" in str(typed.get("type")) or \
            re.search(r"\b(conference|proceedings|symposium|congress|workshop)\b", mine, re.I)
        if meeting or fold(mine).startswith(fold(theirs)) or re.fullmatch(r"\S+\.\S+", theirs):  # a web address
            out["container-title"] = typed["container-title"]
            out.pop("container-title-short", None)
    return out


DOI_ORG = os.environ.get("CITRELLO_DOIORG", "https://doi.org")


def _doi_org_csl(doi, headers):
    """Metadata for a DOI from any registration agency (Crossref, DataCite, mEDRA...) via doi.org.
    Returns (csl, status) with status 'found', 'missing' (DOI does not exist) or 'unknown'."""
    h = dict(headers, Accept="application/vnd.citationstyles.csl+json")
    try:
        csl, _ = http_json(DOI_ORG + "/" + urllib.parse.quote(doi, safe="/"), h)
        return (with_year(trim_csl(csl)), "found") if isinstance(csl, dict) and csl.get("title") else (None, "unknown")
    except urllib.error.HTTPError as e:
        return None, "missing" if e.code == 404 else "unknown"


# ---- is what the publisher's record says also in the reference as written? ----
# A typed reference can be in any style, so its parts are often misread; what can be said for sure is whether the
# record's authors, title, year and pages are in it. The same rules are in bridge/src/verify.js.

def _family_in(fam, raw):
    """Is this family name in the reference? Allows for a typo on either side ('Bollenl' / 'Bollen')."""
    fam = norm(fam).split()
    if not fam:
        return False
    fam, words = fam[-1], norm(raw).split()
    return fam in words or (len(fam) >= 5 and any(
        abs(len(w) - len(fam)) <= 1 and difflib.SequenceMatcher(None, w, fam).ratio() >= 0.83 for w in words))


def _name_in(name, text):
    """The same, also when names run together ("NugrohoS DianaL", "TimmerandvanRooij")."""
    last = (norm(name).split() or [""])[-1]
    if not last:
        return False
    if _family_in(name, text) or (len(last) >= 5 and last in fold(text)):
        return True
    return bool(re.search(rf"(?<![A-Za-z]){re.escape(last.capitalize())}(?![a-z])", plain(text)))


def _foreign(text):
    """Is this mostly written in another script than the Latin one?"""
    letters = [ch for ch in plain(text) if ch.isalpha()]
    return bool(letters) and sum(not ch.isascii() for ch in letters) > 0.3 * len(letters)


def _without_title(csl, raw):
    """The reference without the record's title and any links: where to look for names and numbers. The second value
    says whether anything stands before the title."""
    text = URL_RE.sub(" ", DOI_RE.sub(" ", raw))
    words = re.findall(r"[^\W_]+", csl.get("title") or "")
    m = re.search(r"[\W_]+".join(map(re.escape, words)), text, re.I) if words else None
    if not m:
        return text, True
    return text[:m.start()] + " " + text[m.end():], bool(re.search(r"[^\W\d_]{2,}", text[:m.start()]))


def authors_agree(csl, raw, typed=None):
    """True: the record's authors are in the reference. False: they aren't. None: can't be said (no people in the
    record, another alphabet, or the reference names nobody)."""
    people = [a.get("family") for a in (csl.get("author") or csl.get("editor") or []) if a.get("family")]
    text, before = _without_title(csl, raw)
    if not people or not before:
        return None
    found = [_name_in(p, text) for p in people[:8]]
    if found[0] or sum(found[:4]) * 2 >= len(found[:4]):
        return True
    if _foreign(text[:80]) != _foreign(" ".join(people[:3])):
        return None
    mine = ((typed or {}).get("author") or [{}])[0]
    name = str(mine.get("literal") or mine.get("family") or "")
    if (mine.get("literal") or _ORG_RE.search(name)) and not re.search(r"[,;:\d]", name) and len(name.split()) <= 10:
        return None  # an organisation where the record lists its people
    yours = norm(mine.get("family"))
    if yours and yours in [norm(a.get("given")) for a in csl.get("author") or []]:  # first and last name swapped
        return True
    return False


def _numbers_of(csl, raw, meta=None):
    """Which of the record's year, volume or issue, and first page are in the reference."""
    text, _ = _without_title(csl, raw)
    nums = [n.lstrip("0") for n in re.findall(r"\d+", text)]
    years = {str(y) for y in (meta or {}).get("years") or []} | {year_of(csl)}
    first = lambda v: ((re.findall(r"\d+", str(v or "")) or [""])[0]).lstrip("0")  # noqa: E731
    page, vol, issue = first(csl.get("page")), first(csl.get("volume")), first(csl.get("issue"))
    return any(y and y in nums for y in years), any(v and v in nums for v in (vol, issue)), len(page) > 1 and page in nums


def _same_place(csl, raw, meta=None, typed=None):
    """The year, the volume and the page of the record are all in the reference (and nothing says the authors are
    others): the same paper, whatever its title looks like (translated, left out, shortened)."""
    year, vol, page = _numbers_of(csl, raw, meta)
    who = authors_agree(csl, raw, typed)
    return who is not False and year and page and (vol or who is True)


def _untitled(csl, raw):
    """The reference gives no title at all ("Kojima, A. et al. J. Am. Chem. Soc. 131, 6050 (2009)")."""
    text = re.sub(r"\([^)]*\bin [A-Z][^)]*\)", " ", _without_title(csl, raw)[0])
    known = [norm(a.get("family")) for a in csl.get("author") or []]
    place = norm(" ".join(str(csl.get(k) or "") for k in ("container-title", "container-title-short", "publisher"))).split()
    left = [w for w in re.findall(r"[^\W\d_]{4,}", plain(text).lower())
            if not any(w in k or (len(k) > 3 and k in w) for k in known if k) and not any(p.startswith(w) or w.startswith(p) for p in place if len(p) > 2)
            and w not in ("proc", "conf", "proceedings", "conference", "journal", "letters", "crossref", "google", "scholar", "pubmed", "vol", "http", "https")]
    return len(left) < 3


def title_agrees(csl, raw, typed=None, meta=None):
    """True: the record's title is (mostly) in the reference. False: it isn't. None: can't be said (the reference
    gives no title, or it's in another language or alphabet)."""
    rec = _words(csl.get("title", ""))
    if not rec or len(rec & _words(raw)) / len(rec) >= 0.5:
        return True
    line, title = f" {norm(raw)} ", csl.get("title") or ""
    if len(fold(title)) >= 15 and fold(title)[:40] in fold(raw):  # words run together
        return True
    main = norm(re.split(r"\s*[:?!.\u2014]\s*|\s[\u2013-]\s", title)[0])  # without the subtitle
    first = " ".join(norm(title).split()[:5])
    for part in (main, first):
        if len(_words(part)) >= 2 and f" {part} " in line:
            return True
    yours = norm((typed or {}).get("title"))
    if len(_words(yours)) >= 2 and yours and f" {yours} " in f" {norm(title)} ":  # yours is a part of it
        return True
    if any(_words(t) and len(_words(t) & _words(raw)) / len(_words(t)) >= 0.5 for t in (meta or {}).get("other_titles") or []):
        return True
    if _foreign(raw) != _foreign(title) or re.search(r"\s//\s|\[(?:in|\u0438\u043d) [A-Z]", raw) or _untitled(csl, raw):
        return None
    return False


_SIDE_TITLE_RE = re.compile(r"^\s*((author|publisher|editorial)('s)?\s+)?(correction|corrigend(um|a)|errat(um|a)|addend(um|a)|"
                            r"retraction|withdrawal|expression of concern|supplement(ary|al) (material|information|data))\b", re.I)


def _side_record(m, raw):
    """A record about a paper, not the paper: its correction, or a file of its supplement. (Not when the reference
    itself is one.)"""
    if m.get("type") == "component" or re.search(r"\.s\d{1,4}$", str(m.get("DOI") or ""), re.I):
        return True
    title = _SIDE_TITLE_RE.match(_first(m.get("title")) or "")
    return bool(title) and norm(title.group(0)) not in norm(raw)


def _title_search(raw, parsed, headers):
    """The Crossref record whose title is the reference's own title, or None. Strict: the title must occur in the
    reference (or nearly match it) and, unless it matches almost exactly, one of the first authors must be in the
    reference too, so a short or common title doesn't pick up an unrelated paper."""
    q = urllib.parse.urlencode({"query.bibliographic": raw[:500], "rows": 5})
    res, _ = http_json(CROSSREF + "/works?" + q, headers)
    for m in res["message"]["items"]:
        if _side_record(m, raw):
            continue
        title = _first(m.get("title"))
        ratio = difflib.SequenceMatcher(None, norm(title), norm(parsed.get("title", raw))).ratio()
        if not norm(title) or not (norm(title) in norm(raw) or ratio > 0.85):
            continue
        fams = [a.get("family") for a in (m.get("author") or [])[:3] if a.get("family")]
        # a few words of the title ("NumPy" in "Array programming with NumPy") say nothing without the author
        short = ratio <= 0.85 and len(norm(title).split()) < 4
        if ratio > 0.95 or (not fams and not short) or any(_family_in(f, raw) for f in fams):
            return m
    return None


OPENALEX = os.environ.get("CITRELLO_OPENALEX", "https://api.openalex.org")


def _found_elsewhere(raw, parsed, email):
    """Second opinion before saying a reference may not exist: is a work with this title in OpenAlex (which also
    lists papers, books and reports that have no Crossref record)? True, False, or None when it can't be asked (then
    the Crossref result stands: missing a made-up reference is worse than one warning too many)."""
    title = parsed.get("title") or ""
    if len(norm(title).split()) < 4:  # the title couldn't be read from the reference: search with all of it
        title = re.sub(r"\s+", " ", URL_RE.sub(" ", DOI_RE.sub(" ", raw)))[:300]
    if len(norm(title).split()) < 4:
        return None
    q = {"search": title[:300], "per-page": 5, "select": "title,authorships"}
    if email:
        q["mailto"] = email
    try:
        res, _ = http_json(OPENALEX + "/works?" + urllib.parse.urlencode(q), timeout=20)
    except Exception as e:  # noqa: BLE001 - a second opinion that fails must never break the check
        print(f"    OpenAlex lookup failed: {e}", file=sys.stderr)
        return None
    for w in (res or {}).get("results") or []:
        t = norm(w.get("title") or "")
        if not t or not ((len(t.split()) >= 4 and f" {t} " in f" {norm(raw)} ")
                         or difflib.SequenceMatcher(None, t, norm(title)).ratio() >= 0.9):
            continue
        names = [((a.get("author") or {}).get("display_name") or "") for a in (w.get("authorships") or [])[:3]]
        if not any(names) or any(_family_in(n, raw) for n in names if n):
            return True
    return False


def _surely(csl, raw, typed, meta):
    """Is a paper found by its title surely the one meant? Its whole title, its authors and its year are in the
    reference, and for a title of a few words its volume or page too."""
    title, (year, vol, page) = norm(csl.get("title")), _numbers_of(csl, raw, meta)
    whole = f" {title} " in f" {norm(raw)} " or (len(fold(title)) >= 15 and fold(title) in fold(raw))
    return bool(whole and authors_agree(csl, raw, typed) and (year or year_of(csl) == year_of(typed)) and (len(title.split()) >= 4 or vol or page))


def doi_points_elsewhere(csl, typed, raw, meta=None):
    """True when the DOI's record is clearly another paper: few title words in common and other authors, or hardly any
    title words in common at all (an author's other paper, a repository's page for something else). Never when its year,
    volume and page are the ones in the reference."""
    if not typed.get("title") or _same_place(csl, raw, meta, typed):
        return False
    title, who = title_agrees(csl, raw, typed, meta), authors_agree(csl, raw, typed)
    if title:
        return False
    if title is None:  # nothing at all in common, not even the year?
        return who is False or (who is None and not any(_numbers_of(csl, raw, meta)))
    rec_words = _words(csl.get("title", ""))
    overlap = len(rec_words & _words(raw)) / len(rec_words) if rec_words else 1
    return who is False or (overlap < 0.25 and len(rec_words) >= 3 and len(_words(typed.get("title", ""))) >= 3)


def _same_paper(csl, raw):
    """Does this record look like the reference: (nearly) all of its title words are in it, or most of them and its
    first author too?"""
    rec_words = _words(csl.get("title", ""))
    overlap = len(rec_words & _words(raw)) / len(rec_words) if rec_words else 0
    fam = (csl.get("author") or [{}])[0].get("family", "")
    return overlap >= 0.8 or (overlap >= 0.6 and (not fam or _family_in(fam, raw)))


def _where_is_it(raw, parsed, headers, email, doi, meta):
    """The DOI is another paper's: is the paper as typed somewhere else, or nowhere? When that can't be asked now, the
    wrong DOI is still reported."""
    try:
        other = _title_search(raw, parsed, headers)
        if other and norm_doi(other.get("DOI")) != norm_doi(doi):
            meta["right_doi"] = other.get("DOI")
        elif not other and not _found_elsewhere(raw, parsed, email):
            meta["title_not_found"] = True
    except (urllib.error.URLError, TimeoutError, OSError, KeyError, ValueError) as e:
        print(f"    title search failed: {e}", file=sys.stderr)


def crossref_lookup(raw, parsed, email):
    """Return (csl, source, meta). source: crossref-doi | doi-org | crossref-search | None."""
    headers = {"User-Agent": USER_AGENT.format(email=email or CONTACT)}
    typed_doi = parsed.get("DOI")
    meta_extra, doi_missing = {}, False
    try:
        if typed_doi:
            cands = doi_candidates(typed_doi)
            cands += [c for c in doi_joined(typed_doi, raw) if c not in cands]
            for cand in cands:
                try:
                    res, _ = http_json(CROSSREF + "/works/" + urllib.parse.quote(cand), headers)
                except urllib.error.HTTPError as e:
                    if e.code != 404:
                        raise
                    continue
                m = res["message"]
                meta = crossref_meta(m)
                if cand != norm_doi(typed_doi):
                    meta["doi_cleaned"] = (typed_doi, cand)
                csl = crossref_to_csl(m)
                if cand != cands[0] and not _same_paper(csl, raw):
                    continue  # a DOI we shortened that turns out to be another paper: not the one meant
                if doi_points_elsewhere(csl, parsed, raw, meta):  # is the paper as typed somewhere else, or nowhere?
                    _where_is_it(raw, parsed, headers, email, cand, meta)
                return csl, "crossref-doi", meta
            statuses = []
            for cand in cands:  # not a Crossref DOI: try every agency through doi.org
                csl, status = _doi_org_csl(cand, headers)
                statuses.append(status)
                if csl and cand != cands[0] and not _same_paper(csl, raw):
                    continue
                if csl:
                    meta = {"agency": "doi.org"}
                    if cand != norm_doi(typed_doi):
                        meta["doi_cleaned"] = (typed_doi, cand)
                    if doi_points_elsewhere(csl, parsed, raw, meta):  # e.g. a repository's record of something else
                        _where_is_it(raw, parsed, headers, email, cand, meta)
                    return csl, "doi-org", meta
            doi_missing = bool(statuses) and all(st == "missing" for st in statuses)
            meta_extra = {"doi_not_found": typed_doi} if doi_missing else {"doi_unchecked": typed_doi}
        m = _title_search(raw, parsed, headers)
        if m:
            meta = crossref_meta(m)
            if typed_doi:
                meta["doi_replaced"] = (typed_doi, m.get("DOI"))
            return crossref_to_csl(m), "crossref-search", meta
        if doi_missing and parsed.get("title") and not _found_elsewhere(raw, parsed, email):
            meta_extra["title_not_found"] = True  # a made-up DOI and no such paper: it may not exist
        return None, None, meta_extra
    except (urllib.error.URLError, TimeoutError, OSError) as e:  # no connection: not the same as "not found"
        print(f"    Crossref lookup failed: {e}", file=sys.stderr)
        return None, None, {"error": f"No connection to Crossref ({e})"}
    except (KeyError, ValueError) as e:
        print(f"    Crossref lookup failed: {e}", file=sys.stderr)
    return None, None, meta_extra


def resolve_reference(num, text, offline=False, email=None):
    """One bibliography entry -> reference record (metadata + what we know about its reliability)."""
    parsed = parse_reference(text)
    csl, source, meta = (None, None, {}) if offline else crossref_lookup(text, parsed, email)
    if not csl:
        csl, source = parsed, "parsed"
    return {"number": num, "raw": text, "source": source, "csl": csl, "typed": parsed, "meta": meta,
            "typed_text": True}  # typed = read from a line of text, not from a reference manager


# --------------------------------------------------------------------------
# Reliability check
# --------------------------------------------------------------------------

PREPRINT_RE = re.compile(r"\b(arxiv|biorxiv|medrxiv|chemrxiv|ssrn|research square|preprints?\.org|"
                         r"techrxiv|osf preprints|preprint)\b", re.I)


def _words(s):
    return {w for w in norm(s).split() if len(w) > 3}


def _names_ok(people):
    """Do these look like names that were read correctly (and not a piece of a title or a number)?"""
    fams = [str(a.get("family") or a.get("literal") or "") for a in people or []]
    return bool(fams) and all(re.match(r"[^\W\d_]", f) and not re.search(r"\d|[.:;/]", f) and len(f) > 1 and len(f.split()) <= 9 for f in fams[:3]) \
        and any(f[0].isupper() for f in fams[:1])


def assess_references(refs):
    """Add r["checks"] = [{"level": "problem"|"check", "text": ...}] and r["reliability"] to each reference."""
    seen = LibraryIndex()
    for r in refs:
        c, typed, meta, raw = r["csl"], r.get("typed") or {}, r.get("meta") or {}, r["raw"]
        checks = []
        add = lambda level, text: checks.append({"level": level, "text": text})
        online = r["source"] in ("crossref-doi", "crossref-search", "doi-org")
        is_law = c.get("type") == "legislation"

        if meta.get("retracted"):
            add("problem", "This paper has been RETRACTED")
        if meta.get("is_notice"):
            add("problem", "The DOI points to a retraction/withdrawal notice, not the paper")
        if meta.get("doi_not_found") and not meta.get("doi_replaced"):
            add("problem", f"The DOI {meta['doi_not_found']} does not exist, and no paper with this title was found "
                           "online: this reference may not exist" if meta.get("title_not_found") else
                           f"The DOI {meta['doi_not_found']} does not exist (checked at doi.org): typo?")
        if meta.get("doi_replaced"):
            old_doi, new_doi = meta["doi_replaced"]
            add("check", f"The DOI {old_doi} was not found; the paper was found by its title with DOI {new_doi}")
        if meta.get("doi_unchecked"):
            add("check", f"The DOI {meta['doi_unchecked']} could not be checked (not in Crossref; doi.org gave no details)")
        if online:
            wrong = False
            typed_ref = bool(typed.get("title"))  # nothing to compare when only a DOI was given
            if not typed_ref:
                pass
            elif r["source"] in ("crossref-doi", "doi-org") and doi_points_elsewhere(c, typed, raw, meta):
                wrong = True
                if meta.get("title_not_found"):
                    add("problem", f"The DOI points to a different paper (“{c.get('title', '')[:70]}”), and no paper "
                                   "with this title was found online: this reference may not exist")
                elif meta.get("right_doi"):
                    add("problem", f"The DOI points to a different paper (“{c.get('title', '')[:70]}”); this paper's "
                                   f"DOI seems to be {meta['right_doi']}")
                else:
                    add("problem", f"The DOI seems to point to a different paper: “{c.get('title', '')[:90]}”. "
                                   "Your typed details are used instead; please correct the DOI")
                r["csl"] = c = dict(typed)  # never import the wrong paper into Mendeley
            elif title_agrees(c, raw, typed, meta) is False:
                add("check", f"Title differs from the online record: “{c.get('title', '')[:90]}”")
            if typed_ref and not wrong and authors_agree(c, raw, typed) is False and typed.get("author"):
                last = lambda lst: [x for x in (norm(a.get("family") or a.get("literal", "")).split()[-1:] for a in lst or []) if x]  # noqa: E731
                yours = [x[0] for x in last(typed["author"])] if not r.get("typed_text") or _names_ok(typed["author"]) else []
                theirs = [x[0] for x in last(c.get("author") or c.get("editor"))]
                if theirs:
                    add("check", "Authors differ from the publisher record: " + (f"you had {', '.join(yours[:3])}; " if yours else "")
                                 + f"the record says {', '.join(theirs[:3])}")
            if c is not typed and not c.get("author") and not c.get("editor"):  # the record names nobody: your names stay
                yours = names_before_title(raw, c.get("title", "")) if r.get("typed_text") else typed.get("author")
                if not yours and _names_ok(typed.get("author")):
                    yours = typed["author"]
                if yours:
                    r["csl"] = c = dict(c, author=yours)
            if typed_ref and not wrong:
                r["csl"] = c = keep_right(typed, c, meta, bool(r.get("typed_text")))
            ty, cy = year_of(typed), year_of(c)
            if ty and (meta.get("undated") or not cy) and c is not typed:  # the publisher's record has no date: yours stays
                r["csl"] = c = dict(c, issued=typed["issued"])
                cy = ty
            if ty and cy and ty != cy and not (r.get("typed_text") and _numbers_of(c, raw, meta)[0]):
                gap, kind = int(ty) - int(cy) if ty.isdigit() and cy.isdigit() else 9, c.get("type")
                near = abs(gap) == 1 and (kind != "article-journal"           # the year of a conference, or of a book's cover
                                          or ty in re.findall(r"\d{4}", str(c.get("DOI")))  # "10.1109/tcyb.2014.2327111": its online year
                                          or (gap == 1 and not meta.get("in_print")))  # the record only knows when it went online
                if near or (-60 < gap < 0 and kind in ("book", "chapter")):  # a printed book that got its DOI later
                    r["csl"] = c = dict(c, issued=typed["issued"])
                else:
                    add("check", f"Year differs: you wrote {ty}, the publisher record says {cy}"
                                 + (" (often online vs print date)" if abs(gap) == 1 else ""))
            if r["source"] == "crossref-search" and not _surely(c, raw, typed, meta):
                add("check", "Found online by title search, not by DOI. Confirm it is the right paper"
                             + (f" (DOI {c['DOI']})" if c.get("DOI") else ""))
            if meta.get("corrected"):
                add("check", "A correction/erratum has been published for this paper")
        elif r["source"] == "parsed":
            if meta.get("error"):  # no answer (no internet, the service is busy): that says nothing about the paper
                add("check", "Could not be checked online just now; check again later")
            else:
                add("check", "Not found online; the details were read from your text")
            if not c.get("title") or (not c.get("author") and not year_of(c)) and not is_law:
                add("problem", "Key details (title, author or year) could not be read")
        elif meta.get("nowhere"):  # cited with a reference manager: its details may be real, or made up by an AI
            add("check", "Not found online: check that this paper exists")
        elif meta.get("error", "offline") != "offline":  # (offline: the whole report says it)
            add("check", "Could not be checked online just now; check again later")
        if not c.get("DOI") and not is_law and c.get("type") not in NO_DOI_TYPES:
            add("check", "No DOI")
        published = r["source"] == "crossref-doi" and c.get("type") in ("article-journal", "paper-conference", "chapter", "book")
        if meta.get("preprint") or (not published and PREPRINT_RE.search(_without_title(c, raw)[0])) or PREPRINT_RE.search(c.get("container-title", "")):
            add("check", "Preprint: may not be peer-reviewed")
        if c.get("type") == "webpage" or (not c.get("DOI") and re.search(r"\[online\]|https?://", raw, re.I)
                                          and not c.get("volume") and not is_law):
            add("check", "Web page / grey literature: no formal publication record")
        if not year_of(c) and not is_law:
            add("check", _no_date(c))
        if not c.get("author") and not c.get("editor") and not is_law and c.get("title"):
            add("check", _no_author(c))
        odd = [a for a in c.get("author") or [] if re.search(r"\d", str(a.get("family") or "")) or
               str(a.get("given") or "").lower() == "undefined" or str(a.get("family") or "").lower() == "patent"]
        if odd:  # an importer's slip: "123,456 A Smith - US Patent 9"
            add("check", "The author doesn't look like a name: " + ", ".join(f"“{' '.join(x for x in (a.get('given'), a.get('family')) if x)}”" for a in odd[:2]))
        twin, _ = seen.find(c)
        if twin is not None:
            add("check", f"Listed twice: same as reference {twin}")
        else:
            seen.add(r["number"], c.get("title"), c.get("DOI"), year_of(c), c.get("author"))
        # de-duplicate messages, keep order
        uniq = []
        for ch in checks:
            if ch not in uniq:
                uniq.append(ch)
        r["checks"] = uniq
        r["reliability"] = ("problem" if any(ch["level"] == "problem" for ch in uniq)
                            else "check" if uniq else "verified" if online else "complete")
    return refs


def write_check_csv(refs, path):
    import csv
    label = {"verified": "Verified", "check": "Check", "problem": "Problem", "complete": "Complete"}
    with open(path, "w", newline="", encoding="utf-8-sig") as f:  # utf-8-sig so Excel shows accents
        w = csv.writer(f)
        w.writerow(["#", "Reliability", "Issues", "Reference as typed", "DOI", "Title found"])
        for r in refs:
            w.writerow([r["number"], label[r.get("reliability", "check")],
                        "; ".join(ch["text"] for ch in r.get("checks", [])), r["raw"],
                        r["csl"].get("DOI", ""), r["csl"].get("title", "")])


# --------------------------------------------------------------------------
# Export: RIS / BibTeX
# --------------------------------------------------------------------------

RIS_TYPES = {"article-journal": "JOUR", "book": "BOOK", "chapter": "CHAP",
             "paper-conference": "CPAPER", "thesis": "THES", "report": "RPRT",
             "webpage": "ELEC", "dataset": "DATA"}
BIB_TYPES = {"article-journal": "article", "book": "book", "chapter": "incollection",
             "paper-conference": "inproceedings", "thesis": "phdthesis",
             "report": "techreport", "webpage": "misc"}


def year_of(item):
    try:
        y = str(item["issued"]["date-parts"][0][0] or "")
    except (KeyError, IndexError, TypeError):
        y = ""
    if not y and isinstance(item.get("issued"), dict):  # a date kept as text: "Spring 2018"
        m = re.search(r"\b(?:1[5-9]|20)\d{2}\b", str(item["issued"].get("raw") or item["issued"].get("literal") or ""))
        y = m.group(0) if m else ""
    return y


# works that normally have no DOI: nothing is missing
NO_DOI_TYPES = {"webpage", "post", "post-weblog", "patent", "thesis", "report", "standard", "book", "software",
                "legislation", "bill", "legal_case", "manuscript", "speech", "personal_communication", "motion_picture"}


def _no_date(c):
    """What to say when there's no publication date: the list may show another one, the day the page was opened."""
    try:
        d = [int(x) for x in c["accessed"]["date-parts"][0] if x]
    except (KeyError, IndexError, TypeError, ValueError):
        d = []
    if not d:
        return "No date (n.d.)"
    months = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
    day = " ".join([str(d[2])] * (len(d) > 2) + [months[d[1] - 1]] * (len(d) > 1 and 1 <= d[1] <= 12) + [str(d[0])])
    return f"No date (n.d.): the only date it has, {day}, is the day it was opened"


def _no_author(c):
    """What to say when there's no author: the list starts with, or shows, another name."""
    org = c.get("publisher") or (c.get("container-title") if c.get("type") in ("webpage", "report", "standard") else "")
    if isinstance(org, list):
        org = org[0] if org else ""
    return f"No author: the name in the list, {org}, is its publisher or website. If they wrote it, set them as the author" \
        if org else "No author"


def write_ris(refs, path):
    lines = []
    for r in refs:
        c = r["csl"]
        lines.append(f"TY  - {RIS_TYPES.get(c.get('type'), 'GEN')}")
        for a in c.get("author", []):
            lines.append("AU  - " + (a.get("literal") or f"{a.get('family', '')}, {a.get('given', '')}".strip(", ")))
        for a in c.get("editor", []):
            lines.append("ED  - " + f"{a.get('family', '')}, {a.get('given', '')}".strip(", "))
        for tag, key in (("TI", "title"), ("T2", "container-title"), ("VL", "volume"),
                         ("IS", "issue"), ("DO", "DOI"), ("UR", "URL"), ("PB", "publisher"),
                         ("CY", "publisher-place"), ("SN", "ISSN"), ("ET", "edition")):
            if c.get(key):
                lines.append(f"{tag}  - {c[key]}")
        if c.get("ISBN"):
            lines.append(f"SN  - {c['ISBN']}")
        if year_of(c):
            lines.append(f"PY  - {year_of(c)}")
        if c.get("page"):
            sp, _, ep = str(c["page"]).partition("-")
            lines.append(f"SP  - {sp}")
            if ep:
                lines.append(f"EP  - {ep}")
        lines.append(f"N1  - citrello #{r['number']}")
        lines.append("ER  - ")
        lines.append("")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def write_bib(refs, path):
    out, used = [], set()
    for r in refs:
        c = r["csl"]
        fam = norm_ascii((c.get("author") or [{}])[0].get("family", "ref")).replace(" ", "") or "ref"
        key = f"{fam}{year_of(c)}"
        base, n = key, 1
        while key in used:
            key = base + "abcdefghijklmnopqrstuvwxyz"[n - 1]
            n += 1
        used.add(key)
        r["citekey"] = key
        f = {"title": c.get("title"), "year": year_of(c), "volume": c.get("volume"),
             "number": c.get("issue"), "pages": (c.get("page") or "").replace("-", "--") or None,
             "doi": c.get("DOI"), "url": c.get("URL"), "publisher": c.get("publisher"),
             "isbn": c.get("ISBN"), "issn": c.get("ISSN")}
        if c.get("author"):
            f["author"] = " and ".join(a.get("literal") or f"{a.get('family', '')}, {a.get('given', '')}".strip(", ")
                                       for a in c["author"])
        t = c.get("type")
        cont_key = {"article-journal": "journal", "paper-conference": "booktitle",
                    "chapter": "booktitle"}.get(t, "journal" if t not in ("book", "thesis", "report", "webpage") else None)
        if cont_key and c.get("container-title"):
            f[cont_key] = c["container-title"]
        body = ",\n".join(f"  {k} = {{{v}}}" for k, v in f.items() if v)
        out.append(f"@{BIB_TYPES.get(t, 'misc')}{{{key},\n{body}\n}}\n")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(out))


# --------------------------------------------------------------------------
# extract
# --------------------------------------------------------------------------

def cmd_extract(args):
    document = docx.Document(args.docx)
    _, entries = find_bibliography(document)
    refs = []
    print(f"Found {len(entries)} reference(s) in the bibliography.")
    for num, _, text in entries:
        r = resolve_reference(num, text, args.offline, args.email)
        refs.append(r)
        print(f"  [{num}] {r['source']:15s} {r['csl'].get('title', '')[:70]}")
    assess_references(refs)
    base = os.path.splitext(args.out or "refs.json")[0]
    write_check_csv(refs, base + "_check.csv")
    write_ris(refs, base + ".ris")
    write_bib(refs, base + ".bib")
    with open(base + ".json", "w", encoding="utf-8") as f:
        json.dump(refs, f, indent=2, ensure_ascii=False)
    print(f"\nWrote {base}.json (review/edit), {base}.ris and {base}.bib (import into Mendeley).")
    counts = {k: sum(r["reliability"] == k for r in refs) for k in ("verified", "check", "problem")}
    print(f"\nReliability: {counts['verified']} verified, {counts['check']} to check, {counts['problem']} problem(s)"
          f" - full list in {base}_check.csv")
    for r in refs:
        if r["reliability"] == "problem":
            print(f"  PROBLEM [{r['number']}] " + "; ".join(ch["text"] for ch in r["checks"] if ch["level"] == "problem"))
    return base + ".json"


# --------------------------------------------------------------------------
# Mendeley API connector
# --------------------------------------------------------------------------

API = "https://api.mendeley.com"
TOKEN_FILE = os.path.expanduser("~/.citrello_mendeley.json")
MENDELEY_TYPES = {"article-journal": "journal", "book": "book", "chapter": "book_section",
                  "paper-conference": "conference_proceedings", "thesis": "thesis",
                  "report": "report", "webpage": "web_page", "patent": "patent"}
DOC_MEDIA = "application/vnd.mendeley-document.1+json"


def _token_request(fields, client_id, client_secret):
    form = {"Content-Type": "application/x-www-form-urlencoded"}
    auth = base64.b64encode(f"{client_id}:{client_secret}".encode()).decode()
    attempts = [  # credentials as HTTP Basic auth, then inside the form body
        (dict(form, Authorization="Basic " + auth), fields),
        (form, dict(fields, client_id=client_id, client_secret=client_secret)),
    ]
    errors = []
    for headers, body in attempts:
        try:
            tok, _ = http_json(API + "/oauth/token", headers, urllib.parse.urlencode(body).encode(), "POST")
            break
        except urllib.error.HTTPError as e:
            errors.append(f"HTTP {e.code}: {e.read().decode(errors='ignore')[:300]}")
    else:
        sys.exit("Mendeley refused the login:\n  " + "\n  ".join(errors) +
                 "\nCheck the client ID/secret and that the app's redirect URL is exactly "
                 "http://localhost:8585/callback")
    tok.update(client_id=client_id, client_secret=client_secret)
    with open(TOKEN_FILE, "w") as f:
        json.dump(tok, f)
    os.chmod(TOKEN_FILE, 0o600)
    return tok


def cmd_auth(args):
    redirect = f"http://localhost:{args.port}/callback"
    state = secrets.token_urlsafe(16)
    result = {}
    if args.manual:  # e.g. when citrello runs on a remote machine
        url = API + "/oauth/authorize?" + urllib.parse.urlencode(
            {"client_id": args.client_id, "redirect_uri": redirect, "response_type": "code",
             "scope": "all", "state": state})
        print("1. Open this link and log in to Mendeley:\n   " + url)
        print("2. Your browser then shows an error page at localhost - that is expected.")
        back = input("3. Paste the full address of that error page here: ").strip()
        qs = urllib.parse.parse_qs(urllib.parse.urlparse(back).query)
        if qs.get("state", [""])[0] != state or "code" not in qs:
            sys.exit("That address does not contain a valid login code.")
        _token_request({"grant_type": "authorization_code", "code": qs["code"][0],
                        "redirect_uri": redirect}, args.client_id, args.client_secret)
        print(f"Logged in. Token stored in {TOKEN_FILE}")
        return

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            result.update({k: v[0] for k, v in qs.items()})
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"citrello: Mendeley login complete, you can close this tab.")

        def log_message(self, *a):
            pass

    server = http.server.HTTPServer(("localhost", args.port), Handler)
    threading.Thread(target=server.handle_request, daemon=True).start()
    url = API + "/oauth/authorize?" + urllib.parse.urlencode(
        {"client_id": args.client_id, "redirect_uri": redirect, "response_type": "code",
         "scope": "all", "state": state})
    print("Opening your browser to log in to Mendeley...\nIf it does not open, visit:\n" + url)
    webbrowser.open(url)
    server.timeout = 300
    while "code" not in result and "error" not in result:
        server.handle_request()
    if result.get("state") != state or "code" not in result:
        sys.exit(f"Login failed: {result}")
    _token_request({"grant_type": "authorization_code", "code": result["code"],
                    "redirect_uri": redirect}, args.client_id, args.client_secret)
    print(f"Logged in. Token stored in {TOKEN_FILE}")


def mendeley_call(path, method="GET", body=None, media=None, retry=True):
    if not os.path.exists(TOKEN_FILE):
        sys.exit("Not logged in. Run:  citrello.py auth --client-id ... --client-secret ...")
    tok = json.load(open(TOKEN_FILE))
    headers = {"Authorization": "Bearer " + tok["access_token"]}
    data = json.dumps(body).encode() if body is not None else None
    if media:  # Content-Type only with a body: the web app's browser may only send what Mendeley allows
        headers.update({"Accept": media, **({"Content-Type": media} if data is not None else {})})
    try:
        return http_json(path if path.startswith("http") else API + path, headers, data, method)
    except urllib.error.HTTPError as e:
        if e.code == 401 and retry and tok.get("refresh_token"):
            _token_request({"grant_type": "refresh_token", "refresh_token": tok["refresh_token"]},
                           tok["client_id"], tok["client_secret"])
            return mendeley_call(path, method, body, media, retry=False)
        raise SystemExit(f"Mendeley API error {e.code}: {e.read().decode(errors='ignore')[:500]}")


def norm_doi(doi):
    doi = (doi or "").strip().lower()
    doi = re.sub(r"^(https?://(dx\.)?doi\.org/|doi:\s*)", "", doi)
    return doi.rstrip(".,; ")


def clean_doi(doi):
    """Remove junk that web clippers and exports glue onto DOIs:
    '10.1002/pip.2843;issue:issue:doi', '10.1002/we.1801(accessed:', '10.1063/1.4812391/138579' (kept; see doi_candidates)."""
    d = re.sub("[\u2010-\u2015\u2212]", "-", re.sub("[\u200b-\u200f\u00ad\ufeff]", "", norm_doi(doi)))
    twice = re.match(r"^(10\.\d{4,9}/(.+?))[.,;]?\1$", d)      # pasted twice: '10.1038/63010.1038/630'
    d = twice.group(1) if twice else d
    d = re.split(r";(?=[a-z]+:)", d)[0]                      # ;issue:issue:doi  ;wgroup:string:publication
    d = re.split(r"\((?:accessed|viewed|retrieved)", d)[0]    # (accessed: ...
    while d.endswith(")") and d.count(")") > d.count("("):
        d = d[:-1]
    d = re.sub(r"[(\[]$", "", d)
    return d.rstrip(".,;:'\u2019\u201d\u00bb*] " if "[" not in d else ".,;: ")


def doi_joined(doi, raw):
    """A DOI cut by a space or a line end ("10.1016/j. solener.2020.01.002"): the DOI with the next piece of the
    reference, to try when the DOI as it stands doesn't exist. -> [candidates]"""
    at = raw.lower().find(clean_doi(doi).lower()) if doi else -1
    if at < 0:
        return []
    out, cur = [], raw[at:at + len(clean_doi(doi))]
    rest = raw[at + len(cur):]
    for _ in range(2):
        m = re.match(r"([.\-‐–/_]?)\s+([\w.()/;:\-]*\w)", rest)
        if not m or re.match(r"(?:https?|doi|pmid|accessed|available|url)\b", m.group(2), re.I):
            break
        cur, rest = cur + m.group(1) + m.group(2), rest[m.end():]
        out.append(clean_doi(cur))
    return [c for c in out if re.search(r"\d", c.split("/", 1)[-1])]


def doi_candidates(doi):
    """The cleaned DOI, then the same with trailing '/segments' removed
    ('10.1063/1.4812391/138579' -> '10.1063/1.4812391'), then with text that reference lists often glue onto the
    end removed: a page range ('...225216-224' -> '...225') or a PubMed number ('...00751-330311153' -> '...00751-3')."""
    d = clean_doi(doi)
    out, parts = [d], d.split("/")
    while len(parts) > 2 and len("/".join(parts[:-1]).split("/", 1)[1]) >= 3:
        parts = parts[:-1]
        out.append("/".join(parts))
    m = re.match(r"^(10\.\d{4,9}/.*?)(\d{8,})[-\u2013](\d{2,5})$", d)  # pages glued on: '...225' + '216-224'
    if m:
        pre, run, last = m.groups()
        for k in range(len(last), max(len(last) - 2, 0), -1):  # first page about as long as the last, and lower
            if int(run[-k:]) <= int(last):
                out.append(pre + run[:-k])
    m = re.match(r"^(10\.\d{4,9}/.*?)(\d{9,})$", d)  # a PubMed number glued on: '...00751-3' + '30311153'
    if m:
        out += [d[:-k] for k in (8, 7) if len(m.group(2)) > k]
    seen = []
    for c in out:
        if re.match(r"^10\.\d{4,9}/\S+$", c) and c not in seen:
            seen.append(c)
    return seen


class LibraryIndex:
    """A library, searchable by DOI and title, to avoid duplicates.

    Two references with different DOIs are never the same paper, and neither are titles that differ only in a
    number ("... Part 1" / "... Part 2", "... 2019 report" / "... 2020 report")."""

    def __init__(self):
        self.by_doi, self.by_title, self.entries = {}, {}, []

    def add(self, doc_id, title, doi=None, year=None, author=None):
        d = norm_doi(doi)
        if d:
            self.by_doi[d] = doc_id
        t = norm(title)
        if t:
            who = self._who(author)
            self.by_title.setdefault(t, []).append((doc_id, d, str(year or ""), who))
            self.entries.append((t, str(year or ""), doc_id, d, who))

    @staticmethod
    def _who(author):
        """The first authors' last names, or None when they aren't known."""
        return [norm(a.get("family") or a.get("literal")) for a in (author or [])[:3] if isinstance(a, dict)
                and (a.get("family") or a.get("literal"))] or None

    @staticmethod
    def _can_be(title, y1, who1, y2, who2):
        """Two references with the same title: can they be one? Yearly reports, editorials and book reviews share their
        titles, so the authors and the year must fit too (where both are known)."""
        words = len(title.split())
        if who1 and who2:
            if not any(_family_in(a, b) or _family_in(b, a) for a in who1 for b in who2):
                return False
        elif words < 4 and not (y1 and y1 == y2 and not who1 and not who2):  # "Introduction": says nothing on its own
            return False
        if y1 and y2 and y1 != y2:  # online one year and in print the next
            return bool(who1 and who2) and words >= 6 and y1.isdigit() and y2.isdigit() and abs(int(y1) - int(y2)) == 1
        return True

    @staticmethod
    def _numbers(t):
        return re.findall(r"\d+", t)

    def find(self, csl):
        """Return (doc_id, how it matched) or (None, None)."""
        doi = norm_doi(csl.get("DOI"))
        if doi and doi in self.by_doi:
            return self.by_doi[doi], "same DOI"
        title = norm(csl.get("title", ""))
        if not title:
            return None, None
        year, who = year_of(csl), self._who(csl.get("author"))
        for doc_id, d, y, w in self.by_title.get(title, []):
            if not (doi and d and doi != d) and self._can_be(title, year, who, y, w):
                return doc_id, "same title"
        if len(title) <= 20:  # short titles only count when identical
            return None, None
        nums = self._numbers(title)
        best, best_ratio = None, 0.0
        sm = difflib.SequenceMatcher(None)
        sm.set_seq2(title)  # difflib caches the second sequence: compare many titles against this one
        n = len(title)
        for t, y, doc_id, d, w in self.entries:
            if year and y and year != y:
                continue
            if doi and d and doi != d:
                continue
            if 2 * min(n, len(t)) / (n + len(t)) < 0.93:  # lengths too different to reach 93%
                continue
            if self._numbers(t) != nums or not self._can_be(title, year, who, y, w):
                continue
            sm.set_seq1(t)
            if sm.real_quick_ratio() < 0.93 or sm.quick_ratio() < 0.93:
                continue
            ratio = sm.ratio()
            if ratio > best_ratio:
                best, best_ratio = doc_id, ratio
        if best_ratio >= 0.93:
            return best, f"near-identical title ({best_ratio:.0%})"
        return None, None


def parse_xml(text):
    """XML from a file the user was given. Files that define their own entities are refused: a few lines of those can
    unpack to gigabytes, and no reference manager writes them."""
    import xml.etree.ElementTree as ET
    head = text.replace(b"\0", b"") if isinstance(text, bytes) else text.encode("utf-8", "replace")
    if b"<!ENTITY" in head:
        raise ET.ParseError("it defines entities")
    return ET.fromstring(text)


def public_address(url):
    """Raise ValueError unless the link goes to a public web site (not this computer or the network it is on)."""
    import ipaddress
    import socket
    u = urllib.parse.urlparse(url)
    host = (u.hostname or "").rstrip(".").lower()
    if u.scheme not in ("http", "https") or not host:
        raise ValueError("That isn't a web address.")
    if os.environ.get("CITRELLO_LOCAL_PAGES"):  # the tests' pretend publishers
        return url
    refused = ValueError("That link goes to a private address, not a public web site.")
    if host.endswith((".local", ".localhost", ".internal", ".lan", ".home", ".corp")) or ("." not in host and ":" not in host):
        raise refused
    try:
        found = {a[4][0] for a in socket.getaddrinfo(host, None)}
    except (OSError, UnicodeError):
        found = set()  # not looked up here (behind a proxy, or in a browser): the name was checked
        if re.fullmatch(r"[\d.]+|0x[\da-f.x]+", host):
            raise refused
    for a in found:
        if not ipaddress.ip_address(a.split("%")[0]).is_global:
            raise refused
    return url


class _PublicRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        public_address(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def open_public(req, timeout=20):
    """urlopen for addresses that came from a web page, a file or a chat."""
    public_address(req.full_url)
    return urllib.request.build_opener(_PublicRedirects).open(req, timeout=timeout)


def library_index():
    idx, url, total = LibraryIndex(), "/documents?limit=500&view=bib", 0
    while url:
        docs, headers = mendeley_call(url, media=DOC_MEDIA)
        for d in docs:
            idx.add(d["id"], d.get("title"), (d.get("identifiers") or {}).get("doi"), d.get("year"))
        total += len(docs)
        nxt = re.search(r'<([^>]+)>;\s*rel="next"', headers.get("Link", "") or "")
        url = nxt.group(1) if nxt else None
    print(f"Your library has {total} document(s).")
    return idx


def csl_to_mendeley(c):
    doc = {"title": c.get("title") or "Untitled", "type": MENDELEY_TYPES.get(c.get("type"), "generic")}
    if c.get("author"):
        doc["authors"] = [{"last_name": a.get("family") or a.get("literal", ""),
                           "first_name": a.get("given", "")} for a in c["author"]]
    if c.get("editor"):
        doc["editors"] = [{"last_name": a.get("family", ""), "first_name": a.get("given", "")} for a in c["editor"]]
    y = year_of(c)
    if y.isdigit():
        doc["year"] = int(y)
    for src, dst in (("container-title", "source"), ("volume", "volume"), ("issue", "issue"),
                     ("page", "pages"), ("publisher", "publisher"), ("publisher-place", "city"),
                     ("edition", "edition")):
        if c.get(src):
            doc[dst] = str(c[src])
    ids = {k.lower(): c[k] for k in ("DOI", "ISBN", "ISSN") if c.get(k)}
    if ids:
        doc["identifiers"] = ids
    if c.get("URL"):
        doc["websites"] = [c["URL"]]
    return doc


def cmd_push(args):
    refs = json.load(open(args.refs, encoding="utf-8"))
    print("Reading your Mendeley library to avoid duplicates...")
    idx = library_index()
    added = linked = 0
    dry = getattr(args, "dry_run", False)
    for r in refs:
        c = r["csl"]
        hit, how = idx.find(c)
        if hit:
            r["mendeley_id"] = hit
            linked += 1
            print(f"  [{r['number']}] already in library ({how}) - skipped, will cite the existing entry")
            continue
        if dry:
            print(f"  [{r['number']}] would be added: {c.get('title', '')[:70]}")
            idx.add(f"(new #{r['number']})", c.get("title"), c.get("DOI"), year_of(c), c.get("author"))
            r.pop("mendeley_id", None)
            added += 1
            continue
        doc, _ = mendeley_call("/documents", "POST", csl_to_mendeley(c), DOC_MEDIA)
        r["mendeley_id"] = doc["id"]
        idx.add(doc["id"], c.get("title"), c.get("DOI"), year_of(c), c.get("author"))  # catches repeats within the list
        added += 1
        print(f"  [{r['number']}] added: {c.get('title', '')[:70]}")
        with open(args.refs, "w", encoding="utf-8") as f:  # save progress after every addition
            json.dump(refs, f, indent=2, ensure_ascii=False)
    if dry:
        print(f"\nDry run: {added} would be added, {linked} already in your library. Nothing was changed.")
        return
    with open(args.refs, "w", encoding="utf-8") as f:
        json.dump(refs, f, indent=2, ensure_ascii=False)
    print(f"\nAdded {added}, already in library {linked}. IDs saved in {args.refs}.")
    print("Sync Mendeley Reference Manager before opening the converted document.")


# --------------------------------------------------------------------------
# convert: rewrite the .docx
# --------------------------------------------------------------------------

BRACKET_RE = re.compile(r"\[\s*(\d+(?:\s*[-–—]\s*\d+)?(?:\s*[,;]\s*\d+(?:\s*[-–—]\s*\d+)?)*)\s*\]")
PAREN_RE = re.compile(r"\(\s*(\d+(?:\s*[-–—]\s*\d+)?(?:\s*[,;]\s*\d+(?:\s*[-–—]\s*\d+)?)*)\s*\)")
SUP_RE = re.compile(r"\d+(?:\s*[-–—]\s*\d+)?(?:\s*[,;]\s*\d+(?:\s*[-–—]\s*\d+)?)*")
OPAQUE = "\x00"


def expand(numbers):
    out = []
    for part in re.split(r"\s*[,;]\s*", numbers.strip()):
        if re.search(r"[-–—]", part):
            a, b = [int(x) for x in re.split(r"\s*[-–—]\s*", part)]
            if b < a or b - a > 50:
                return None
            out.extend(range(a, b + 1))
        elif part:
            out.append(int(part))
    return out


HARMLESS = {qn("w:rPr"), qn("w:t"), qn("w:lastRenderedPageBreak")}


def run_is_simple(r):
    return all(ch.tag in HARMLESS for ch in r)


def run_text(r):
    return "".join(t.text or "" for t in r.findall(qn("w:t")))


def set_run_text(r, text):
    ts = r.findall(qn("w:t"))
    for t in ts[1:]:
        r.remove(t)
    t = ts[0] if ts else OxmlElement("w:t")
    if not ts:
        r.append(t)
    t.text = text
    t.set(qn("xml:space"), "preserve")


def is_superscript(r):
    rpr = r.find(qn("w:rPr"))
    va = rpr.find(qn("w:vertAlign")) if rpr is not None else None
    return va is not None and va.get(qn("w:val")) == "superscript"


def segments(p):
    """List of (run_or_None, start, end, text, superscript) over the paragraph."""
    segs, pos, depth = [], 0, 0
    for r in p.iter(qn("w:r")):
        if r.getparent().tag in NOT_READ:  # taken out with tracked changes
            continue
        fcs = [fc.get(qn("w:fldCharType")) for fc in r.findall(qn("w:fldChar"))]
        if "begin" in fcs:
            depth += 1
        editable = depth == 0 and run_is_simple(r) and r.getparent().tag in (qn("w:p"), qn("w:hyperlink"), qn("w:ins"), qn("w:moveTo"), qn("w:smartTag"))
        text = run_text(r) if editable else OPAQUE
        if "end" in fcs:
            depth = max(0, depth - 1)
        if text:
            segs.append((r if editable else None, pos, pos + len(text), text, is_superscript(r)))
            pos += len(text)
    return segs


def split_run(r, k):
    """Split run r at character k; return the new right-hand run."""
    text = run_text(r)
    right = copy.deepcopy(r)
    for el in right.findall(qn("w:lastRenderedPageBreak")):
        right.remove(el)
    set_run_text(r, text[:k])
    set_run_text(right, text[k:])
    r.addnext(right)
    return right


def make_run(rpr, child):
    r = OxmlElement("w:r")
    if rpr is not None:
        r.append(copy.deepcopy(rpr))
    r.append(child)
    return r


def fld(kind):
    e = OxmlElement("w:fldChar")
    e.set(qn("w:fldCharType"), kind)
    return e


def text_el(tag, text):
    e = OxmlElement(tag)
    e.text = text
    e.set(qn("xml:space"), "preserve")
    return e


def field_runs(rpr, instruction, display):
    return [make_run(rpr, fld("begin")),
            make_run(rpr, text_el("w:instrText", instruction)),
            make_run(rpr, fld("separate")),
            make_run(rpr, text_el("w:t", display)),
            make_run(rpr, fld("end"))]


def item_uri(ref):
    mid = ref.get("mendeley_id") or str(uuid.uuid5(uuid.NAMESPACE_URL, "citrello:" + ref["raw"]))
    return f"http://www.mendeley.com/documents/?uuid={mid}"


def citation_instruction(items, display):
    """items: [{"ref": ref, "prefix": str, "locator": str, "label": str, "suppress": bool}, ...]"""
    out = []
    for i, it in enumerate(items, 1):
        data = dict(it["ref"]["csl"])
        data["id"] = f"ITEM-{i}"
        ci = {"id": f"ITEM-{i}", "itemData": data, "uris": [item_uri(it["ref"])]}
        if it.get("prefix"):
            ci["prefix"] = it["prefix"]
        if it.get("locator"):
            ci["locator"], ci["label"] = it["locator"], it.get("label", "page")
        if it.get("suppress"):
            ci["suppress-author"] = 1  # narrative citation: "Smith et al. (2020)"
        out.append(ci)
    payload = {"citationItems": out,
               "mendeley": {"formattedCitation": display, "plainTextFormattedCitation": display,
                            "previouslyFormattedCitation": display},
               "properties": {"noteIndex": 0},
               "schema": "https://github.com/citation-style-language/schema/raw/master/csl-citation.json"}
    return "ADDIN CSL_CITATION " + json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


# ---- numbered citations: [1], [2-4], superscript, (1) ----

_NOT_CITED_BEFORE = re.compile(r"(?:[∈=×<>≤≥±]|\b(?:interval|ranges?|ranging|range of|between|within|CI|values? in|scaled? to|normali[sz]ed to|array|vector|index)|"
                               r"(?<![^\W_])[^\W\d_])\s*$", re.I)  # "in the range [0, 1]", "x[3]"
_UNIT_BEFORE = re.compile(r"(?:(?<!\d)10|(?<![^\W_])(?:[a-zA-Zα-ωΑ-Ωχ]|[kcmnµμ]m|kg|m[lLgs]|dm|ha|ft|sec|min|CO|SO|NO|PO|Ca|Na|Mg|Fe|Cu|Zn|Al)|[+\-−–])$")


def front_matter(paras):
    """ids of the paragraphs before the abstract or introduction: raised numbers there are the authors' affiliations"""
    head = [p for p in paras if text_of(p).strip()][:40]
    for i, p in enumerate(head):
        if re.match(rf"^\s*{HEADING_NUM}(?:abstract|summary|introduction|zusammenfassung|einleitung|r[ée]sum[ée]|resumen|resumo|riassunto)\b", text_of(p), re.I):
            return {id(x) for x in head[:i]}
    return set()


def numeric_styles(paras, by_num):
    """How a numbered document cites: [1] and raised numbers, or (1) when it has neither of those and its numbers in
    round brackets cover much of the list."""
    usual, round_, front = numeric_finder(by_num, {"bracket", "superscript"}, front_matter(paras)), numeric_finder(by_num, {"paren"}), set()
    for p in paras:
        segs = segments(p)
        full, sup = "".join(x[3] for x in segs), "".join(("1" if x[4] else "0") * len(x[3]) for x in segs)
        if usual(p, full, sup, []):
            return {"bracket", "superscript"}
        front.update(it["ref"]["number"] for _, _, items in round_(p, full, sup, []) for it in items)
    return {"paren"} if len(front) >= max(2, 0.4 * len(by_num)) else {"bracket", "superscript"}


def numeric_finder(by_num, styles, front=frozenset()):
    top = max(by_num, default=0)

    def cited(full, s, e, txt):
        """Is this a citation at all? Intervals, years, powers, units and isotopes aren't."""
        nums = [int(x) for x in re.findall(r"\d+", txt)]
        if 0 in nums or max(nums) > max(top + 60, 2 * top) or re.search(r"(?<!\d)0\d", txt):
            return False
        if full[s] in "[(":
            return not _NOT_CITED_BEFORE.search(full[max(0, s - 30):s])
        return not _UNIT_BEFORE.search(full[max(0, s - 8):s]) and not re.match(r"[^\W\d_]", full[e:e + 1])

    def find(p, full, sup, report):
        found = []
        if "bracket" in styles:
            found += [(m.start(), m.end(), m.group(1)) for m in BRACKET_RE.finditer(full)]
        if "paren" in styles:
            found += [(m.start(), m.end(), m.group(1)) for m in PAREN_RE.finditer(full)]
        if "superscript" in styles:
            found += [(m.start(), m.end(), m.group(0)) for m in SUP_RE.finditer(full)
                      if set(sup[m.start():m.end()]) == {"1"} and id(p) not in front]
        found, brackets = [f for f in found if cited(full, *f)], len([f for f in found if full[f[0]] == "["])
        out = []
        for s, e, nums_txt in found:
            nums = expand(nums_txt)
            if not nums:
                continue
            if any(n not in by_num for n in nums):
                report.append(f"Citation {full[s:e]} points to a reference that isn't in the list: "
                              f"“…{full[max(0, s - 50):e + 10].strip()}…”")
                continue
            out.append((s, e, [{"ref": by_num[n]} for n in nums]))
        plain = text_of(p)
        expected = len(BRACKET_RE.findall(plain)) if "bracket" in styles else 0
        seen = brackets
        if expected > seen:
            report.append(f"NOT CONVERTED ({expected - seen} bracketed number(s) inside a run with special "
                          f"content - please insert manually): {plain[:80]!r}...")
        return out
    return find


# ---- author-year citations: (Smith et al., 2020), Smith and Lee (2019a) ----

YEAR = r"(?:1[5-9]\d{2}|20\d{2})[a-z]?|n\.\s?d\.?|in\s+press|forthcoming"
YEAR_ANY_RE = re.compile(rf"(?<![\w/.\-])(?:{YEAR})(?![\w/])", re.I)
PREFIX_RE = re.compile(r"^(?:e\.\s?g\.|i\.\s?e\.|see\s+also|see|cf\.|compare|for\s+example|for\s+a\s+review,?\s+see|"
                       r"reviewed\s+(?:in|by)|as\s+cited\s+in|also|including)\s*[,:]?\s+", re.I)
LOC_RE = re.compile(r",?\s*\b(pp?|paras?|ch|chap|sec|fig|figs|tab|vol)\.?\s*(\d[\w]*(?:\s*[–\-]\s*\w+)?)\s*$", re.I)
LOC_LABEL = {"p": "page", "pp": "page", "para": "paragraph", "paras": "paragraph", "ch": "chapter",
             "chap": "chapter", "sec": "section", "fig": "figure", "figs": "figure", "tab": "table",
             "vol": "volume"}
YEARS_TAIL_RE = re.compile(rf"[,\s]\s*((?:{YEAR})(?:\s*,\s*(?:(?:{YEAR})|[a-z](?![\w.])))*)\s*$", re.I)
CAP = r"[A-ZÀ-ÖØ-ÞĀ-ŽΑ-ΫΆ-ΏА-ЯЀ-ЏҐ]"
PARTICLE = r"(?:(?:[Vv]an|[Vv]on|[Dd]e|[Dd]er|[Dd]en|[Dd]u|[Dd]a|[Dd]i|[Ll]e|[Ll]a|[Dd]el|[Dd]ella|[Dd]os|[Tt]en|[Tt]er|[Aa]l|[Ee]l)\s+){0,3}"
NAME = rf"{PARTICLE}{CAP}[\w’'\-]+"
NAMESEQ = rf"{NAME}(?:\s+et\s+al\.?|(?:\s*,\s*{NAME})*\s*,?\s+(?:and|&)\s+{NAME})?"
NARRATIVE_RE = re.compile(rf"(?P<names>{NAMESEQ})\s+\((?P<inner>[^()]{{1,60}})\)")
GROUP_RE = re.compile(r"\(([^()]{3,600})\)|\[([^\[\]]{3,600})\]")


def norm_year(y):
    y = re.sub(r"\s+", "", y.lower())
    return "n.d." if y.startswith("n") else y


def author_year_keys(refs):
    """For every reference: its author part (normalised), year and first-author length."""
    keys, seen_raw = [], set()
    for r in refs:
        raw = r["raw"]
        if norm(raw) in seen_raw:
            continue  # exact duplicate entry: citations go to the first copy
        seen_raw.add(norm(raw))
        m = re.search(rf"\(\s*({YEAR})\s*\)", raw, re.I) or YEAR_ANY_RE.search(raw)
        seg = raw[:m.start()] if m else raw[:100]
        year = norm_year(m.group(1) if m.groups() else m.group(0)) if m else ""
        cut = re.search(r",|\band\b|&|;|\(", seg)
        first_len = len(norm(seg[:cut.start()])) if cut and cut.start() > 0 else len(norm(seg))
        keys.append({"ref": r, "seg": norm(seg), "year": year, "first_len": first_len})
    groups = {}  # identical author lists in the same year -> 2019a, 2019b
    for k in keys:
        if k["year"] and k["year"][-1].isdigit():
            groups.setdefault((k["seg"], k["year"]), []).append(k)
    for g in groups.values():
        if len(g) > 1:
            for i, k in enumerate(g):
                k["year"] += "abcdefghijklmnopqrstuvwxyz"[i]
    return keys


def split_names(txt):
    txt = re.sub(r"\bet\s+al\.?", "", txt)
    return [p.strip() for p in re.split(r"\s*,\s*|\s+and\s+|\s*&\s*", txt) if p.strip()]


def expand_years(s):
    out = []
    for tok in re.split(r"\s*,\s*", s.strip()):
        if re.fullmatch(r"[a-z]", tok) and out:
            out.append(re.sub(r"[a-z]$", "", out[-1]) + tok)  # 2019a, b -> 2019a, 2019b
        else:
            out.append(tok)
    return out


def parse_group(text):
    """'e.g. Smith et al., 2019; Lee, 2020a, b, p. 5' -> [{prefix, names, year, locator, label}], or None."""
    items, prev = [], None
    for part in re.split(r"\s*;\s*", text.strip()):
        if not part:
            continue
        prefix = ""
        m = PREFIX_RE.match(part)
        if m:
            prefix, part = m.group(0).strip(), part[m.end():]
        loc = label = None
        m = LOC_RE.search(part)
        if m:
            label, loc, part = LOC_LABEL[m.group(1).lower()], m.group(2), part[:m.start()]
        m = YEARS_TAIL_RE.search(" " + part)
        if not m:
            return None
        names_txt = (" " + part)[:m.start()].strip(" ,")
        names = split_names(names_txt) if names_txt else prev
        if not names:
            return None
        prev = names
        for y in expand_years(m.group(1)):
            items.append({"prefix": prefix, "names": names, "year": y, "locator": loc, "label": label})
            prefix = ""
    return items


_NOT_A_NAME = re.compile(rf"""^(?:the\s+)?(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|oct(?:ober)?|nov(?:ember)?|
    dec(?:ember)?|spring|summer|autumn|fall|winter|mid|early|late|since|until|from|before|after|by|in|around|circa|ca|q[1-4]|h[12]|
    monday|tuesday|wednesday|thursday|friday|saturday|sunday|
    tables?|figures?|figs?|equations?|eqs?|appendix|appendices|sections?|chapters?|box|panel|model|version|ver|release|update[ds]?|accessed|retrieved|approved|
    phase|wave|cohort|year|fy|study|experiment|trial|dataset|data|software|r|spss|stata|matlab|python|covid|sars|mers|n|p|vol|volume|issue|no|edition|ed|
    copyright|regulation|directive|act|law|article|art|resolution|decision|treaty|convention|iso|iec|en|astm|din|bs)(?![^\W\d_])[\s.\-\d,]*""", re.I | re.X)


def _a_citation(names):
    """Do these names look like a citation's authors ("Smith", "Smith and Lee"), not "March", "Table 2" or "COVID-19"?"""
    first = names[0].strip()
    return bool(re.match(rf"^{PARTICLE}{CAP}[^\W\d_]", first)) and not _NOT_A_NAME.match(first) and not re.search(r"\d", first) \
        and len(first.split()) <= 6


def match_citation(names, year, keys):
    """Return (ref, None) or (None, reason)."""
    initial = re.match(rf"({CAP})\.[\s\-]?(?:{CAP}\.[\s\-]?)*(?={CAP}|[a-z])", names[0])
    names = [re.sub(rf"^(?:{CAP}\.[\s\-]?)+(?={CAP}|[a-z])", "", n) or n for n in names]  # "H. Zhang", to tell two Zhangs apart
    year, first = norm_year(year), norm(names[0])
    if not first:
        return None, "no author"
    cands = []
    for k in keys:
        ky = k["year"]
        exact = ky == year
        if not (exact or (ky[:-1] == year and ky[-1:].isalpha()) or (year[:-1] == ky and year[-1:].isalpha())):
            continue
        seg = f" {k['seg']} "
        pos = seg.find(f" {first} ")
        if pos < 0:
            words = first.split()  # a title cited by its first words: 'The impact of ...'
            if len(words) >= 3 and k["seg"].startswith(" ".join(words[:3])):
                pos = 0
            else:
                continue
        if pos > k["first_len"] + 1:
            continue  # the cited name must be the FIRST author
        if any(f" {norm(n)} " not in seg for n in names[1:]):
            continue
        cands.append((0 if exact else 1, pos, k))
    if not cands:
        return None, "no reference with this author and year"
    if initial and len(cands) > 1:
        cands = [c for c in cands if f"{first} {norm(initial.group(1))}" in c[2]["seg"]] or cands
    cands.sort(key=lambda c: (c[0], c[1]))
    if len(cands) > 1 and cands[0][:2] == cands[1][:2]:
        return None, "matches more than one reference (add a/b to the year?)"
    return cands[0][2]["ref"], None


def years_only(inner):
    """'2020', '2019a, b', '2020, p. 5' -> [{year, locator, label}]; None if there is anything else."""
    out = []
    for part in re.split(r"\s*;\s*", inner.strip()):
        loc = label = None
        m = LOC_RE.search(part)
        if m:
            label, loc, part = LOC_LABEL[m.group(1).lower()], m.group(2), part[:m.start()]
        if not re.fullmatch(rf"\s*(?:{YEAR})(?:\s*,\s*(?:(?:{YEAR})|[a-z]))*\s*", part, re.I):
            return None
        out += [{"year": y, "locator": loc, "label": label} for y in expand_years(part)]
    return out


def looks_like_names(txt):
    return bool(re.match(rf"^\s*(?:{PREFIX_RE.pattern[1:]})?[‘'\"“]?{CAP}", txt))


def author_year_finder(refs):
    keys = author_year_keys(refs)

    def known(name):  # "Germany (2019)" isn't a citation; "Smith (2019)" is one when a Smith is in the list
        return any(f" {norm(name)} " in f" {k['seg']} " for k in keys)

    def find(p, full, sup, report):
        out, taken = [], []
        for m in NARRATIVE_RE.finditer(full):  # Smith et al. (2020)  -> field on "(2020)"
            parsed = years_only(m.group("inner"))
            if not parsed:
                continue  # "(...)" holds more than years -> handled as a normal group below
            names = split_names(m.group("names"))
            items, failed = [], None
            for it in parsed:
                ref, why = None, None
                for k in range(len(names)):  # tolerate a capitalised word before the names
                    ref, why = match_citation(names[k:] if k else names, it["year"], keys)
                    if ref or len(names) == 1:
                        break
                if not ref:
                    failed = why
                    break
                items.append({"ref": ref, "suppress": True, "locator": it["locator"], "label": it["label"]})
            s, e = m.start("inner") - 1, m.end()
            if failed:
                if _a_citation(names) and (len(names) > 1 or "et al" in m.group("names") or known(names[-1])):
                    report.append(f"NOT CONVERTED ({failed}): {full[m.start():e]!r}")
            else:
                out.append((s, e, items))
            taken.append((s, e))
        for m in GROUP_RE.finditer(full):  # (Smith, 2019; Lee and Kim, 2020)
            s, e = m.span()
            if any(a < e and s < b for a, b in taken) or not YEAR_ANY_RE.search(m.group(0)):
                continue
            text = m.group(1) or m.group(2)
            parsed = parse_group(text)
            if parsed is None or not parsed:
                if re.search(r"\bet\s+al\b", text) and len(text) < 200:
                    report.append(f"NOT RECOGNISED as a citation: {m.group(0)!r}")
                continue
            if all(len(it["names"]) == 1 and not re.search(CAP, it["names"][0]) for it in parsed):
                continue  # e.g. "(installed in 2016)"
            if not any(match_citation(it["names"], it["year"], keys)[0] for it in parsed) and not all(_a_citation(it["names"]) for it in parsed):
                continue  # "(March 2020)", "(Table 2, 2019)"
            items, failed = [], None
            for it in parsed:
                ref, why = match_citation(it["names"], it["year"], keys)
                if not ref:
                    failed = f"{why}: {', '.join(it['names'])} {it['year']}"
                    break
                items.append({"ref": ref, "prefix": it["prefix"], "locator": it["locator"], "label": it["label"]})
            if failed:
                report.append(f"NOT CONVERTED ({failed}): {m.group(0)!r}")
                continue
            out.append((s, e, items))
        return out
    return find


def convert_paragraph(p, finder, report, cited):
    segs = segments(p)
    full = "".join(s[3] for s in segs)
    sup = "".join(("1" if s[4] else "0") * len(s[3]) for s in segs)
    found = sorted(finder(p, full, sup, report), key=lambda f: f[0])
    count = 0
    for s, e, items in reversed(found):
        covered = [seg for seg in segs if seg[1] < e and seg[2] > s]
        if not covered or any(seg[0] is None for seg in covered) or len({seg[0].getparent() for seg in covered}) > 1:
            report.append(f"SKIPPED (inside another field/complex run): {full[s:e]!r}")
            continue
        first, last = covered[0], covered[-1]
        runs = [seg[0] for seg in covered]
        # split the boundary runs so the citation occupies whole runs
        if last[2] > e:
            split_run(last[0], e - last[1])
        if first[1] < s:
            right = split_run(first[0], s - first[1])
            if first[0] is last[0]:
                runs = [right]
            else:
                runs[0] = right
        rpr = runs[0].find(qn("w:rPr"))
        display = full[s:e]
        anchor = runs[0]
        for fr in field_runs(rpr, citation_instruction(items, display), display):
            anchor.addprevious(fr)
        for r in runs:
            r.getparent().remove(r)
        cited.update(it["ref"]["number"] for it in items)
        count += 1
    return count


def remove_bibliography_fields(body):
    """Unwrap Mendeley bibliography fields left by an earlier run (the text stays)."""
    runs = list(body.iter(qn("w:r")))
    kind = lambda r: (r.find(qn("w:fldChar")).get(qn("w:fldCharType")) if r.find(qn("w:fldChar")) is not None else None)
    i = 0
    while i < len(runs):
        if kind(runs[i]) != "begin":
            i += 1
            continue
        instr, j = "", i + 1
        while j < len(runs) and kind(runs[j]) is None:
            instr += "".join(t.text or "" for t in runs[j].findall(qn("w:instrText")))
            j += 1
        if "CSL_BIBLIOGRAPHY" not in instr or j >= len(runs) or kind(runs[j]) != "separate":
            i += 1
            continue
        depth, k = 1, j + 1
        while k < len(runs) and depth:
            depth += {"begin": 1, "end": -1}.get(kind(runs[k]), 0)
            k += 1
        for r in runs[i:j + 1] + ([runs[k - 1]] if depth == 0 else []):
            if r.getparent() is not None:
                r.getparent().remove(r)
        i = k


def detect_mode(entries):
    numbered = sum(1 for _, p, _ in entries if NUM_PREFIX_RE.match(text_of(p._p)) or has_numbering(p))
    return "numeric" if numbered >= len(entries) / 2 else "author-year"


def convert_document(docx_path, refs, styles=None, mode="auto", out=None):
    """Convert citations; save to `out` (or just analyse when out is None)."""
    by_num = {r["number"]: r for r in refs}
    document = docx.Document(docx_path)
    body = document.element.body
    if not out:
        accept_changes(body)
    remove_bibliography_fields(body)
    lists = find_bibliographies(document)
    heading, entries = find_bibliography(document)
    if mode == "auto":
        mode = detect_mode(entries)
    paras = [p for p in body.iter(qn("w:p")) if not any(a.tag in NOT_READ for a in p.iterancestors())]
    bib_paras = {id(e[1]._p) for e in entries}
    report, total, cited = [], 0, set()
    if len(lists) > 1:  # one list per chapter: this one goes with the text after the list before it
        before = lists[-2][1][-1].last._p
        paras = paras[next((i + 1 for i, p in enumerate(paras) if p is before), 0):]
    if not out:  # looking only: the notes cite too
        at = next((i for i, p in enumerate(paras) if p is heading._p), len(paras))
        notes = [p for root in note_roots(document) for p in root.iter(qn("w:p"))]
        paras = paras[:at] + notes
    finder = author_year_finder(refs)
    if mode == "numeric":
        finder = numeric_finder(by_num, set(styles or numeric_styles(paras, by_num)), front_matter(paras))
    for p_el in paras:
        if p_el is heading._p:
            break  # citations live before the reference list
        if id(p_el) in bib_paras:
            continue
        total += convert_paragraph(p_el, finder, report, cited)

    # Bibliography field spanning the reference-list paragraphs
    first_p, last_p = entries[0][1]._p, entries[-1].last._p
    rpr_src = first_p.find(qn("w:r"))
    rpr = rpr_src.find(qn("w:rPr")) if rpr_src is not None else None
    begin = [make_run(rpr, fld("begin")),
             make_run(rpr, text_el("w:instrText", "ADDIN Mendeley Bibliography CSL_BIBLIOGRAPHY ")),
             make_run(rpr, fld("separate"))]
    ppr = first_p.find(qn("w:pPr"))
    for i, r in enumerate(begin):
        if ppr is not None:
            ppr.addnext(r) if i == 0 else begin[i - 1].addnext(r)
        else:
            first_p.insert(i, r)
    last_p.append(make_run(rpr, fld("end")))
    if out:
        document.save(out)
    return {"converted": total, "entries": len(entries), "report": report, "out": out,
            "mode": mode, "cited": sorted(cited), "lists": len(lists),
            "text": "" if out else " ".join(text_of(p) for p in paras)}


def cmd_convert(args):
    refs = json.load(open(args.refs, encoding="utf-8"))
    out = args.out or os.path.splitext(args.docx)[0] + "_mendeley.docx"
    res = convert_document(args.docx, refs, args.styles.split(",") if args.styles else None, getattr(args, "mode", "auto"), out)
    print(f"Citation style: {res['mode']}.")
    print(f"Converted {res['converted']} citation(s); bibliography of {res['entries']} entries is now a Mendeley field.")
    print(f"Saved {out}")
    if res["report"]:
        rep = os.path.splitext(out)[0] + "_report.txt"
        with open(rep, "w", encoding="utf-8") as f:
            f.write("\n".join(res["report"]) + "\n")
        print(f"{len(res['report'])} possible citation(s) were left untouched - see {rep}")
    uncited = [r["number"] for r in refs if r["number"] not in set(res["cited"])]
    if uncited:
        print(f"References never cited in the text: {uncited}")
    if any(not r.get("mendeley_id") for r in refs):
        print("Note: references have no Mendeley ID yet (run `push` for direct library links, "
              "or import refs.ris; the citations carry full metadata either way).")
    return res


def cmd_all(args):
    json_path = cmd_extract(argparse.Namespace(docx=args.docx, out=args.refs, offline=args.offline,
                                               email=args.email))
    if args.push:
        cmd_push(argparse.Namespace(refs=json_path))
    cmd_convert(argparse.Namespace(docx=args.docx, refs=json_path, out=args.out, styles=args.styles,
                                   mode=args.mode))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    e = sub.add_parser("extract", help="bibliography -> refs.json / refs.ris / refs.bib")
    e.add_argument("docx")
    e.add_argument("-o", "--out", default="refs.json")
    e.add_argument("--offline", action="store_true", help="skip Crossref, parse locally only")
    e.add_argument("--email", help="your email for Crossref's polite pool (optional)")
    e.set_defaults(func=cmd_extract)

    a = sub.add_parser("auth", help="log in to Mendeley (one time)")
    a.add_argument("--client-id", required=True)
    a.add_argument("--client-secret", required=True)
    a.add_argument("--port", type=int, default=8585)
    a.add_argument("--manual", action="store_true", help="paste the redirect URL instead of a local server")
    a.set_defaults(func=cmd_auth)

    p = sub.add_parser("push", help="add refs.json entries to your Mendeley library")
    p.add_argument("refs", nargs="?", default="refs.json")
    p.add_argument("--dry-run", action="store_true", help="only show what would be added")
    p.set_defaults(func=cmd_push)

    styles_help = "comma list of citation forms to detect: bracket, superscript, paren (default: bracket,superscript)"
    c = sub.add_parser("convert", help="replace typed citations with Mendeley fields")
    c.add_argument("docx")
    c.add_argument("refs", nargs="?", default="refs.json")
    c.add_argument("-o", "--out")
    c.add_argument("--styles", default="bracket,superscript", help=styles_help)
    c.add_argument("--mode", choices=["auto", "numeric", "author-year"], default="auto",
                   help="citation style of the article (default: detect)")
    c.set_defaults(func=cmd_convert)

    al = sub.add_parser("all", help="extract + (push) + convert")
    al.add_argument("docx")
    al.add_argument("--refs", default="refs.json")
    al.add_argument("-o", "--out")
    al.add_argument("--push", action="store_true")
    al.add_argument("--offline", action="store_true")
    al.add_argument("--email")
    al.add_argument("--styles", default="bracket,superscript", help=styles_help)
    al.add_argument("--mode", choices=["auto", "numeric", "author-year"], default="auto")
    al.set_defaults(func=cmd_all)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
