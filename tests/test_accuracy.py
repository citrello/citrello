"""The check must be right: papers written from 110 real, correct references (Crossref's public records) in each bundled
citation style have nothing wrong with them, and mistakes planted in them are found. Nothing here goes online."""
import copy
import gzip
import html
import json
import os
import re
import textwrap
import urllib.error
import urllib.parse
from email.message import Message

import docx
import pytest
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn

import citeformat
import citrello_core as core
import doccheck

HERE = os.path.dirname(os.path.abspath(__file__))
RECORDS = json.loads(gzip.open(os.path.join(HERE, "accuracy_records.json.gz")).read())
BY_DOI = {core.norm_doi(m["DOI"]): m for m in RECORDS}
STYLES = sorted(f[:-4] for f in os.listdir(os.path.join(os.path.dirname(HERE), "styles")) if f.endswith(".csl"))
FINE = ("Preprint", "Found online by title search")  # said when it is true, and a title found by search is worth a look


@pytest.fixture(autouse=True)
def pretend_online(monkeypatch, tmp_path):
    monkeypatch.setenv("CITRELLO_HOME", str(tmp_path / "home"))

    def answer(url, headers=None, *a, **k):
        if "/works/" in url and "openalex" not in url:
            doi = core.norm_doi(urllib.parse.unquote(url.split("/works/")[1].split("?")[0]))
            if doi in BY_DOI:
                return {"message": BY_DOI[doi]}, {}
        elif "openalex" in url:
            return {"results": []}, {}
        elif "query" in url:
            asked = core._words(urllib.parse.unquote_plus(url.split("query", 1)[1]))
            best = sorted(RECORDS, key=lambda m: -len(asked & core._words(m["title"][0])) / max(6, len(core._words(m["title"][0]))))
            return {"message": {"items": best[:3]}}, {}
        raise urllib.error.HTTPError(url, 404, "no", Message(), None)
    monkeypatch.setattr(core, "http_json", answer)
    monkeypatch.setattr(core, "_doi_org_csl", lambda *a, **k: (None, "missing"))


def paper(style, records, path=None):
    """A Word document citing `records` in `style`, typed by hand; also its lines, as a PDF's text would have them."""
    items = {f"K{i}": core.crossref_to_csl(m) for i, m in enumerate(records)}
    r, keys, groups = citeformat.Renderer(style, items), list(items), []
    while keys:
        n = 1 + len(groups) % 3
        groups.append([{"key": k} for k in keys[:n]])
        keys = keys[n:]
    at = [r.add(g) for g in groups]
    d = docx.Document()
    d.add_heading("Introduction", 1)
    for i in at:
        p = d.add_paragraph("Earlier work found this in several places ")
        for part in re.split(r"(<sup>.*?</sup>)", r.render(i)):
            run = p.add_run(html.unescape(re.sub("<[^>]+>", "", part)))
            run.font.superscript = part.startswith("<sup>") or None
        p.add_run(". It rose from 12% (March 2020) to 14% (Table 2, 2019), in the range [0, 1], about 10")
        p.add_run("5").font.superscript = True
        p.add_run(" units.")
    d.add_heading("References", 1)
    for e in r.bibliography():
        d.add_paragraph(html.unescape(re.sub("<[^>]+>", "", e)).strip())
    d.add_heading("Appendix A", 1)
    d.add_paragraph("The questionnaire used in 2019 is available from the authors.")
    if path:
        d.save(path)
    lines = [ln for p in d.paragraphs for ln in textwrap.wrap(p.text, 92, break_on_hyphens=True)]
    return str(path), lines


def said(report, but=FINE):
    return [i["text"] for i in report["citation_issues"] if i["level"] != "info"] + \
        [f"{c['text']} <- {r['raw'][:160]}" for r in report["refs"] for c in r["checks"] if c["level"] != "info" and not c["text"].startswith(but)]


@pytest.mark.parametrize("n,style", list(enumerate(STYLES)))
def test_nothing_is_wrong_with_a_correct_paper(n, style, tmp_path, monkeypatch):
    some = (RECORDS * 2)[n * 10:n * 10 + 30]
    path, lines = paper(style, some, tmp_path / "paper.docx")
    report = doccheck.check(path)
    assert len(report["refs"]) == 30 and said(report) == [] and report["duplicates"] == []
    assert [r["csl"].get("DOI") and core.norm_doi(r["csl"]["DOI"]) in BY_DOI for r in report["refs"]].count(True) >= 28
    monkeypatch.setattr(doccheck, "pdf_text", lambda p: lines)
    report = doccheck.check("paper.pdf")
    assert len(report["refs"]) == 30 and said(report) == [] and report["duplicates"] == []


