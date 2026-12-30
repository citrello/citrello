"""Checking the references of documents made with different reference managers (offline: no lookups)."""
import json
import os
import zipfile
from xml.sax.saxutils import escape

import re

import docx
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls

import doccheck

TOPHAM = {"id": "t", "type": "article-journal", "title": "Sustainable decommissioning of an offshore wind farm",
          "author": [{"family": "Topham", "given": "Eva"}], "issued": {"date-parts": [[2017]]},
          "container-title": "Renewable Energy", "DOI": "10.1016/j.renene.2016.10.066"}
VETTERS = {"id": "v", "type": "article-journal", "title": "Sailing through end-of-life challenges: A comprehensive review",
           "author": [{"family": "Vetters", "given": "Jan"}], "issued": {"date-parts": [[2024]]},
           "container-title": "Renewable and Sustainable Energy Reviews", "DOI": "10.1016/j.rser.2024.114486"}


def add_field(paragraph, instr, result="(cite)"):
    runs = [f'<w:r {nsdecls("w")}><w:fldChar w:fldCharType="begin"/></w:r>',
            f'<w:r {nsdecls("w")}><w:instrText xml:space="preserve">{escape(instr)}</w:instrText></w:r>',
            f'<w:r {nsdecls("w")}><w:fldChar w:fldCharType="separate"/></w:r>',
            f'<w:r {nsdecls("w")}><w:t>{escape(result)}</w:t></w:r>',
            f'<w:r {nsdecls("w")}><w:fldChar w:fldCharType="end"/></w:r>']
    for r in runs:
        paragraph._p.append(parse_xml(r))


def csl_field(items, zotero=False):
    payload = {"citationItems": [{"id": c["id"], "uris": [f"http://zotero.org/users/1/items/{c['id'].upper()}"],
                                  "itemData": c} for c in items]}
    return ("ADDIN ZOTERO_ITEM CSL_CITATION " if zotero else "ADDIN CSL_CITATION ") + json.dumps(payload)


def test_zotero_document_with_duplicate_and_stale_list(tmp_path):
    dup = dict(TOPHAM, id="t2", title=TOPHAM["title"] + ".")  # the same paper saved twice in Zotero
    d = docx.Document()
    p = d.add_paragraph("Decommissioning is costly ")
    add_field(p, csl_field([TOPHAM], zotero=True))
    p = d.add_paragraph("and reviewed ")
    add_field(p, csl_field([VETTERS, dup], zotero=True))
    d.add_heading("References", level=1)
    d.add_paragraph("Topham, E. (2017). Sustainable decommissioning...")
    path = str(tmp_path / "zotero.docx")
    d.save(path)
    rep = doccheck.check(path, offline=True)
    assert rep["source"] == "zotero" and rep["references"] == 3
    assert rep["duplicates"] and sorted(rep["duplicates"][0]["numbers"]) == [1, 3]
    texts = " ".join(i["text"] for i in rep["citation_issues"])
    assert "reference list has 1 entries" in texts and "Refresh the bibliography in Zotero" in texts
    assert "listed more than once" in texts


def test_typed_numeric_document(tmp_path):
    d = docx.Document()
    d.add_paragraph("Costs are high [1], recycling is hard [2] and see also [5].")
    d.add_heading("References", level=1)
    d.add_paragraph("[1] Topham, E. and McMillan, D. (2017). Sustainable decommissioning of an offshore wind farm. "
                    "Renewable Energy, 102, pp.470-480. doi:10.1016/j.renene.2016.10.066")
    d.add_paragraph("[2] Vetters, J., Thomassen, G. and Van Passel, S. (2024) 'Sailing through end-of-life challenges: "
                    "A comprehensive review for offshore wind', Renewable and Sustainable Energy Reviews, 199, 114486.")
    d.add_paragraph("[3] Topham, E. and McMillan, D. (2017). Sustainable decommissioning of an offshore wind farm. "
                    "Renewable Energy, 102, 470-480.")
    path = str(tmp_path / "typed.docx")
    d.save(path)
    rep = doccheck.check(path, offline=True)
    assert rep["source"] == "typed" and rep["references"] == 3
    texts = " ".join(i["text"] for i in rep["citation_issues"])
    assert "[3]" in texts and "never cited" in texts            # [3] is never cited
    assert "[5]" in texts                                      # [5] isn't in the list
    assert "listed more than once" in texts                    # [1] and [3] are the same paper


