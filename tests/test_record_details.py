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
