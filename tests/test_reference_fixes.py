"""Fixes from a real paper's reference list: correcting references through the connector, DOI records that are
another work, names publishers' records get wrong, and journals' short names."""
import gzip
import json
import re

import pytest

import citeformat
import citrello_core as core
import library
import mcp_server


@pytest.fixture
def lib():
    saved = library.load()  # the tests share one throw-away library: put it back afterwards
    with library.editing() as data:
        data["items"], data["projects"] = [], []
    yield
    with library.editing() as data:
        data.clear()
        data.update(saved)


def tool(name, **args):
    out = mcp_server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}})
    res = out["result"]
    text = res["content"][0]["text"]
    return (json.loads(text) if not res["isError"] else text), res["isError"]


def plain(html):
    return re.sub(r"<[^>]+>", "", html)


def render(csl, style="ieee"):
    r = citeformat.Renderer(style, {"a": csl})
    r.add([{"key": "a"}])
    return plain(r.bibliography()[0])


ARTICLE = {"type": "article-journal", "title": "Compact solar concentrator with a dielectric metasurface",
           "container-title": "Optics Express", "volume": "25", "page": "1-9", "issued": {"date-parts": [[2017]]},
           "DOI": "10.1364/oe.25.000001",
           "author": [{"family": "Ndao", "given": "Abdoulaye"}, {"family": "Hsu", "given": "Liyi"}]}


# ---------- names ----------

def test_titles_in_front_of_names_are_dropped():
    out = core.tidy_people([{"literal": "Eng Tech Ikoghe Michael"}, {"literal": "Eng Dr. Emifoniye Elvis"},
                            {"family": "Smith", "given": "Prof. Jane"}])
    assert out == [{"literal": "Ikoghe Michael"}, {"literal": "Emifoniye Elvis"}, {"family": "Smith", "given": "Jane"}]


def test_organisations_among_people_are_dropped():
    out = core.tidy_people([{"family": "Philipps", "given": "Simon P."},
                            {"literal": "National Renewable Energy Lab. (NREL), Golden, CO (United States)"},
                            {"literal": "USDOE Office of Energy Efficiency and Renewable Energy"},
                            {"family": "Bett", "given": "Andreas W."}])
    assert [p["family"] for p in out] == ["Philipps", "Bett"]
    # an organisation that is the only author stays
    assert core.tidy_people([{"literal": "World Health Organization"}]) == [{"literal": "World Health Organization"}]
    # a person written as one name is not an organisation
    assert core.tidy_people([{"literal": "John Doe"}, {"family": "Ullah", "given": "Habib"}])[0] == {"literal": "John Doe"}


def test_swapped_chinese_names_are_turned_back_only_when_all_are_swapped():
    swapped = [{"family": "Hongli", "given": "Yu"}, {"family": "Zhaofeng", "given": "Cen"},
               {"family": "Xiaotong", "given": "Li"}]
    assert core.tidy_people(swapped) == [{"family": "Yu", "given": "Hongli"}, {"family": "Cen", "given": "Zhaofeng"},
                                         {"family": "Li", "given": "Xiaotong"}]
    assert core.tidy_people(core.tidy_people(swapped)) == core.tidy_people(swapped)  # stays right
    right = [{"family": "Wang", "given": "Li"}, {"family": "Pu", "given": "Mingbo"}, {"family": "Luo", "given": "Xiangang"}]
    assert core.tidy_people(right) == right
    mixed = [{"family": "Hongli", "given": "Yu"}, {"family": "Smith", "given": "John"}]
    assert core.tidy_people(mixed) == mixed  # one real name: nothing is turned around
    assert core.tidy_people([{"family": "Lima", "given": "Ana"}]) == [{"family": "Lima", "given": "Ana"}]


def test_hyphenated_first_names_get_proper_initials():
    csl = dict(ARTICLE, author=[{"family": "Lee", "given": "Kyung-il"}])
    assert "K.-I. Lee" in render(csl, "ieee")
    assert "-. il" not in render(csl, "apa")
    assert "-. il" not in render(csl, "modern-language-association")


def test_names_are_tidied_when_saved_and_when_formatted():
    csl = core.trim_csl({"title": "T", "author": [{"family": "Hongli", "given": "Yu"}]})
    assert csl["author"] == [{"family": "Yu", "given": "Hongli"}]
    old = dict(ARTICLE, author=[{"literal": "Eng Dr. Emifoniye Elvis"}])  # saved before the tidying existed
    assert "Eng Dr" not in render(old, "ieee")


# ---------- journals' short names, access dates ----------