def test_endnote_and_word_citations(tmp_path):
    d = docx.Document()
    p = d.add_paragraph("EndNote cites ")
    en = ("ADDIN EN.CITE <EndNote><Cite><Author>Topham</Author><Year>2017</Year><RecNum>12</RecNum><record>"
          "<rec-number>12</rec-number><ref-type name=\"Journal Article\">17</ref-type><contributors><authors>"
          "<author>Topham, Eva</author><author>McMillan, David</author></authors></contributors><titles>"
          "<title>Sustainable decommissioning of an offshore wind farm</title><secondary-title>Renewable Energy"
          "</secondary-title></titles><dates><year>2017</year></dates>"
          "<electronic-resource-num>10.1016/j.renene.2016.10.066</electronic-resource-num></record></Cite></EndNote>")
    add_field(p, en)
    p = d.add_paragraph("Word cites ")
    add_field(p, "CITATION Vet24 \\l 1033")
    path = str(tmp_path / "mixed.docx")
    d.save(path)
    sources = ('<?xml version="1.0"?><b:Sources xmlns:b="http://schemas.openxmlformats.org/officeDocument/2006/bibliography">'
               "<b:Source><b:Tag>Vet24</b:Tag><b:SourceType>JournalArticle</b:SourceType><b:Title>Sailing through "
               "end-of-life challenges</b:Title><b:Year>2024</b:Year><b:JournalName>Renewable and Sustainable Energy "
               "Reviews</b:JournalName><b:Author><b:Author><b:NameList><b:Person><b:Last>Vetters</b:Last><b:First>Jan"
               "</b:First></b:Person></b:NameList></b:Author></b:Author></b:Source></b:Sources>")
    with zipfile.ZipFile(path, "a") as z:
        z.writestr("customXml/item1.xml", sources)
    got = doccheck.read_citations(path)
    assert set(got["managers"]) == {"endnote", "word"}
    titles = {c["title"] for c in got["items"].values()}
    assert "Sustainable decommissioning of an offshore wind farm" in titles and "Sailing through end-of-life challenges" in titles
    en_item = next(c for c in got["items"].values() if c.get("DOI"))
    assert [a["family"] for a in en_item["author"]] == ["Topham", "McMillan"]


def test_no_references(tmp_path):
    d = docx.Document()
    d.add_paragraph("Just text.")
    path = str(tmp_path / "none.docx")
    d.save(path)
    try:
        doccheck.check(path, offline=True)
        raise AssertionError("expected ValueError")
    except ValueError as e:
        assert "No references found" in str(e)


def make_pdf(path, pages):
    """A minimal text PDF: pages = [[line, ...], ...] (Helvetica 10pt)."""
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", None, "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for lines in pages:
        esc_ = lambda t: t.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")  # noqa: E731
        stream = "BT /F1 10 Tf 12 TL 50 780 Td " + " ".join(f"({esc_(l)}) Tj T*" for l in lines) + " ET"
        objs.append(f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream")
        content = len(objs)
        objs.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 842] /Resources << /Font << /F1 3 0 R >> >> "
                    f"/Contents {content} 0 R >>")
        kids.append(len(objs))
    objs[1] = f"<< /Type /Pages /Kids [{' '.join(f'{k} 0 R' for k in kids)}] /Count {len(kids)} >>"
    out, offsets = b"%PDF-1.4\n", []
    for i, o in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n{o}\nendobj\n".encode("latin-1")
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode() + b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    out += f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode()
    open(path, "wb").write(out)


def test_pdf_numbered_references(tmp_path):
    path = str(tmp_path / "paper.pdf")
    make_pdf(path, [
        ["Offshore wind decommissioning", "Costs are often underestimated [1] and recycling is hard [2].",
         "Planning matters too [5]."],
        ["References",
         "[1] Topham, E. and McMillan, D. (2017). Sustainable decommissioning of an",
         "offshore wind farm. Renewable Energy, 102, pp.470-480.",
         "[2] Vetters, J., Thomassen, G. and Van Passel, S. (2024) Sailing through end-of-life",
         "challenges: A comprehensive review for offshore wind. Renewable and Sustainable Energy Reviews, 199.",
         "[3] Topham, E. and McMillan, D. (2017). Sustainable decommissioning of an offshore",
         "wind farm. Renewable Energy, 102, 470-480.",
         "Appendix A"]])
    rep = doccheck.check(path, offline=True)
    assert rep["source"] == "pdf" and rep["references"] == 3
    texts = " ".join(i["text"] for i in rep["citation_issues"])
    assert "[5]" in texts and "Cited but not in the reference list" in texts
    assert "never cited" in texts and "[3]" in texts
    assert "listed more than once" in texts
    assert rep["refs"][0]["csl"].get("title", "").startswith("Sustainable decommissioning")


def _fields_of(path):
    import citeformat
    d = docx.Document(path)
    return [f["instr"] for f in citeformat.find_fields(d.element.body)]


def test_fix_zotero_document(tmp_path, monkeypatch):
    import library
    monkeypatch.setattr(library, "HOME", str(tmp_path / "lib"))
    dup = dict(TOPHAM, id="t2")
    d = docx.Document()
    p = d.add_paragraph("Decommissioning is costly ")
    add_field(p, csl_field([TOPHAM], zotero=True))
    p = d.add_paragraph("and reviewed ")
    add_field(p, csl_field([VETTERS, dup], zotero=True))
    d.add_heading("References", level=1)
    p = d.add_paragraph()
    add_field(p, 'ADDIN ZOTERO_BIBL {"uncited":[]} CSL_BIBLIOGRAPHY', "old list")
    path, out = str(tmp_path / "z.docx"), str(tmp_path / "z_fixed.docx")
    d.save(path)
    rep = doccheck.check(path, offline=True)
    res = doccheck.fix(path, rep, out, "ieee", "Paper")
    assert res["merged"] == ["[3] merged into [1]"] and res["entries"] == 2      # the duplicate became one
    instrs = _fields_of(out)
    assert not any("ZOTERO" in i for i in instrs)                               # now live Citrello citations
    assert sum("CSL_CITATION" in i for i in instrs) == 2 and any("CSL_BIBLIOGRAPHY" in i for i in instrs)
    text = "\n".join(p.text for p in docx.Document(out).paragraphs)
    assert "[1]" in text and "Sustainable decommissioning" in text and "old list" not in text
    assert {"Paper"} <= set(library.load()["projects"])