@pytest.mark.parametrize("style", ["apa", "vancouver", "ieee", "chicago-author-date"])
def test_planted_mistakes_are_found(style):
    """In a correct reference: another paper's DOI, a wrong year, wrong authors."""
    missed = []
    some = [m for m in RECORDS if core.year_of(core.crossref_to_csl(m)) and len(core._words(m["title"][0])) >= 3][:60]
    for i, m in enumerate(some):
        other, year = some[(i + 7) % len(some)], int(core.year_of(core.crossref_to_csl(m)))
        for what in ("doi", "year", "authors"):
            x = copy.deepcopy(m)
            if what == "doi":
                x["DOI"] = other["DOI"]
            elif what == "year":
                for k in ("issued", "published-print", "published-online"):
                    if x.get(k):
                        x[k] = {"date-parts": [[year - 4]]}
            else:
                x["author"] = [{"family": "Zwolinski", "given": "Quentin"}, {"family": "Oberhuber", "given": "Yara"}]
            r = citeformat.Renderer(style, {"K": core.crossref_to_csl(x)})
            r.add([{"key": "K"}])
            raw = re.sub(r"^\s*(\[?\d+\]?\.?)\s", "", html.unescape(re.sub("<[^>]+>", "", r.bibliography()[0])))
            if core.norm_doi(m["DOI"]) not in raw.lower() and what != "doi":
                raw += f" https://doi.org/{m['DOI']}"
            ref = core.resolve_reference(1, raw if what != "doi" or core.norm_doi(other["DOI"]) in raw.lower() else f"{raw} https://doi.org/{other['DOI']}")
            core.assess_references([ref])
            text = " ".join(c["text"] for c in ref["checks"])
            if not re.search({"doi": "different paper|differ", "year": "Year differs", "authors": "Authors differ|different paper"}[what], text):
                missed.append((what, raw[:200], text))
    assert len(missed) <= 5, missed  # of 180


# ---------------- how a document is read ----------------

REFS = ["Smith, J., & Lee, K. (2019). Wind loads on tall towers in winter. Wind Letters, 4(2), 11-20.",
        "de Vries, A. (2020). Soil moisture and the growth of maize roots. Soil Journal, 8, 101-119.",
        "World Health Organization. (2016). Global report on clean water. WHO Press.",
        "Çelik, Ö., & Aydın, B. (2021). Urban heat in coastal cities of Anatolia. City Climate, 12, 5-19."]


def doc(tmp_path, body, refs=REFS, heading="References", after=()):
    d = docx.Document()
    d.add_paragraph("Introduction", style="Heading 1")
    for t in body:
        d.add_paragraph(t)
    d.add_paragraph(heading)
    for t in [*refs, *after]:
        d.add_paragraph(t)
    path = str(tmp_path / "d.docx")
    d.save(path)
    return path, d


ALL = "Known (Smith & Lee, 2019; de Vries, 2020; World Health Organization, 2016; Çelik & Aydın, 2021)."


def issues(path):
    r = doccheck.check(path, offline=True)
    return r, [i["text"] for i in r["citation_issues"] if i["level"] != "info"]


@pytest.mark.parametrize("heading", ["REFERENCES", "7. References", "Literaturverzeichnis", "Références bibliographiques", "Bibliografía", "Referências", "Kaynakça",
                                     "Список литературы", "参考文献", "References cited", "List of references", "VI. Bibliography"])
def test_the_list_is_found_under_any_usual_heading(tmp_path, heading):
    r, said_ = issues(doc(tmp_path, [ALL], heading=heading)[0])
    assert len(r["refs"]) == 4 and said_ == []


def test_a_reference_over_several_paragraphs_is_one(tmp_path):
    refs = [REFS[0], "https://doi.org/10.1234/wind.1", REFS[1], "doi: 10.1234/soil.2", *REFS[2:]]
    path, _ = doc(tmp_path, [ALL], refs, after=["Table 1. Heat by district, 2019 to 2021, in the three cities studied here", "Figure 2: Water use in 2016"])
    r, said_ = issues(path)
    assert [x["csl"].get("DOI") for x in r["refs"]] == ["10.1234/wind.1", "10.1234/soil.2", None, None] and said_ == []


def test_words_in_brackets_that_are_not_citations(tmp_path):
    body = [ALL, "It fell (March 2020), again (COVID-19, 2020), (Table 2, 2019) and (Spring 2021), in 2012 (2012), Germany (2015), (SPSS, version 26, 2019)."]
    r, said_ = issues(doc(tmp_path, body)[0])
    assert said_ == [] and all(x["cited"] for x in r["refs"])
    r, said_ = issues(doc(tmp_path, [*body, "But others disagree (Okafor, 2018)."])[0])  # a real one still counts
    assert len(said_) == 1 and "Okafor" in said_[0]


def test_numbers_in_brackets_that_are_not_citations(tmp_path):
    refs = [f"[{i}] {t}" for i, t in enumerate(REFS, 1)]
    body = ["Found before [1], [2-4]. Scaled to the range [0, 1] or between [2, 9], since [2019], as x[7] and in [100] of cases."]
    r, said_ = issues(doc(tmp_path, body, refs)[0])
    assert said_ == [] and all(x["cited"] for x in r["refs"])
    r, said_ = issues(doc(tmp_path, [*body, "Also shown elsewhere [6]."], refs)[0])
    assert len(said_) == 1 and "[6]" in said_[0]


