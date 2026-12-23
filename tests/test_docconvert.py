"""Turning a document's citations (Zotero, Mendeley, EndNote, typed...) into Citrello for Word's citations."""
import base64
import json

import docx
import pytest
from docx.oxml.ns import qn
from lxml import etree

import doccheck
import docconvert
import library
from test_doccheck import TOPHAM, VETTERS, add_field, csl_field, make_mendeley_cite_doc

PKG = ('<pkg:package xmlns:pkg="http://schemas.microsoft.com/office/2006/xmlPackage"><pkg:part pkg:name="/word/document.xml" '
       'pkg:contentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"><pkg:xmlData>'
       '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>{}</w:body></w:document>'
       '</pkg:xmlData></pkg:part></pkg:package>')


@pytest.fixture
def lib(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "HOME", str(tmp_path / "lib"))


def word_ooxml(path, target):
    """What Word's paragraph.getOoxml() gives for the plan's target paragraph."""
    paras = docconvert.body_paras(docx.Document(path).element.body)
    same = [p for p in paras if docconvert.sig(docconvert.para_text(p)) == target["sig"]]
    return PKG.format(etree.tostring(same[target["nth"]], encoding="unicode"))


def citations(ooxml):
    """[(shown text, [keys], [items])] of the Citrello citations in converted XML."""
    root = etree.fromstring(ooxml.encode())
    out = []
    for sdt in root.iter(qn("w:sdt")):
        tag = sdt.find(qn("w:sdtPr") + "/" + qn("w:tag")).get(qn("w:val"))
        assert tag.startswith("CITRELLO_CITATION_v1_")
        payload = json.loads(base64.b64decode(tag[len("CITRELLO_CITATION_v1_"):]))
        text = "".join(t.text or "" for t in sdt.iter(qn("w:t")))
        out.append((text, [ci["id"] for ci in payload["citationItems"]], payload["citationItems"]))
    return out


def text_of(ooxml):
    return "".join(t.text or "" for t in etree.fromstring(ooxml.encode()).iter(qn("w:t")))


def test_zotero_fields_become_citrello_citations(tmp_path, lib):
    dup = dict(TOPHAM, id="t2", title=TOPHAM["title"] + ".")  # the same paper saved twice in Zotero
    with library.editing() as data:  # Topham is in the library: its citation uses the library's key
        library.add_csl(data, dict(TOPHAM), key="topham-lib")
    d = docx.Document()
    p = d.add_paragraph("Decommissioning is costly ")
    add_field(p, csl_field([TOPHAM], zotero=True), "(Topham, 2017)")
    p.add_run(" today.")
    p = d.add_paragraph("And reviewed ")
    add_field(p, csl_field([VETTERS, dup], zotero=True), "(Vetters, 2024; Topham, 2017)")
    d.add_heading("References", level=1)
    d.add_paragraph("Topham, E. (2017). Sustainable decommissioning of an offshore wind farm.")
    d.add_paragraph("Vetters, J. (2024). Sailing through end-of-life challenges.")
    path = str(tmp_path / "zotero.docx")
    d.save(path)
    rep = doccheck.check(path, offline=True)
    plan, summary = docconvert.make_plan(path, rep)
    assert summary["citations"] == 2 and summary["by"] == {"Zotero": 2} and summary["already"] == 0
    assert [t["count"] for t in summary["paragraphs"]] == [1, 1]
    bib = summary["bibliography"]
    assert bib["kind"] == "paragraphs" and bib["count"] == 2 and bib["first"]["sig"].startswith("topham")

    out, n = docconvert.convert_ooxml(plan, word_ooxml(path, summary["paragraphs"][0]))
    assert n == 1 and text_of(out) == "Decommissioning is costly (Topham, 2017) today."   # the text stays
    assert "instrText" not in out and "fldChar" not in out                              # the field is gone
    [(shown, keys, items)] = citations(out)
    assert shown == "(Topham, 2017)" and keys == ["topham-lib"]
    out, n = docconvert.convert_ooxml(plan, word_ooxml(path, summary["paragraphs"][1]))
    [(shown, keys, items)] = citations(out)
    assert keys == ["Vetters2024", "topham-lib"]                                       # the duplicate is merged
    assert items[0]["itemData"]["title"].startswith("Sailing through") and items[0]["itemData"]["id"] == "Vetters2024"