def test_fix_typed_document(tmp_path, monkeypatch):
    import library
    monkeypatch.setattr(library, "HOME", str(tmp_path / "lib"))
    d = docx.Document()
    d.add_paragraph("Costs are high [1], recycling is hard [2] and see [3].")
    d.add_heading("References", level=1)
    d.add_paragraph("[1] Topham, E. and McMillan, D. (2017). Sustainable decommissioning of an offshore wind farm. "
                    "Renewable Energy, 102, pp.470-480. doi:10.1016/j.renene.2016.10.066")
    d.add_paragraph("[2] Vetters, J., Thomassen, G. and Van Passel, S. (2024) 'Sailing through end-of-life challenges: "
                    "A comprehensive review for offshore wind', Renewable and Sustainable Energy Reviews, 199, 114486.")
    d.add_paragraph("[3] Topham, E. and McMillan, D. (2017). Sustainable decommissioning of an offshore wind farm. "
                    "Renewable Energy, 102, 470-480.")
    path, out = str(tmp_path / "t.docx"), str(tmp_path / "t_fixed.docx")
    d.save(path)
    rep = doccheck.check(path, offline=True)
    res = doccheck.fix(path, rep, out, "apa")
    assert res["merged"] == ["[3] merged into [1]"] and res["entries"] == 2
    text = "\n".join(p.text for p in docx.Document(out).paragraphs)
    assert "Topham" in text and "(Topham" in text   # APA citations in the text


def test_pdf_cannot_be_fixed(tmp_path):
    try:
        doccheck.fix("x.pdf", {"source": "pdf"}, str(tmp_path / "o.docx"))
        raise AssertionError
    except ValueError as e:
        assert "PDF" in str(e)


def test_pdf_short_numbered_list(tmp_path):
    path = str(tmp_path / "short.pdf")
    make_pdf(path, [["Costs are underestimated [1] and planning matters [4]."],
                    ["References", "[1] Topham, E. and McMillan, D. (2017). Sustainable decommissioning of an",
                     "offshore wind farm. Renewable Energy, 102, pp.470-480.",
                     "[2] Burton, T. and Jenkins, N. (2011). Wind Energy Handbook. Wiley, Chichester."]])
    rep = doccheck.check(path, offline=True)
    assert rep["references"] == 2
    assert any("[4]" in i["text"] for i in rep["citation_issues"])


def _mendeley_cite_citation(items, shown):
    import base64 as b64
    payload = {"citationID": "MENDELEY_CITATION_x", "properties": {"noteIndex": 0}, "isEdited": False,
               "citationItems": [{"id": c["id"], "itemData": c, "isTemporary": False} for c in items]}
    tag = "MENDELEY_CITATION_v3_" + b64.b64encode(json.dumps(payload).encode()).decode()
    return parse_xml(f'<w:sdt {nsdecls("w")}><w:sdtPr><w:tag w:val="{tag}"/><w:id w:val="1"/></w:sdtPr>'
                     f'<w:sdtContent><w:r><w:t>{escape(shown)}</w:t></w:r></w:sdtContent></w:sdt>')


def make_mendeley_cite_doc(path):
    d = docx.Document()
    p = d.add_paragraph("Decommissioning is costly ")
    p._p.append(_mendeley_cite_citation([TOPHAM], "(Topham, 2017)"))
    p.add_run(" and reviewed ")
    p._p.append(_mendeley_cite_citation([VETTERS, dict(TOPHAM, id="t2")], "(Vetters, 2024; Topham, 2017)"))
    p.add_run(".")
    d.add_heading("References", level=1)
    bib = parse_xml(f'<w:sdt {nsdecls("w")}><w:sdtPr><w:tag w:val="MENDELEY_BIBLIOGRAPHY"/></w:sdtPr><w:sdtContent>'
                    '<w:p><w:r><w:t>Topham, E. (2017). Sustainable decommissioning of an offshore wind farm.</w:t></w:r></w:p>'
                    '<w:p><w:r><w:t>Vetters, J. (2024). Sailing through end-of-life challenges.</w:t></w:r></w:p>'
                    '</w:sdtContent></w:sdt>')
    d.element.body.insert(len(d.element.body) - 1, bib)
    d.save(path)


def test_mendeley_cite_document(tmp_path, monkeypatch):
    import library
    monkeypatch.setattr(library, "HOME", str(tmp_path / "lib"))
    path, out = str(tmp_path / "mc.docx"), str(tmp_path / "mc_fixed.docx")
    make_mendeley_cite_doc(path)
    rep = doccheck.check(path, offline=True)
    assert rep["source"] == "mendeley_cite" and rep["manager"] == "Mendeley Cite" and rep["references"] == 3
    texts = " ".join(i["text"] for i in rep["citation_issues"])
    assert "listed more than once" in texts
    assert "No reference list" not in texts           # the list inside the content control was found
    res = doccheck.fix(path, rep, out, "apa")
    assert res["merged"] == ["[3] merged into [1]"] and res["entries"] == 2
    d = docx.Document(out)
    xml = d.element.xml
    assert "MENDELEY_CITATION_v3" not in xml and xml.count("ADDIN CSL_CITATION") == 2 and "CSL_BIBLIOGRAPHY" in xml
    text = "\n".join(p.text for p in doccheck.core.body_paragraphs(d))
    assert "(Topham" in text and "Sailing through" in text


