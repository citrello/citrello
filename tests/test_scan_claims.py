"""What the check of a document claims must be true: no paper called a duplicate because two programs cite it, and
nothing "corrected" that was right (or only written another way)."""
import base64
import json

import docx
import pytest
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls

import citrello_core as core
import doccheck
import library
from test_doccheck import _mendeley_cite_citation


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


def own(c, key):  # a citation made with Citrello for Word
    payload = {"citationID": key, "citationItems": [{"id": key, "itemData": dict(c, id=key)}], "properties": {"noteIndex": 0}}
    tag = "CITRELLO_CITATION_v1_" + base64.b64encode(json.dumps(payload).encode()).decode()
    return parse_xml(f'<w:sdt {nsdecls("w")}><w:sdtPr><w:tag w:val="{tag}"/></w:sdtPr><w:sdtContent><w:r><w:t>[x]</w:t></w:r></w:sdtContent></w:sdt>')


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


RECORD = {"DOI": "10.1234/x", "type": "journal-article", "title": ["Self\u2010tracking &amp; planar"], "container-title": ["Wind Letters"],
          "author": [{"family": "Berg", "given": "Jan"}], "volume": "9", "issue": "01", "page": "1201",
          "issued": {"date-parts": [[2016, 11, 15]]}, "published-online": {"date-parts": [[2016, 11, 15]]},
          "published-print": {"date-parts": [[2017, 1]]}}
MINE = {"type": "article-journal", "title": "Self-Tracking & Planar", "container-title": "Wind Letters", "DOI": "https://doi.org/10.1234/X",
        "author": [{"family": "Berg", "given": "Jan"}], "volume": "9", "issue": "1", "page": "1201\u20131215",
        "issued": {"date-parts": [[2017]]}}


def changes(typed, record=RECORD):
    return doccheck._changes(typed, core.keep_right(typed, core.crossref_to_csl(record), core.crossref_meta(record)))


def test_the_same_details_written_another_way_are_not_corrections():
    assert core.year_of(core.crossref_to_csl(RECORD)) == "2017"                    # the volume's year, not the online date
    assert changes(MINE) == []
    assert changes(dict(MINE, issued={"date-parts": [[2016]]})) == []             # online first: right too
    kept = core.keep_right(MINE, core.crossref_to_csl(RECORD), core.crossref_meta(RECORD))
    assert kept["page"] == "1201\u20131215"                                      # never shortened to its first page
    jpe = dict(RECORD, page="1-12")
    assert changes(dict(MINE, page="012345"), jpe) == []                          # an article number
    letters = dict(RECORD, **{"container-title": ["Applied Physics Letters"]})
    assert changes(dict(MINE, **{"container-title": "Appl. Phys. Lett."}), letters) == []
    meeting = dict(RECORD, type="proceedings-article", **{"container-title": ["2016 IEEE 43rd Solar Conference (SC)"]})
    assert changes(dict(MINE, **{"container-title": "Conference Record of the IEEE Solar Conference"}), meeting) == []


def test_real_mistakes_are_still_corrected_and_say_what_changes():
    assert changes(dict(MINE, issued={"date-parts": [[2012]]})) == ["year corrected (2012 \u2192 2017)"]
    assert changes(dict(MINE, page="99\u2013104")) == ["pages corrected (99\u2013104 \u2192 1201)"]
    for junk in ("Wind Letters, Vol. 9, Issue 1, pp. 1201-1215", "Wind Letters 2017 9:1", "https://doi.org/10.1234/x"):
        assert changes(dict(MINE, **{"container-title": junk})) == [f"journal corrected ({junk} \u2192 Wind Letters)"]
    assert changes(dict(MINE, **{"container-title": "Nature"})) == ["journal corrected (Nature \u2192 Wind Letters)"]
    assert changes(dict(MINE, DOI="10.1234/x;PAGE:STRING:ARTICLE"))[0].startswith("DOI corrected")