def test_typed_numeric_citations(tmp_path, lib):
    d = docx.Document()
    d.add_paragraph("Costs are high [1], recycling is hard [2] and see also [5].")
    d.add_heading("References", level=1)
    d.add_paragraph("[1] Topham, E. and McMillan, D. (2017). Sustainable decommissioning of an offshore wind farm. "
                    "Renewable Energy, 102, pp.470-480.")
    d.add_paragraph("[2] Vetters, J., Thomassen, G. and Van Passel, S. (2024) 'Sailing through end-of-life challenges: "
                    "A comprehensive review for offshore wind', Renewable and Sustainable Energy Reviews, 199, 114486.")
    path = str(tmp_path / "typed.docx")
    d.save(path)
    rep = doccheck.check(path, offline=True)
    plan, summary = docconvert.make_plan(path, rep)
    assert summary["citations"] == 2 and summary["by"] == {"typed by hand": 2}
    assert any("[5]" in n for n in summary["notes"])                       # not in the list: left as typed
    assert summary["bibliography"]["count"] == 2
    out, n = docconvert.convert_ooxml(plan, word_ooxml(path, summary["paragraphs"][0]))
    assert n == 2 and text_of(out) == "Costs are high [1], recycling is hard [2] and see also [5]."
    cits = citations(out)
    assert [c[0] for c in cits] == ["[1]", "[2]"] and cits[0][1] == ["Topham2017"] and cits[1][1] == ["Vetters2024"]


def test_author_year_typed_citations_keep_the_name_in_the_sentence(tmp_path, lib):
    d = docx.Document()
    d.add_paragraph("Topham and McMillan (2017) show costs are high (Vetters et al., 2024, p. 5).")
    d.add_heading("References", level=1)
    d.add_paragraph("Topham, E. and McMillan, D. (2017). Sustainable decommissioning of an offshore wind farm. "
                    "Renewable Energy, 102, 470-480.")
    d.add_paragraph("Vetters, J., Thomassen, G. and Van Passel, S. (2024). Sailing through end-of-life challenges. "
                    "Renewable and Sustainable Energy Reviews, 199, 114486.")
    path = str(tmp_path / "ay.docx")
    d.save(path)
    rep = doccheck.check(path, offline=True)
    plan, summary = docconvert.make_plan(path, rep)
    assert summary["citations"] == 2
    out, _ = docconvert.convert_ooxml(plan, word_ooxml(path, summary["paragraphs"][0]))
    cits = citations(out)
    assert cits[0][0] == "(2017)" and cits[0][2][0]["suppress-author"] is True          # "Topham and McMillan (2017)"
    assert cits[1][0] == "(Vetters et al., 2024, p. 5)" and cits[1][2][0]["locator"] == "5"


def test_mendeley_cite_endnote_and_markers(tmp_path, lib):
    path = str(tmp_path / "mc.docx")
    make_mendeley_cite_doc(path)
    rep = doccheck.check(path, offline=True)
    plan, summary = docconvert.make_plan(path, rep)
    assert summary["by"] == {"Mendeley Cite": 2} and summary["bibliography"] == {"kind": "cc", "tag": "MENDELEY_BIBLIOGRAPHY"}
    out, n = docconvert.convert_ooxml(plan, word_ooxml(path, summary["paragraphs"][0]))
    assert n == 2 and "MENDELEY_CITATION" not in out and len(citations(out)) == 2
    assert "Citrello citation" in out

    with library.editing() as data:
        library.add_csl(data, dict(VETTERS), key="Vetters2024")
    d = docx.Document()
    p = d.add_paragraph("EndNote cites ")
    add_field(p, "ADDIN EN.CITE <EndNote><Cite><RecNum>12</RecNum><record><rec-number>12</rec-number><titles><title>"
                 "Sustainable decommissioning of an offshore wind farm</title></titles><contributors><authors><author>"
                 "Topham, Eva</author></authors></contributors><dates><year>2017</year></dates></record></Cite></EndNote>",
              "(Topham, 2017)")
    d.add_paragraph("Claude wrote this [@Vetters2024, p. 3].")
    path = str(tmp_path / "en.docx")
    d.save(path)
    rep = doccheck.check(path, offline=True)
    plan, summary = docconvert.make_plan(path, rep)
    assert summary["by"] == {"EndNote": 1, "[@Key] markers": 1}
    out, _ = docconvert.convert_ooxml(plan, word_ooxml(path, summary["paragraphs"][0]))
    assert citations(out)[0][0] == "(Topham, 2017)"
    out, _ = docconvert.convert_ooxml(plan, word_ooxml(path, summary["paragraphs"][1]))
    [(shown, keys, items)] = citations(out)
    assert shown == "[@Vetters2024, p. 3]" and keys == ["Vetters2024"] and items[0]["locator"] == "3"


