"""What a citation's record has, what the check says about it and what the reference list prints must agree."""
import docx
import pytest

import citeformat
import citrello_core as core
import docconvert
import doccheck
import library
from test_doccheck import _mendeley_cite_citation


def person(family, given="", particle=""):  # as Mendeley Cite stores a name
    return {"family": family, "given": given, "parse-names": False, "dropping-particle": "", "non-dropping-particle": particle}


REPORT = {"id": "a", "type": "webpage", "title": "Annual report on wind", "container-title": "IEA", "URL": "https://iea.org/x",
          "accessed": {"date-parts": [[2024, 3, 5]]}}
BERG = {"id": "b", "type": "article-journal", "title": "Something nice", "author": [person("Berg", "Jan", "van der"), person("Li", "Bo")],
        "issued": {"date-parts": [["2011"]]}, "container-title": "Journal of things"}
SPRING = {"id": "c", "type": "article-journal", "title": "Year as text", "author": [person("Vareilles", "B")],
          "issued": {"literal": "Spring 2018"}, "container-title": "Journal of things"}
PATENT = {"id": "d", "type": "patent", "title": "A solar cell", "author": [person("Green", "M")], "issued": {"date-parts": [[1999]]}}
EDITED = {"id": "e", "type": "book", "title": "A handbook", "editor": [person("Hill", "A")], "issued": {"date-parts": [[2015]]}, "publisher": "Wiley"}


@pytest.fixture
def checked(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "HOME", str(tmp_path / "lib"))
    d = docx.Document()
    for v in (REPORT, BERG, SPRING, PATENT, EDITED):
        d.add_paragraph("See ")._p.append(_mendeley_cite_citation([v], "[x]"))
    path = str(tmp_path / "x.docx")
    d.save(path)
    report = doccheck.check(path, offline=True)
    return report, docconvert.make_plan(path, report)[0]


def test_what_the_check_says(checked):
    said = {r["manager_id"]: [c["text"] for c in r["checks"]] for r in checked[0]["refs"]}
    assert any("5 Mar 2024, is the day it was opened" in t for t in said["a"])   # the list shows that date
    assert any(t.startswith("No author: the name in the list, IEA,") for t in said["a"])
    assert not any("No date" in t for t in said["c"])                            # "Spring 2018" is a date
    assert said["d"] == [] and said["e"] == []                                   # no DOI is normal; an editor is somebody


def test_names_keep_their_particle_in_the_text_and_the_list(checked):
    plan = checked[1]
    key = next(k for k, c in plan.csl.items() if c["title"] == "Something nice")
    for details in (plan.csl[key], BERG):  # BERG: a document converted before this was fixed
        r = citeformat.Renderer("apa", {key: details})
        i = r.add([{"key": key}])
        assert r.render(i) == "(van der Berg &amp; Li, 2011)"
        assert r.bibliography()[0].startswith("van der Berg, J., &amp; Li, B. (2011).")
    assert core.trim_csl(BERG)["author"][0] == {"family": "van der Berg", "given": "Jan"}  # and in the library
    assert core.whole_names([person("van der Berg", "Jan", "van der")])[0]["family"] == "van der Berg"
    assert core.whole_names([person("Arc", "J", "d'")])[0]["family"] == "d'Arc"


def test_a_title_in_the_authors_place_is_printed_once():
    r = citeformat.Renderer("apa", {"a": REPORT, "c": SPRING})
    r.add([{"key": "a"}, {"key": "c"}])
    first = next(e for e in r.bibliography() if "Annual" in e)
    assert first.count("Annual report on wind") == 1 and "(n.d.). IEA. Retrieved March 5, 2024" in first
    assert "Year as text" in "".join(r.bibliography())


def undated(doi, title, book, family="Eskenazi"):  # Crossref's record of an older IEEE conference paper: an empty date
    return {"DOI": doi, "type": "proceedings-article", "title": [title], "container-title": [book], "issued": {"date-parts": [[None]]},
            "created": {"date-parts": [[2003, 10, 31]]}, "author": [{"family": family, "given": "M."}]}


SCARLET = undated("10.1109/iecec.1997.658216", "SCARLET development, fabrication, and testing for the Deep Space 1 spacecraft",
                  "IECEC-97 Proceedings of the Thirty-Second Intersociety Energy Conversion Engineering Conference (Cat. No.97CH6203)", "Murphy")
CELLSAVER = undated("10.1109/pvsc.2002.1190734", "Design, analysis &amp; testing of the CellSaver concentrator for spacecraft solar arrays",
                    "Conference Record of the Twenty-Ninth IEEE Photovoltaic Specialists Conference, 2002.")
OTHER = undated("10.5555/x.77", "A paper of an undated conference", "Proceedings of the Solar Meeting")


def test_a_publisher_record_without_a_date():
    assert [core.year_of(core.crossref_to_csl(m)) for m in (SCARLET, CELLSAVER, OTHER)] == ["1997", "2002", ""]
    assert core.year_of(core.with_year({"type": "article-journal", "container-title": "Vision 2020"})) == ""  # a journal's name isn't a date


def test_the_years_in_a_document_stay_when_crossref_has_none(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "HOME", str(tmp_path / "lib"))
    records = {m["DOI"]: m for m in (SCARLET, CELLSAVER, OTHER)}

    def lookup(url, headers=None, *a, **k):
        import urllib.parse
        return {"message": records[urllib.parse.unquote(url.split("/works/")[1])]}, {}
    monkeypatch.setattr(core, "http_json", lookup)
    d = docx.Document()
    for m, year in ((SCARLET, 1997), (CELLSAVER, None), (OTHER, 2011)):
        csl = dict(core.crossref_to_csl(m), id=m["DOI"])
        csl.pop("issued", None)
        if year:
            csl["issued"] = {"date-parts": [[year]]}
        d.add_paragraph("See ")._p.append(_mendeley_cite_citation([csl], "[x]"))
    path = str(tmp_path / "x.docx")
    d.save(path)
    report = doccheck.check(path)
    assert [core.year_of(r["csl"]) for r in report["refs"]] == ["1997", "2002", "2011"]
    assert not [c["text"] for r in report["refs"] for c in r["checks"] if "date" in c["text"] or "Year" in c["text"]]


def test_a_library_that_lost_the_year_gets_it_back(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "HOME", str(tmp_path))
    bare = {k: v for k, v in core.crossref_to_csl(CELLSAVER).items() if k != "issued"}
    other = core.crossref_to_csl(OTHER)
    with library.editing() as data:
        for csl in (bare, other):
            data["items"].append({"id": csl["DOI"], "key": csl["DOI"][-4:], "csl": csl, "projects": []})
    assert [core.year_of(i["csl"]) for i in library.load()["items"]] == ["2002", ""]
    with library.editing() as data:  # the same paper from a document that has its year
        library.add_csl(data, dict(other, issued={"date-parts": [[2011]]}))
    assert core.year_of(library.load()["items"][1]["csl"]) == "2011"