def test_reference_list_inside_a_content_control_is_found(tmp_path):
    d = docx.Document()
    d.add_paragraph("Costs are high [1].")
    d.add_heading("References", level=1)
    bib = parse_xml(f'<w:sdt {nsdecls("w")}><w:sdtPr><w:tag w:val="Bibliography"/></w:sdtPr><w:sdtContent>'
                    '<w:p><w:r><w:t>[1] Topham, E. and McMillan, D. (2017). Sustainable decommissioning of an offshore '
                    'wind farm. Renewable Energy, 102, 470-480.</w:t></w:r></w:p></w:sdtContent></w:sdt>')
    d.element.body.insert(len(d.element.body) - 1, bib)
    path = str(tmp_path / "w.docx")
    d.save(path)
    rep = doccheck.check(path, offline=True)
    assert rep["source"] == "typed" and rep["references"] == 1


def test_markers_from_claude(tmp_path, monkeypatch):
    import library
    monkeypatch.setattr(library, "HOME", str(tmp_path / "lib"))
    with library.editing() as data:
        library.add_csl(data, dict(TOPHAM), key="Topham2017")
    d = docx.Document()
    d.add_paragraph("Decommissioning is costly [@Topham2017] and unknown [@Nobody1999].")
    path, out = str(tmp_path / "claude.docx"), str(tmp_path / "claude_fixed.docx")
    d.save(path)
    rep = doccheck.check(path, offline=True)
    assert rep["source"] == "citrello" and rep["references"] == 1
    assert any("[@Nobody1999]" in i["text"] for i in rep["citation_issues"])
    res = doccheck.fix(path, rep, out, "apa")
    assert res["entries"] == 1 and "ADDIN CSL_CITATION" in docx.Document(out).element.xml


def test_failed_lookups_dont_stop_the_check(tmp_path, monkeypatch):
    calls = []

    def boom(*a, **k):
        calls.append(1)
        raise RuntimeError("NetworkError: Failed to execute 'send' on 'XMLHttpRequest'")
    monkeypatch.setattr(doccheck.core, "crossref_lookup", boom)
    path = str(tmp_path / "paper.pdf")
    make_pdf(path, [["Costs are underestimated [1] and planning matters [4]."],
                    ["References", "[1] Topham, E. and McMillan, D. (2017). Sustainable decommissioning of an",
                     "offshore wind farm. Renewable Energy, 102, pp.470-480.",
                     "[2] Burton, T. and Jenkins, N. (2011). Wind Energy Handbook. Wiley, Chichester."]])
    rep = doccheck.check(path, offline=False)
    assert len(calls) == 2 and rep["references"] == 2
    assert any("[4]" in i["text"] for i in rep["citation_issues"])


def test_sample_paper_shows_the_planted_mistakes(tmp_path):
    p = tmp_path / doccheck.SAMPLE_NAME
    p.write_bytes(doccheck.sample_paper())
    r = doccheck.check(str(p), offline=True)
    assert r["references"] == 6 and r["source"] == "typed"
    texts = " ".join(x["text"] for x in r["citation_issues"])
    assert "Citation [7] points to a reference that isn't in the list" in texts  # plain words, not a code
    assert "never cited: [6]" in texts and "[1] = [5]" in texts


def test_online_lookups_count_for_typed_lists(tmp_path, monkeypatch):
    """A typed reference found online is checked against the record (it used to say "Not found online"), and a DOI
    that doesn't exist is reported even when the paper isn't found by its title either."""
    p = tmp_path / "s.docx"
    p.write_bytes(doccheck.sample_paper())

    def lookup(raw, parsed, email):
        if "renene.2099" in raw:
            return None, None, {"doi_not_found": "10.1016/j.renene.2099.01.001"}
        if "Wakefield" in raw:
            return dict(parsed, DOI="10.1016/S0140-6736(97)11096-0"), "crossref-doi", {"retracted": True}
        if "Vetters" in raw:
            return dict(VETTERS), "crossref-doi", {}
        if "Topham" in raw:
            return dict(TOPHAM), "crossref-doi", {}
        return None, None, {}
    monkeypatch.setattr(doccheck.core, "crossref_lookup", lookup)
    refs = {x["number"]: x for x in doccheck.check(str(p))["refs"]}
    assert refs[1]["reliability"] == "verified"
    assert any("Year differs: you wrote 2023" in c["text"] for c in refs[2]["checks"])
    assert any("RETRACTED" in c["text"] for c in refs[3]["checks"])
    assert any("does not exist" in c["text"] for c in refs[4]["checks"]) and refs[4]["reliability"] == "problem"