def test_citrello_citations_are_left_alone(tmp_path, lib):
    d = docx.Document()
    p = d.add_paragraph("Already ")
    add_field(p, csl_field([TOPHAM]), "(Topham, 2017)")  # the web app's own field (Mendeley-compatible)
    path = str(tmp_path / "web.docx")
    d.save(path)
    rep = doccheck.check(path, offline=True)
    plan, summary = docconvert.make_plan(path, rep)
    out, n = docconvert.convert_ooxml(plan, word_ooxml(path, summary["paragraphs"][0]))
    converted = docx.Document(path)
    pkg = PKG.format(etree.tostring(converted.element.body.find(qn("w:p")), encoding="unicode"))
    once, _ = docconvert.convert_ooxml(plan, pkg)
    again, n2 = docconvert.convert_ooxml(plan, PKG.format(etree.tostring(
        etree.fromstring(once.encode()).find(".//" + qn("w:p")), encoding="unicode")))
    assert n2 == 0 and len(citations(again)) == 1                                   # converting twice changes nothing
    assert summary["by"] == {"Mendeley Desktop or Citrello": 1}
    with pytest.raises(ValueError):
        docconvert.convert_ooxml(plan, "<not xml")


def _cc(items, shown):
    from xml.sax.saxutils import escape
    from docx.oxml import parse_xml
    from docx.oxml.ns import nsdecls
    tag = docconvert.payload_tag([{"id": k, "itemData": dict(c, id=k)} for k, c in items])
    return parse_xml(f'<w:sdt {nsdecls("w")}><w:sdtPr><w:tag w:val="{tag}"/></w:sdtPr>'
                     f'<w:sdtContent><w:r><w:t>{escape(shown)}</w:t></w:r></w:sdtContent></w:sdt>')


def test_fixes_and_notes_for_a_document_with_citrello_citations(tmp_path, lib, monkeypatch):
    """Already Citrello's: "Fix them" corrects details found online and merges the same paper listed twice (keeping
    the citations' own keys); what only the writer can fix becomes notes placed on the citation or the text."""
    old = dict(TOPHAM, issued={"date-parts": [[2016]]})            # the year was wrong in the document
    dup = dict(TOPHAM, title=TOPHAM["title"] + ".")                 # the same paper under another key
    d = docx.Document()
    d.add_paragraph("Costs are high ")._p.append(_cc([("topham-a", old)], "(Topham, 2016)"))
    p = d.add_paragraph("Reviews agree ")
    p._p.append(_cc([("topham-b", dup), ("vetters", VETTERS)], "(Topham, 2016; Vetters, 2024)"))
    d.add_paragraph("Claude wrote this [@Nobody2020].")
    path = str(tmp_path / "own.docx")
    d.save(path)

    def lookup(raw, typed, email=None):  # Crossref: Topham's real year; Vetters not found
        if (typed.get("DOI") or "") == TOPHAM["DOI"]:
            return dict(TOPHAM), "crossref", {}
        return None, None, {"not_found": True}
    monkeypatch.setattr(doccheck.core, "crossref_lookup", lookup)
    rep = doccheck.check(path)
    plan, summary = docconvert.make_plan(path, rep)
    assert summary["citations"] == 0 and summary["already"] == 2   # [@Nobody2020] isn't in the library: nothing to convert

    f = docconvert.fixes(plan)
    assert f["changes"]["topham-a"]["into"] == "topham-a" and "year corrected (2016 → 2017)" in f["changes"]["topham-a"]["what"]
    assert f["changes"]["topham-a"]["csl"]["issued"] == {"date-parts": [[2017]]}
    assert f["changes"]["topham-b"]["into"] == "topham-a" and "merged with the same paper" in f["changes"]["topham-b"]["what"]
    assert "vetters" not in f["changes"] and f["merged"] == 1 and f["corrected"] == 1
    assert f["others"] == {"corrected": 0, "merged": 0}
    said = [x["what"] for x in f["list"]]                                # before anything is changed
    assert any("listed 2 times" in w for w in said) and any("year to correct (2016 → 2017)" in w for w in said)

    notes = docconvert.notes(plan)
    marker = [n for n in notes if n["at"] == {"kind": "search", "text": "[@Nobody2020"}]
    assert marker and "isn't in your library" in marker[0]["text"]
    assert not any("listed more than once" in n["text"] or "Listed twice" in n["text"] for n in notes)  # Fix them does it


