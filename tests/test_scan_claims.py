"""What the check of a document claims must be true: no paper called a duplicate because two programs cite it, and
nothing "corrected" that was right (or only written another way)."""
import docx
import pytest

import citrello_core as core
import docconvert
import doccheck
import library
from test_doccheck import _mendeley_cite_citation
from test_docconvert import PKG, _cc


def paper(n, **more):
    return {"id": f"long-{n}", "type": "article-journal", "title": f"Wind farms and their costs, part {'abcdefgh'[n]}",
            "author": [{"family": "Berg" + "abcdefgh"[n], "given": "Jan"}], "container-title": "Journal of Wind",
            "issued": {"date-parts": [[2010 + n]]}, "DOI": f"10.1234/wind.{n}", **more}


@pytest.fixture(autouse=True)
def lib(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "HOME", str(tmp_path / "lib"))


def write(path, cites, listed):
    d = docx.Document()
    for el in cites:
        d.add_paragraph("Costs fell ")._p.append(el)
    d.add_heading("References", level=1)
    for i, c in enumerate(listed, 1):
        d.add_paragraph(f"[{i}] J. {c['author'][0]['family']}, \u201c{c['title']},\u201d {c['container-title']}, {core.year_of(c)}. doi: {c['DOI']}")
    d.save(str(path))
    return str(path)


def own(c, key):
    return _cc([(key, c)], "[x]")


def other(c):
    return _mendeley_cite_citation([c], "[x]")


def test_a_half_converted_document_has_no_false_duplicates(tmp_path):
    papers = [paper(i) for i in range(5)]
    messy = dict(papers[1], DOI=papers[1]["DOI"] + ";PAGE:STRING:ARTICLE")   # as an importer spoiled it
    cites = [own(p, f"key-{i}") for i, p in enumerate(papers[:4])] + [other(papers[0]), other(messy), other(papers[4])]
    path = write(tmp_path / "half.docx", cites, papers)
    rep = doccheck.check(path, offline=True)
    assert len(rep["refs"]) == 5 and rep["duplicates"] == []
    assert not any("Listed twice" in c["text"] for r in rep["refs"] for c in r["checks"])
    plan, _ = docconvert.make_plan(path, rep)
    assert plan.ident_key["long-0"] == plan.ident_key["key-0"] == "key-0"       # both are the same paper from now on
    fixes = docconvert.fixes(plan)
    assert fixes["merged"] == fixes["others"]["merged"] == 0 and fixes["list"] == []


def test_a_paper_really_listed_twice_is_still_found(tmp_path):
    a, b = paper(0), paper(1)
    twice = dict(a, id="long-0-again")
    # in one program, and shown twice in the list
    rep = doccheck.check(write(tmp_path / "a.docx", [other(a), other(b), other(twice)], [a, b, a]), offline=True)
    assert len(rep["refs"]) == 3 and [d["numbers"] for d in rep["duplicates"]] == [[1, 3]]
    # from two programs, and shown twice in the list
    rep = doccheck.check(write(tmp_path / "b.docx", [own(a, "k"), other(b), other(twice)], [a, b, a]), offline=True)
    assert len(rep["duplicates"]) == 1


def test_two_papers_with_one_title_stay_two(tmp_path):
    a = paper(0)
    b = dict(a, id="long-b", DOI="10.9999/other", author=[{"family": "Someone", "given": "Else"}])
    rep = doccheck.check(write(tmp_path / "c.docx", [own(a, "k"), other(a), other(b)], [a, b]), offline=True)
    assert len(rep["refs"]) == 2 and rep["duplicates"] == []


RECORD = {"DOI": "10.1234/x", "type": "journal-article", "title": ["Self\u2010tracking &amp; planar"], "container-title": ["Optics Express"],
          "author": [{"family": "Berg", "given": "Jan"}], "volume": "25", "issue": "01", "page": "20503",
          "issued": {"date-parts": [[2016, 11, 15]]}, "published-online": {"date-parts": [[2016, 11, 15]]},
          "published-print": {"date-parts": [[2017, 1]]}}