def test_citrello_word_addin_document(tmp_path, monkeypatch):
    """Citrello for Word's citations (content controls tagged CITRELLO_CITATION_v1_) are read and fixed."""
    import base64 as b64
    import library
    monkeypatch.setattr(library, "HOME", str(tmp_path / "lib"))

    def cc(items, shown):
        payload = {"citationID": "abc", "properties": {"noteIndex": 0},
                   "citationItems": [{"id": c["id"], "itemData": c} for c in items]}
        tag = "CITRELLO_CITATION_v1_" + b64.b64encode(json.dumps(payload).encode()).decode()
        return parse_xml(f'<w:sdt {nsdecls("w")}><w:sdtPr><w:tag w:val="{tag}"/></w:sdtPr>'
                         f'<w:sdtContent><w:r><w:t>{escape(shown)}</w:t></w:r></w:sdtContent></w:sdt>')
    d = docx.Document()
    p = d.add_paragraph("Decommissioning is costly ")
    p._p.append(cc([TOPHAM], "(Topham, 2017)"))
    p.add_run(" and reviewed ")
    p._p.append(cc([VETTERS], "(Vetters, 2024)"))
    d.add_heading("References", level=1)
    bib = parse_xml(f'<w:sdt {nsdecls("w")}><w:sdtPr><w:tag w:val="CITRELLO_BIBLIOGRAPHY"/></w:sdtPr><w:sdtContent>'
                    '<w:p><w:r><w:t>Topham, E. (2017). Sustainable decommissioning of an offshore wind farm.</w:t></w:r></w:p>'
                    '<w:p><w:r><w:t>Vetters, J. (2024). Sailing through end-of-life challenges.</w:t></w:r></w:p>'
                    '</w:sdtContent></w:sdt>')
    d.element.body.insert(len(d.element.body) - 1, bib)
    path, out = str(tmp_path / "cw.docx"), str(tmp_path / "cw_fixed.docx")
    d.save(path)
    rep = doccheck.check(path, offline=True)
    assert rep["source"] == "citrello_word" and rep["manager"] == "Citrello for Word" and rep["references"] == 2
    assert "No reference list" not in " ".join(i["text"] for i in rep["citation_issues"])
    res = doccheck.fix(path, rep, out, "apa")
    assert res["entries"] == 2
    assert "CITRELLO_CITATION" not in docx.Document(out).element.xml


def test_references_that_may_not_exist(monkeypatch):
    """A made-up DOI, or a DOI of another paper, plus no paper with the reference's title anywhere: "this reference may
    not exist" (seen in published papers with AI-written reference lists). A real paper with a wrong DOI gets its right
    DOI instead, and a short title found by search isn't accepted when its first author isn't in the reference."""
    import urllib.error
    core = doccheck.core
    works = {"10.1111/real.1": {"DOI": "10.1111/real.1", "title": ["Complete skin clearance and beyond"],
                                "author": [{"family": "Nguyen", "given": "A"}], "issued": {"date-parts": [[2021]]}}}
    search, alex = {}, []

    def fake_http_json(url, headers=None, **k):
        if "openalex" in url:  # the second opinion: works with this title anywhere
            return {"results": alex}, None
        if "/works?" in url:
            q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)["query.bibliographic"][0]
            return {"message": {"items": [v for key, v in search.items() if key in q]}}, None
        if "/works/" in url:
            doi = urllib.parse.unquote(url.split("/works/", 1)[1])
            if doi in works:
                return {"message": works[doi]}, None
        raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
    monkeypatch.setattr(core, "http_json", fake_http_json)

    def run(text):
        r = core.resolve_reference(1, text)
        core.assess_references([r])
        return " ".join(c["text"] for c in r["checks"]), r

    fake = ("Marmot M. and Allen J., Health Equity and the Social Determinants of Health, International Journal of "
            "Health Services. (2020) 50, no. 3, 309-315, https://doi.org/10.1177/0020731420915614.")
    t, r = run(fake)
    assert "does not exist, and no paper with this title was found online: this reference may not exist" in t
    assert r["reliability"] == "problem"

    elsewhere = ("Schmitt J., Haufe E., Trautmann F., Occupational UV Exposure and Risk of Non-Melanoma Skin Cancer: "
                 "Systematic Review and Meta-Analysis, British Journal of Dermatology. (2021) 184, 1-9, "
                 "https://doi.org/10.1111/real.1.")
    t, _ = run(elsewhere)
    assert "The DOI points to a different paper (“Complete skin clearance and beyond”), and no paper with this title" in t

    # the same, but the paper exists under another DOI
    search["Occupational UV Exposure"] = {"DOI": "10.1111/right.2", "title": [
        "Occupational UV exposure and risk of non-melanoma skin cancer: systematic review and meta-analysis"],
        "author": [{"family": "Schmitt", "given": "J"}], "issued": {"date-parts": [[2011]]}}
    t, _ = run(elsewhere)
    assert "this paper's DOI seems to be 10.1111/right.2" in t and "may not exist" not in t

    # a short title contained in the reference, by someone else: not taken as the paper
    search["relative age effect"] = {"DOI": "10.1111/other.3", "title": ["The relative age effect"],
                                     "author": [{"family": "Musch", "given": "J"}], "issued": {"date-parts": [[1999]]}}
    t, r = run("Lemoyne J, Valois P. The relative age effect: a review in youth soccer. J Sports Sci. 2021;39(2):1-9.")
    assert r["source"] == "parsed" and "Found online by title search" not in t

    # Crossref has the author's name misspelt ("Bollenl"): still the same paper, so its right DOI is given
    works["10.1016/wrong.4"] = {"DOI": "10.1016/wrong.4", "title": ["Photoactivated dentin bonding with acid"],
                                "author": [{"family": "Okamoto"}]}
    search["threshold surface roughness"] = {"DOI": "10.1016/right.4", "title": [
        "Comparison of surface roughness of oral hard materials to the threshold surface roughness for bacterial "
        "plaque retention: a review of the literature"], "author": [{"family": "Bollenl"}]}
    t, _ = run("Bollen CM, Lambrechts P, Quirynen M. Comparison of surface roughness of oral hard materials to the "
               "threshold surface roughness for bacterial plaque retention: a review of the literature. Dent Mater. "
               "1997;13(4):258-69. doi:10.1016/wrong.4")
    assert "this paper's DOI seems to be 10.1016/right.4" in t and "may not exist" not in t

    # not in Crossref, but OpenAlex knows it (a magazine article, a book, a report): never "may not exist"
    lynch = ("Lynch S. A., Simpson C. G. (2010). Social skills: laying the foundation for success. Dim. Early Child. "
             "38, 3-12. doi: 10.1111/real.1")
    alex.append({"title": "Social skills: Laying the foundation for success",
                 "authorships": [{"author": {"display_name": "Sharon A. Lynch"}}]})
    t, _ = run(lynch)
    assert "different paper" in t and "may not exist" not in t
    alex.clear()
    assert "may not exist" in run(lynch)[0]

    # OpenAlex can't be asked (offline, or its daily allowance used up): Crossref's answer stands
    def no_openalex(url, headers=None, **k):
        if "openalex" in url:
            raise urllib.error.URLError("offline")
        return fake_http_json(url, headers, **k)
    monkeypatch.setattr(core, "http_json", no_openalex)
    t, _ = run(fake)
    assert "this reference may not exist" in t