def test_plan_says_where_each_citation_is_and_adds_the_papers(tmp_path, lib):
    """For the Word panel: a click on a citation finds its papers, and the papers go to the library under the keys the
    citations will use. A citation typed by hand among a reference manager's is found too."""
    with library.editing() as data:
        library.add_csl(data, dict(TOPHAM), key="topham-lib")
    d = docx.Document()
    p = d.add_paragraph("Décommissioning is costly ")
    add_field(p, csl_field([TOPHAM], zotero=True), "(Topham, 2017)")
    p.add_run(" and reviewed ")
    add_field(p, csl_field([VETTERS], zotero=True), "(Vetters, 2024)")
    d.add_paragraph("As typed by a co-author (Vetters, 2024).")
    path = str(tmp_path / "z.docx")
    d.save(path)
    assert docconvert.look(path) == {"foreign": True, "own": False}
    plan, s = docconvert.make_plan(path, doccheck.check(path, offline=True))
    assert s["citations"] == 3 and s["by"]["typed by hand"] == 1
    first, second = s["paragraphs"]
    new = next(k for k in s["papers"] if k != "topham-lib")
    assert [(c["text"], [i["id"] for i in c["items"]]) for c in first["cites"]] == \
        [("(Topham, 2017)", ["topham-lib"]), ("(Vetters, 2024)", [new])]
    for t in s["paragraphs"]:
        for c in t["cites"]:
            assert t["sig"][c["s"]:c["e"]] == docconvert.sig(c["text"])
    assert second["cites"][0]["items"] == [{"id": new}]
    assert s["papers"]["topham-lib"]["lib"] and not s["papers"][new]["lib"]
    assert docconvert.add_papers(plan, project="Chapter 2") == {"added": 1, "keys": {}}
    items = {i["key"]: i for i in library.load()["items"]}
    assert set(items) == {"topham-lib", new} and all(i["projects"] == ["Chapter 2"] for i in items.values())
    assert docconvert.add_papers(plan)["added"] == 0


def test_papers_added_meanwhile_take_the_librarys_key(tmp_path, lib):
    d = docx.Document()
    add_field(d.add_paragraph("Reviewed "), csl_field([VETTERS], zotero=True), "(Vetters, 2024)")
    path = str(tmp_path / "z.docx")
    d.save(path)
    plan, s = docconvert.make_plan(path, doccheck.check(path, offline=True))
    old = next(iter(s["papers"]))
    with library.editing() as data:
        library.add_csl(data, dict(VETTERS), key="mine")
    assert docconvert.add_papers(plan) == {"added": 0, "keys": {old: "mine"}}
    out, n = docconvert.convert_ooxml(plan, word_ooxml(path, s["paragraphs"][0]))
    assert n == 1 and citations(out)[0][1] == ["mine"]


def test_unmatched_typed_citations(tmp_path, lib):
    d = docx.Document()
    d.add_paragraph("Costly (Topham, 2017), recycled (Wang, 2020).")
    d.add_heading("References", level=1)
    d.add_paragraph("Topham, E. (2017). Sustainable decommissioning of an offshore wind farm.")
    d.add_paragraph("Vetters, J. (2024). Sailing through end-of-life challenges.")
    path = str(tmp_path / "t.docx")
    d.save(path)
    assert docconvert.look(path)["foreign"]
    _, s = docconvert.make_plan(path, doccheck.check(path, offline=True))
    assert s["citations"] == 1
    assert [(u["text"], u["q"]) for u in s["unmatched"]] == [("(Wang, 2020)", "Wang")]
    d = docx.Document()
    d.add_paragraph("Nothing cited yet.")
    d.save(path)
    assert docconvert.look(path) == {"foreign": False, "own": False}


def test_a_text_box_in_a_paragraph_is_not_its_text(tmp_path, lib):
    """A figure's caption in a text box is anchored in a paragraph: Word's paragraph.text doesn't have it."""
    from docx.oxml import parse_xml
    d = docx.Document()
    p = d.add_paragraph("Decommissioning is costly ")
    add_field(p, csl_field([TOPHAM], zotero=True), "(Topham, 2017)")
    p.add_run()._r.append(parse_xml(
        '<w:pict xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" xmlns:v="urn:schemas-microsoft-com:vml">'
        '<v:shape><v:textbox><w:txbxContent><w:p><w:r><w:t>Figure 1: a caption</w:t></w:r></w:p></w:txbxContent></v:textbox></v:shape></w:pict>'))
    p.add_run(" today.")
    path = str(tmp_path / "box.docx")
    d.save(path)
    _, summary = docconvert.make_plan(path, doccheck.check(path, offline=True))
    assert [t["sig"] for t in summary["paragraphs"]] == ["decommissioningiscostlytopham2017today"]
    cite = summary["paragraphs"][0]["cites"][0]
    assert cite["before"] == "Decommissioning is costly " and cite["text"] == "(Topham, 2017)"