def test_short_journal_name_is_kept_and_printed():
    m = {"type": "journal-article", "title": ["T"], "container-title": ["Optics Express"],
         "short-container-title": ["Opt. Express"], "DOI": "10.1364/oe.1", "issued": {"date-parts": [[2017]]}}
    csl = core.crossref_to_csl(m)
    assert csl["container-title-short"] == "Opt. Express"
    assert "Opt. Express" in render(dict(ARTICLE, **{"container-title-short": "Opt. Express"}), "ieee")
    assert "Optics Express" in render(ARTICLE, "ieee")  # without it, the full name


def test_short_name_fills_in_on_a_reference_already_in_the_library(lib):
    with library.editing() as data:
        library.add_csl(data, ARTICLE)
        it, created, _ = library.add_csl(data, dict(ARTICLE, **{"container-title-short": "Opt. Express"}))
    assert not created and library.load()["items"][0]["csl"]["container-title-short"] == "Opt. Express"


def test_access_date_is_kept():
    csl = core.trim_csl({"type": "webpage", "title": "Best research-cell efficiency chart",
                         "URL": "https://www.nrel.gov/pv/cell-efficiency.html", "accessed": {"date-parts": [["2025", "3", "1"]]}})
    assert csl["accessed"] == {"date-parts": [[2025, 3, 1]]}


# ---------- a DOI whose record is another work ----------

THESIS = ("Bermudez-Garcia, A. (2022). Nonlinear optical microscopy of metasurfaces. PhD thesis, Université Grenoble "
          "Alpes. doi:10.5281/zenodo.123")


def test_a_repository_record_for_something_else_is_not_used():
    typed = core.parse_reference(THESIS)
    hal = {"type": "article", "title": "Focus on Microscopy 2025 conference abstracts", "author": [{"family": "Rigneault"}],
           "DOI": "10.5281/zenodo.123", "publisher": "HAL"}
    assert core.doi_points_elsewhere(hal, typed, THESIS)
    rec = {"number": 25, "raw": THESIS, "source": "doi-org", "csl": hal, "typed": typed, "meta": {}}
    core.assess_references([rec])
    assert rec["reliability"] == "problem" and "different paper" in rec["checks"][0]["text"]
    assert "Focus on Microscopy" not in rec["csl"].get("title", "")  # the typed details are kept


def test_same_author_other_paper_counts_as_another_work():
    typed = core.parse_reference("Hsu, L., Ndao, A. (2017). Broadband achromatic metalens for solar energy. "
                                 "Optics Express 25, 1. doi:10.1364/oe.25.000001")
    other = {"title": "Thermal emission from plasmonic gratings at high temperature", "author": [{"family": "Hsu"}]}
    assert core.doi_points_elsewhere(other, typed, "Hsu, L., Ndao, A. (2017). Broadband achromatic metalens for solar "
                                                   "energy. Optics Express 25, 1.")
    same = {"title": "Broadband achromatic metalens for solar energy harvesting", "author": [{"family": "Hsu"}]}
    assert not core.doi_points_elsewhere(same, typed, "Hsu, L., Ndao, A. (2017). Broadband achromatic metalens for "
                                                      "solar energy. Optics Express 25, 1.")


# ---------- correcting and deleting references through the connector ----------

def test_update_reference_tool(lib):
    with library.editing() as data:
        it, _, _ = library.add_csl(data, ARTICLE)
    key = it["key"]
    out, err = tool("update_reference", key=key, changes={"authors": ["Hsu, Liyi", "Dupré, Matthieu", "Abdoulaye Ndao",
                                                                     "{Lawrence Berkeley National Laboratory}"],
                                                         "journal_short": "Opt. Express", "year": "2017-03"})
    assert not err, out
    assert out["key"] == key  # citations keep working
    c = library.get(library.load(), key)["csl"]
    assert c["author"][:3] == [{"family": "Hsu", "given": "Liyi"}, {"family": "Dupré", "given": "Matthieu"},
                               {"family": "Ndao", "given": "Abdoulaye"}]
    assert c["issued"] == {"date-parts": [[2017, 3]]} and c["container-title-short"] == "Opt. Express"
    assert any(ch.startswith("author: Ndao, Abdoulaye; Hsu, Liyi → Hsu, Liyi") for ch in out["changed"])
    # an empty value removes a field; a thesis by type and genre
    out, err = tool("update_reference", key=key, changes={"doi": "", "type": "thesis", "genre": "PhD thesis",
                                                         "publisher": "Université Grenoble Alpes", "journal": ""})
    assert not err, out
    c = library.get(library.load(), key)["csl"]
    assert "DOI" not in c and c["type"] == "thesis" and "container-title" not in c and "container-title-short" not in c
    # mistakes are explained, nothing is changed
    for changes, says in (({"colour": "red"}, "Unknown field"), ({"year": "last year"}, "YYYY"),
                          ({"type": "blog"}, "type:"), ({"title": ""}, "needs a title"), ({}, "Give the fields")):
        text, err = tool("update_reference", key=key, changes=changes)
        assert err and says in text, text
    assert tool("update_reference", key="Nobody2020", changes={"year": 2020})[1]