def test_dois_with_text_glued_on(monkeypatch):
    """Reference lists sometimes glue a PubMed number or the page range onto the DOI
    ('10.1007/s10722-019-00751-330311153', '10.1080/01944366908977225216-224'): the DOI without it is tried, and kept
    only when that record is the paper of the reference."""
    import urllib.error
    core = doccheck.core
    assert core.doi_candidates("10.1007/s10722-019-00751-330311153")[1] == "10.1007/s10722-019-00751-3"
    assert core.doi_candidates("10.1016/j.cropro.2021.10571742574925")[1] == "10.1016/j.cropro.2021.105717"
    assert core.doi_candidates("10.1080/01944366908977225216-224")[1] == "10.1080/01944366908977225"
    assert core.doi_candidates("10.1080/14725843.2023.222735395-110")[1] == "10.1080/14725843.2023.2227353"
    for ok in ("10.1371/journal.pone.0361978", "10.1063/1.4812391", "10.1007/s00784-026-07249-0", "10.1038/nature12373"):
        assert core.doi_candidates(ok) == [ok]
    works = {"10.1080/01944366908977225": {"DOI": "10.1080/01944366908977225", "title": ["A Ladder Of Citizen Participation"],
                                           "author": [{"family": "Arnstein", "given": "Sherry R."}]},
             "10.1007/s10722-019-00751-3": {"DOI": "10.1007/s10722-019-00751-3", "title": ["Something else entirely"],
                                            "author": [{"family": "Other"}]}}

    def fake_http_json(url, headers=None, **k):
        if "/works/" in url:
            doi = urllib.parse.unquote(url.split("/works/", 1)[1])
            if doi in works:
                return {"message": works[doi]}, None
        if "/works?" in url:
            return {"message": {"items": []}}, None
        if "openalex" in url:
            return {"results": []}, None
        raise urllib.error.HTTPError(url, 404, "Not Found", {}, None)
    monkeypatch.setattr(core, "http_json", fake_http_json)
    r = core.resolve_reference(1, "Arnstein SR. A Ladder Of Citizen Participation. J Am Inst Planners. 1969;35(4):216-224. "
                                  "doi:10.1080/01944366908977225216-224")
    assert r["source"] == "crossref-doi" and r["csl"]["DOI"] == "10.1080/01944366908977225"
    r = core.resolve_reference(1, "Kumar S, Singroha G. Multienvironmental evaluation of wheat germplasm. Genet Resour Crop "
                                  "Evol. 2019;66:797-808. doi:10.1007/s10722-019-00751-330311153")
    assert r["source"] != "crossref-doi"  # the shortened DOI is another paper: not taken


def test_reference_with_only_et_al_as_author():
    """'et al. (2021). Title...' (the authors' names lost): no author, and the check doesn't stop."""
    core = doccheck.core
    item = core.parse_reference("et al. (2021). Some title here about stuff. Energy, 12, 3.")
    assert None not in (item.get("author") or [])
    recs = [core.resolve_reference(1, "et al. (2021). Some title here about stuff. Energy, 12, 3.", offline=True)]
    core.assess_references(recs)


def test_fix_with_a_better_source(tmp_path, monkeypatch):
    """"Use this instead" / "Add to this citation" from the claim checks: the citation inside that sentence changes in
    the fixed copy (and the reference list follows); other citations of the same paper stay."""
    import library
    monkeypatch.setattr(library, "HOME", str(tmp_path / "lib"))
    lee = {"type": "article-journal", "title": "Export cable recovery costs", "author": [{"family": "Lee", "given": "Ann"}],
           "issued": {"date-parts": [[2021]]}, "container-title": "Ocean Engineering"}
    with library.editing() as data:
        library.add_csl(data, dict(lee), key="lee2021")
    path, out = str(tmp_path / "mc.docx"), str(tmp_path / "mc_fixed.docx")
    make_mendeley_cite_doc(path)  # "Decommissioning is costly (Topham) and reviewed (Vetters; Topham)."
    rep = doccheck.check(path, offline=True)
    sentence = "Decommissioning is costly (Topham, 2017) and reviewed (Vetters, 2024; Topham, 2017)."
    topham = library.add_records([r for r in rep["refs"] if r["csl"].get("title")])  # the keys the fix will use
    key = next(it["key"] for it in topham.values() if it["csl"]["title"].startswith("Sustainable"))
    vkey = next(it["key"] for it in topham.values() if it["csl"]["title"].startswith("Sailing"))
    res = doccheck.fix(path, rep, out, "apa", replacements=[{"sentence": sentence, "old": vkey, "new": "lee2021"}])
    assert res["replaced"] == 1
    text = "\n".join(p.text for p in doccheck.core.body_paragraphs(docx.Document(out)))
    assert "Lee" in text and "Export cable recovery costs" in text      # cited, and in the list
    assert "Sailing through" not in text                                 # no longer cited anywhere: out of the list
    assert "Topham" in text
    # keep both: added next to the cited paper
    res = doccheck.fix(path, rep, out, "apa", replacements=[{"sentence": sentence, "old": key, "new": "lee2021", "keep": True}])
    assert res["replaced"] == 1
    text = "\n".join(p.text for p in doccheck.core.body_paragraphs(docx.Document(out)))
    assert "Lee" in text and "Topham" in text and "Sailing through" in text
    # a sentence that isn't in the document changes nothing
    assert doccheck.fix(path, rep, out, "apa", replacements=[{"sentence": "Not in the paper.", "old": key, "new": "lee2021"}])["replaced"] == 0