MINE = {"type": "article-journal", "title": "Self-Tracking & Planar", "container-title": "Optics Express", "DOI": "https://doi.org/10.1234/X",
        "author": [{"family": "Berg", "given": "Jan"}], "volume": "25", "issue": "1", "page": "20503\u201320522",
        "issued": {"date-parts": [[2017]]}}


def changes(typed, record=RECORD):
    return doccheck._changes(typed, core.keep_right(typed, core.crossref_to_csl(record), core.crossref_meta(record)))


def test_the_same_details_written_another_way_are_not_corrections():
    assert core.year_of(core.crossref_to_csl(RECORD)) == "2017"                    # the volume's year, not the online date
    assert changes(MINE) == []
    assert changes(dict(MINE, issued={"date-parts": [[2016]]})) == []             # online first: right too
    kept = core.keep_right(MINE, core.crossref_to_csl(RECORD), core.crossref_meta(RECORD))
    assert kept["page"] == "20503\u201320522"                                      # never shortened to its first page
    jpe = dict(RECORD, page="1-12")
    assert changes(dict(MINE, page="035502"), jpe) == []                          # an article number
    letters = dict(RECORD, **{"container-title": ["Applied Physics Letters"]})
    assert changes(dict(MINE, **{"container-title": "Appl. Phys. Lett."}), letters) == []
    meeting = dict(RECORD, type="proceedings-article", **{"container-title": ["2016 IEEE 43rd Solar Conference (SC)"]})
    assert changes(dict(MINE, **{"container-title": "Conference Record of the IEEE Solar Conference"}), meeting) == []


def test_real_mistakes_are_still_corrected_and_say_what_changes():
    assert changes(dict(MINE, issued={"date-parts": [[2012]]})) == ["year corrected (2012 \u2192 2017)"]
    assert changes(dict(MINE, page="99\u2013104")) == ["pages corrected (99\u2013104 \u2192 20503)"]
    for junk in ("Optics Express, Vol. 25, Issue 1, pp. 20503-20522", "Optics Express 2017 25:1", "https://doi.org/10.1234/x"):
        assert changes(dict(MINE, **{"container-title": junk})) == [f"journal corrected ({junk} \u2192 Optics Express)"]
    assert changes(dict(MINE, **{"container-title": "Nature"})) == ["journal corrected (Nature \u2192 Optics Express)"]
    assert changes(dict(MINE, DOI="10.1234/x;PAGE:STRING:ARTICLE"))[0].startswith("DOI corrected")


def test_a_web_page_with_its_link_and_date_opened_needs_nothing(tmp_path):
    page = {"id": "w", "type": "webpage", "title": "Key findings", "URL": "https://example.org/x", "accessed": {"date-parts": [[2026, 7, 23]]}}
    d = docx.Document()
    d.add_paragraph("See ")._p.append(other(page))
    path = str(tmp_path / "w.docx")
    d.save(path)
    plan, _ = docconvert.make_plan(path, doccheck.check(path, offline=True))
    assert not any("No date" in n["text"] or "No author" in n["text"] for n in docconvert.notes(plan))


def test_a_paragraph_goes_back_without_the_documents_web_settings(tmp_path):
    a = paper(0)
    path = write(tmp_path / "s.docx", [other(a)], [a])
    plan, _ = docconvert.make_plan(path, doccheck.check(path, offline=True))
    from lxml import etree
    p = etree.tostring(docx.Document(path).element.body[0], encoding="unicode")
    pkg = PKG.format(p)
    ns = "http://schemas.microsoft.com/office/2006/xmlPackage"
    extra = f'<pkg:part xmlns:pkg="{ns}" pkg:name="/word/webSettings.xml"><pkg:xmlData>' + "<x/>" * 1000 + "</pkg:xmlData></pkg:part>"
    out, n = docconvert.convert_ooxml(plan, pkg.replace("</pkg:package>", extra + "</pkg:package>"))
    assert n == 1 and "webSettings" not in out and "Costs fell" in out