def test_hand_fixes_survive_checking_online(lib, monkeypatch):
    with library.editing() as data:
        it, _, _ = library.add_csl(data, ARTICLE)
    library.edit_item(it["key"], {"authors": ["Hsu, Liyi", "Ndao, Abdoulaye"], "doi": ""})
    record = dict(ARTICLE, volume="26", **{"container-title-short": "Opt. Express"})  # Crossref's (wrong order)
    monkeypatch.setattr(core, "crossref_lookup", lambda raw, parsed, email: (dict(record), "crossref-doi", {}))
    out = library.verify([it["key"]], include_verified=True)
    c = library.get(library.load(), it["key"])["csl"]
    assert c["author"][0]["family"] == "Hsu" and "DOI" not in c  # the user's fix stands
    assert c["volume"] == "26" and c["container-title-short"] == "Opt. Express"  # the rest is updated
    assert not any("authors" in ch for chg in out["changed"] for ch in chg["changes"])
    assert library.repair_verified() == 0 and "DOI" not in library.get(library.load(), it["key"])["csl"]


def test_a_document_citing_the_old_details_finds_the_fixed_reference(lib):
    wrong = {"type": "article-journal", "title": "Coherent Raman imaging in tissue", "DOI": "10.1000/rigneault.1",
             "author": [{"family": "Rigneault", "given": "Hervé"}], "issued": {"date-parts": [[2021]]}}
    with library.editing() as data:
        it, _, _ = library.add_csl(data, wrong)
    library.edit_item(it["key"], {"title": "Nonlinear optical microscopy of metasurfaces", "doi": "",
                                  "authors": ["Bermudez-Garcia, Ana"], "type": "thesis", "year": 2022})
    with library.editing() as data:  # what "Fix my document" does with the document's (old) details
        found, created, how = library.add_csl(data, wrong)
    assert not created and found["key"] == it["key"] and found["csl"]["title"].startswith("Nonlinear")


def test_delete_references_tool(lib):
    with library.editing() as data:
        a, _, _ = library.add_csl(data, ARTICLE)
        b, _, _ = library.add_csl(data, dict(ARTICLE, title="Another paper", DOI="10.1364/oe.2"))
    text, err = tool("delete_references", keys=[a["key"], "Nobody2020"])
    assert err and "nothing was deleted" in text and len(library.load()["items"]) == 2
    out, err = tool("delete_references", keys=[a["key"]])
    assert not err and out["deleted"][0]["key"] == a["key"]
    assert [i["key"] for i in library.load()["items"]] == [b["key"]]


def test_new_tools_are_listed_with_annotations():
    tools = {t["name"]: t for t in mcp_server.tool_list()}
    assert tools["update_reference"]["annotations"]["destructiveHint"] is True
    assert tools["delete_references"]["annotations"]["readOnlyHint"] is False
    assert "update_reference" in mcp_server.INSTRUCTIONS


# ---------- what Claude or ChatGPT changed in the cloud copy while no Citrello tab was open ----------

def test_cloud_merge_brings_in_corrections_and_deletions(lib):
    import webapp
    with library.editing() as data:
        a, _, _ = library.add_csl(data, ARTICLE)
        b, _, _ = library.add_csl(data, dict(ARTICLE, title="Another paper", DOI="10.1364/oe.2"))
    lib_now = library.load()
    theirs = json.loads(json.dumps(lib_now))
    fixed = next(i for i in theirs["items"] if i["id"] == a["id"])
    fixed["csl"]["author"] = [{"family": "Hsu", "given": "Liyi"}]
    fixed.update(edited="2099-01-01T00:00:00+00:00", hand_fields=["author"])
    theirs["items"] = [fixed]
    theirs["connector_deleted"] = [b["id"]]
    webapp.cloud_merge(gzip.compress(json.dumps({"citrello_cloud": 1, "library": theirs, "fulltext": {}}).encode()))
    items = library.load()["items"]
    assert [i["id"] for i in items] == [a["id"]]
    assert items[0]["csl"]["author"] == [{"family": "Hsu", "given": "Liyi"}] and items[0]["hand_fields"] == ["author"]