def test_fix_typed_citations_with_a_better_source(tmp_path, monkeypatch):
    import library
    monkeypatch.setattr(library, "HOME", str(tmp_path / "lib"))
    with library.editing() as data:
        library.add_csl(data, {"type": "article-journal", "title": "Export cable recovery costs", "author": [{"family": "Lee", "given": "Ann"}],
                               "issued": {"date-parts": [[2021]]}}, key="lee2021")
    d = docx.Document()
    d.add_paragraph("Cable removal dominates the cost [1]. Reviews disagree [2].")
    d.add_heading("References", level=1)
    d.add_paragraph("1. Topham, E. and McMillan, D. (2017) Sustainable decommissioning of an offshore wind farm. Renewable Energy, 102, pp. 470-480.")
    d.add_paragraph("2. Vetters, J. (2024) Sailing through end-of-life challenges: A comprehensive review. Renewable and Sustainable Energy Reviews.")
    path, out = str(tmp_path / "t.docx"), str(tmp_path / "t_fixed.docx")
    d.save(path)
    rep = doccheck.check(path, offline=True)
    keys = {it["csl"]["title"][:8]: it["key"] for it in library.add_records([r for r in rep["refs"] if r["csl"].get("title")]).values()}
    res = doccheck.fix(path, rep, out, "apa", replacements=[{"sentence": "Reviews disagree [2].", "old": keys["Sailing "], "new": "lee2021"}])
    assert res["replaced"] == 1
    text = "\n".join(p.text for p in doccheck.core.body_paragraphs(docx.Document(out)))
    assert "Lee" in text and "Sailing through" not in text and "Topham" in text


def test_fix_markers_with_a_better_source(tmp_path, monkeypatch):
    import library
    monkeypatch.setattr(library, "HOME", str(tmp_path / "lib"))
    with library.editing() as data:
        library.add_csl(data, dict(TOPHAM), key="topham2017")
        library.add_csl(data, {"type": "article-journal", "title": "Export cable recovery costs", "author": [{"family": "Lee", "given": "Ann"}],
                               "issued": {"date-parts": [[2021]]}}, key="lee2021")
    d = docx.Document()
    d.add_paragraph("Cables cost most [@topham2017]. Leaving them buried doubled the cost [@topham2017].")
    path, out = str(tmp_path / "m.docx"), str(tmp_path / "m_fixed.docx")
    d.save(path)
    rep = doccheck.check(path, offline=True)
    res = doccheck.fix(path, rep, out, "apa", replacements=[{"sentence": "Leaving them buried doubled the cost [@topham2017].",
                                                             "old": "topham2017", "new": "lee2021"}])
    assert res["replaced"] == 1
    body = docx.Document(out).paragraphs[0].text
    assert body.count("Topham") == 1 and "Lee" in body   # only that sentence's citation changed


def test_no_answer_is_not_the_same_as_not_found(tmp_path, monkeypatch):
    """Crossref busy or offline for one reference: the check says so, and never that the paper wasn't found."""
    d = docx.Document()
    d.add_paragraph("One [1] and two [2].")
    d.add_heading("References", level=1)
    d.add_paragraph("1. Nash, I. (2019) Cable recovery at the end of a wind farm. Energy Notes, 1, pp. 1-9.")
    d.add_paragraph("2. Reed, B. (2018) Towers after thirty years at sea. Energy Notes, 2, pp. 4-8.")
    path = str(tmp_path / "busy.docx")
    d.save(path)
    monkeypatch.setattr(doccheck.core, "crossref_lookup", lambda raw, typed, email=None:
                        (None, None, {"error": "busy"}) if "Nash" in raw else (None, None, {}))
    busy, gone = [[c["text"] for c in r["checks"]] for r in doccheck.check(path)["refs"]]
    assert any("Could not be checked online" in t for t in busy) and not any("Not found" in t for t in busy)
    assert any("Not found online" in t for t in gone)