def test_raised_numbers_that_are_not_citations(tmp_path):
    refs = [f"{i}. {t}" for i, t in enumerate(REFS, 1)]
    path, d = doc(tmp_path, [], refs)
    first = d.paragraphs[0]
    for text, up in (("Ana Ruiz", "1"), ("Seen before", "1,2"), ("and again", "3"), ("over 40 km", "2"), ("near 10", "4"), ("with ", "13")):
        p = first.insert_paragraph_before(text) if text == "Ana Ruiz" else d.paragraphs[2].insert_paragraph_before(text)
        p.add_run(up).font.superscript = True
        p.add_run("C dating" if up == "13" else ".")
    d.save(path)
    r, said_ = issues(path)
    assert [x["cited"] for x in r["refs"]] == [True, True, True, False] and said_ == ["In the list but never cited: [4]"]


def test_citations_in_notes_and_tracked_changes(tmp_path):
    from docx.opc.constants import RELATIONSHIP_TYPE as RT
    from docx.opc.packuri import PackURI
    from docx.opc.part import Part
    path, d = doc(tmp_path, ["Known (Smith & Lee, 2019)."])
    xml = f'<w:footnotes {nsdecls("w")}><w:footnote w:id="1"><w:p><w:r><w:t>See de Vries (2020).</w:t></w:r></w:p></w:footnote></w:footnotes>'
    d.part.relate_to(Part(PackURI("/word/footnotes.xml"), "application/vnd.openxmlformats-officedocument.wordprocessingml.footnotes+xml", xml.encode(), d.part.package), RT.FOOTNOTES)
    p = d.paragraphs[1]._p
    for tag, text in (("w:ins", " New (World Health Organization, 2016; Çelik & Aydın, 2021)."), ("w:del", " Old (Okafor, 2018).")):
        el = OxmlElement(tag)
        t = "w:delText" if tag == "w:del" else "w:t"
        el.append(parse_xml(f'<w:r {nsdecls("w")}><{t} xml:space="preserve">{html.escape(text)}</{t}></w:r>'))
        p.append(el)
    d.save(path)
    r, said_ = issues(path)
    assert said_ == [] and all(x["cited"] for x in r["refs"])


def test_a_reference_put_in_with_tracked_changes_is_read(tmp_path):
    path, d = doc(tmp_path, [ALL])
    p = next(p for p in d.paragraphs if p.text.startswith("World"))._p
    ins, runs = OxmlElement("w:ins"), p.findall(qn("w:r"))
    runs[0].addprevious(ins)
    for x in runs:
        ins.append(x)
    d.save(path)
    r, said_ = issues(path)
    assert len(r["refs"]) == 4 and said_ == []


def test_papers_that_only_look_alike_are_not_duplicates():
    def ref(n, title, year, who, doi=None):
        c = {"title": title, "issued": {"date-parts": [[year]]}, "author": [{"family": who}]}
        return {"number": n, "csl": {**c, "DOI": doi} if doi else c}
    apart = [ref(1, "Introduction", 2019, "Smith"), ref(2, "Introduction", 2019, "Lee"), ref(3, "World energy outlook 2019", 2019, "IEA"),
             ref(4, "World energy outlook 2020", 2020, "IEA"), ref(5, "Urban heat in coastal cities", 2015, "Çelik"), ref(6, "Urban heat in coastal cities", 2021, "Okafor"),
             ref(7, "Wind loads, part 1", 2018, "Smith", "10.1234/a"), ref(8, "Wind loads, part 2", 2018, "Smith", "10.1234/b")]
    assert doccheck._duplicates(apart) == []
    twice = [ref(1, "Urban heat in coastal cities of Anatolia", 2021, "Çelik"), ref(2, "Urban Heat in Coastal Cities of Anatolia.", 2021, "Celik", "10.1234/c")]
    assert [d["numbers"] for d in doccheck._duplicates(twice)] == [[1, 2]]


def test_links_cut_by_a_line_end():
    assert doccheck._join("https://doi.org/10.1016/j.", "energy.2019.01.002") == "https://doi.org/10.1016/j.energy.2019.01.002"
    assert doccheck._join("https://doi.org/10.2514/6.2008-", "1306") == "https://doi.org/10.2514/6.2008-1306"
    assert doccheck._join("Some applica-", "tions of") == "Some applications of"
    assert doccheck._join("the years 2010-", "2015") == "the years 2010-2015"
    assert doccheck._join("https://doi.org/10.1016/j.energy.2019.01.002", "Smith, J.").endswith("002 Smith, J.")
    assert core.doi_joined("10.1016/j", "Wind. https://doi.org/10.1016/j. energy.2019.01.002") == ["10.1016/j.energy.2019.01.002"]