def test_cloud_merge_brings_in_online_checks_made_while_closed(lib):
    import webapp
    with library.editing() as data:
        a = library.add_csl(data, {"type": "article-journal", "title": "Turbine noise and sleeping birds"})[0]
        b = library.add_csl(data, {"type": "article-journal", "title": "Soil bacteria under alpine meadows"})[0]
    theirs = json.loads(json.dumps(library.load()))
    for it in theirs["items"]:
        it.update(csl=dict(it["csl"], volume="3"), reliability="verified", checks=[], checked_online="2026-12-25T10:00:00+00:00")
    library.edit_item(b["key"], {"volume": "9"})  # corrected in this browser meanwhile: stays
    webapp.cloud_merge(gzip.compress(json.dumps({"citrello_cloud": 1, "library": theirs, "fulltext": {}}).encode()))
    data = library.load()
    a, b = library.get(data, a["key"]), library.get(data, b["key"])
    assert a["csl"]["volume"] == "3" and a["reliability"] == "verified" and a["checked_online"]
    assert b["csl"]["volume"] == "9" and not b.get("checked_online")


def test_cloud_merge_brings_the_papers_word_is_only_checking(lib):
    """A claim checked in Word on a paper that isn't in the library: an open Citrello tab gets it to fetch its text,
    beside the library, never in it."""
    import fulltext
    import webapp
    kept = {"id": "abc-1", "key": "Nash2019", "csl": {"title": "Cable recovery at the end of a wind farm"}, "fulltext": {"words": 3}}
    raw = gzip.compress(json.dumps({"citrello_cloud": 1, "library": {"items": [], "checking": [kept]},
                                    "fulltext": {"abc-1.txt": "The paper's text"}}).encode())
    assert webapp.cloud_merge(raw) == 0 and webapp.cloud_merge(raw) == 0
    data = library.load()
    assert data["items"] == [] and [c["key"] for c in data["checking"]] == ["Nash2019"]
    assert fulltext.read(library.get_any(data, "Nash2019")) == "The paper's text"


def test_cloud_merge_brings_what_word_saved_and_keeps_what_was_added_here(lib):
    """Citrello for Word saved a paper's text and added a paper while this tab had changes of its own: both stay."""
    import fulltext
    import webapp
    with library.editing() as data:
        a = dict(library.add_csl(data, ARTICLE)[0])
    word = json.loads(json.dumps(library.load()))
    word["items"][0]["fulltext"] = {"words": 5, "source": "page"}
    word["items"].append({"id": "w-1", "key": "Reed2021", "csl": {"title": "Reeds in shallow lakes", "DOI": "10.5555/reeds"},
                          "projects": [], "tags": [], "fulltext": {"words": 4}})
    raw = gzip.compress(json.dumps({"citrello_cloud": 1, "library": word,
                                    "fulltext": {a["id"] + ".txt": "The text Word found", "w-1.txt": "All about reeds"}}).encode())
    with library.editing() as data:
        library.add_csl(data, {"title": "Added here meanwhile", "DOI": "10.5555/here"})
    assert webapp.cloud_merge(raw) == 1 and not webapp.same_as_copy(raw)  # (this browser's own paper isn't in the copy)
    data = library.load()
    assert len(data["items"]) == 3
    assert fulltext.read(library.get(data, a["key"])) == "The text Word found"
    assert fulltext.read(library.get(data, "Reed2021")) == "All about reeds"
    ours = webapp.cloud_bundle()[0]
    webapp.cloud_merge(ours)
    assert webapp.same_as_copy(ours)  # nothing new: not sent again


def test_update_word_document_says_what_to_do_when_the_file_isnt_there():
    """An AI often passes a document attached in the chat: the answer says how to get it to Citrello instead."""
    import mcp_server
    with pytest.raises(ValueError) as e:
        mcp_server.t_update_doc("/nowhere/attached-in-chat.docx")
    msg = str(e.value)
    assert msg.startswith("File not found") and "attached it here" in msg
    assert "https://citrello.app/app/?paper and drop attached-in-chat.docx in" in msg


def test_server_errors_are_told_plainly(monkeypatch):
    """In the browser an error answer can come back as a normal reply: the person reads the server's words
    ("That code isn't right"), never a Python error like 'token'."""
    import io
    import bridge_client as bc

    class R(io.BytesIO):
        status = 400
        def __enter__(self): return self
        def __exit__(self, *a): return False
    monkeypatch.setattr(bc.urllib.request, "urlopen", lambda req, timeout=0: R(
        b'{"error": "wrong_code", "error_description": "That code isn\'t right. Check the latest email from Citrello."}'))
    with pytest.raises(bc.BridgeError) as e:
        bc.finish_sign_in("a@example.com", "123456")
    assert "That code isn't right" in str(e.value)