def test_a_link_to_a_lost_picture_doesnt_stop_the_reading(tmp_path):
    """Word leaves links to parts that aren't in the file ("NULL"): it opens the document, and so must Citrello."""
    import zipfile
    d = docx.Document()
    d.add_paragraph("Costs fell [1].")
    d.add_heading("References", level=1)
    d.add_paragraph("[1] J. Berg, \u201cWind farms and their costs,\u201d Journal of Wind, 2011.")
    whole, path = str(tmp_path / "whole.docx"), str(tmp_path / "broken.docx")
    d.save(whole)
    link = '<Relationship Id="rId%s" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/%s" Target="%s"/>'
    with zipfile.ZipFile(whole) as a, zipfile.ZipFile(path, "w") as b:
        for name in a.namelist():
            data = a.read(name)
            if name in ("word/_rels/document.xml.rels", "_rels/.rels"):
                more = link % ("901", "image", "../NULL") + link % ("902", "image", "NULL") + link % ("903", "hyperlink", "#here")
                data = data.replace(b"</Relationships>", more.encode() + b"</Relationships>")
            b.writestr(name, data)
    assert len(doccheck.check(path, offline=True)["refs"]) == 1
    out = str(tmp_path / "out.docx")
    docx.Document(path).save(out)
    with zipfile.ZipFile(out) as z:                      # written back as it was, not turned into a web address
        rels = z.read("word/_rels/document.xml.rels").decode()
    assert re.search(r'<Relationship [^>]*Target="../NULL"[^>]*>', rels) and "External" not in rels
    docx.Document(out)


def test_checking_again_asks_online_only_for_what_is_new(monkeypatch):
    """A document checked again after a change: the references looked up before aren't asked for again, also when they
    now hold the publisher's record; an answer that never came is asked for again."""
    asked = []

    def lookup(raw, typed, email=None):
        asked.append(typed["title"])
        if typed["title"] == "No answer":
            return None, None, {"error": "No connection"}
        return dict(typed, DOI="10.1/a", volume="7"), "crossref-search", {"doi_replaced": ("10.1/old", "10.1/a")}
    monkeypatch.setattr(doccheck.core, "crossref_lookup", lookup)
    paper = {"title": "Salt marsh recovery after coastal flooding", "author": [{"family": "Okafor", "given": "Ada"}], "issued": {"date-parts": [[2019]]}}
    known = {}
    first = doccheck._look_up("[3] Okafor 2019. Salt marsh recovery", paper, None, known)
    assert doccheck._look_up("[5] Okafor 2019. Salt marsh recovery", paper, None, known) == first and len(asked) == 1  # only its number changed
    first[0]["title"] = "changed by the check"                                      # what is kept isn't touched
    csl, src, meta = doccheck._look_up("Okafor (2019). " + paper["title"], dict(paper, DOI="10.1/A", volume="7"), None, known)
    assert len(asked) == 1 and csl["title"] == paper["title"] and src == "crossref-doi" and "doi_replaced" not in meta
    other = dict(paper, title="Quantum sensors for deep mines", author=[{"family": "Lind", "given": "Bo"}], DOI="10.1/a")
    doccheck._look_up("Lind 2001. Quantum sensors for deep mines", other, None, known)
    assert len(asked) == 2                                                          # that DOI, but another paper: looked for
    for _ in range(2):
        doccheck._look_up("x", {"title": "No answer"}, None, known)
    assert len(asked) == 4
    doccheck._look_up("[3] Okafor 2019. Salt marsh recovery", paper, None, None)      # an ordinary check always asks
    assert len(asked) == 5


def test_a_managed_reference_that_isnt_anywhere_is_said(monkeypatch):
    """A paper cited with a reference manager (or converted from an AI's typed list) that no registry knows: said, but
    not when the second place has it, couldn't be asked, or it's a kind they don't list."""
    core = doccheck.core
    monkeypatch.setattr(core, "crossref_lookup", lambda raw, typed, email=None: (None, None, {}))
    paper = {"type": "article-journal", "title": "Finches forecast the price of nickel", "author": [{"family": "Quill"}], "issued": {"date-parts": [[2023]]}}

    def says(csl, elsewhere):
        monkeypatch.setattr(core, "_found_elsewhere", lambda *a: elsewhere)
        _, _, meta = doccheck._look_up("x", csl, None, {})
        ref = {"number": 1, "raw": doccheck._raw(csl), "source": "zotero", "csl": csl, "typed": csl, "meta": meta}
        core.assess_references([ref])
        return any("Not found online" in c["text"] for c in ref["checks"])
    assert says(paper, False)
    assert not says(paper, True) and not says(paper, None) and not says(dict(paper, type="report"), False)
    for error, said in (("HTTP Error 503", True), ("offline", False)):  # no answer for this one: said too
        ref = {"number": 1, "raw": doccheck._raw(paper), "source": "zotero", "csl": paper, "typed": paper, "meta": {"error": error}}
        core.assess_references([ref])
        assert any("Could not be checked online" in c["text"] for c in ref["checks"]) is said


def test_a_cited_papers_free_text_before_a_claim_check(monkeypatch):
    """The first claim's prompt looks for a cited paper's free copy: only papers of that document that have a DOI."""
    import types
    import app
    asked, sent = [], []
    monkeypatch.setitem(app.CHECKS, "abc", {"report": {"refs": [
        {"csl": {"title": "A Paper: With a DOI", "DOI": "10.1/x"}}, {"csl": {"title": "No DOI here"}}]}})
    monkeypatch.setattr(app.sources, "word_paper_text", lambda key, csl: asked.append(csl["DOI"]) or {"status": "text"})
    for title in ("A paper: with a DOI", "No DOI here", "Another paper", ""):
        page = types.SimpleNamespace(path="/api/doccheck/abc/free-text", headers={}, json_body=lambda t=title: {"title": t},
                                     send=lambda code, body, *a: sent.append((code, body["status"])))
        page.same_origin, page.count_request, page.library_post = (lambda: True), (lambda *a: None), (lambda p: None)
        app.Handler.do_POST(page)
    assert sent == [(200, "text"), (200, "none"), (200, "none"), (200, "none")] and asked == ["10.1/x"]
