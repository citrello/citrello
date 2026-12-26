"""What must never happen: a chat deleting a library for good, a chat replacing files, links to private addresses, files
that unpack to gigabytes, another web site reading the desktop app, and a paper's correction taken for the paper."""
import os
import shutil
import subprocess
import time
import xml.etree.ElementTree as ET

import pytest

import app
import citrello_core as core
import doccheck
import fulltext
import library
import mcp_server

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture
def lib(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "HOME", str(tmp_path / "Citrello"))
    keys = []
    with library.editing() as data:
        for i, name in enumerate(["wind", "soil", "river"]):
            it, _, _ = library.add_csl(data, {"type": "article-journal", "title": f"A long study of {name} measurements in the field",
                                              "author": [{"family": f"Smith{name}"}], "issued": {"date-parts": [[2010 + i]]}},
                                       source="test", project="Thesis")
            keys.append(it["key"])
    return keys


def test_deleted_references_come_back(lib):
    fulltext.attach(lib[0], "The wind was measured every hour of the day. " * 100, "page")
    out = mcp_server.t_delete([lib[0]])
    assert "30 days" in out["undo"]
    data = library.load()
    assert [it["key"] for it in data["items"]] == lib[1:] and data["trash"][0]["item"]["key"] == lib[0]
    assert library.restore_deleted([data["trash"][0]["item"]["id"]]) == 1
    data = library.load()
    assert {it["key"] for it in data["items"]} == set(lib) and not data["trash"]
    assert mcp_server.t_read_paper(lib[0])["full_text"]  # with its text


def test_deleted_references_go_for_good_after_a_month(lib):
    fulltext.attach(lib[0], "The wind was measured every hour of the day. " * 100, "page")
    folder = os.path.join(library.HOME, "fulltext")
    library.delete([lib[0]])
    assert len(os.listdir(folder)) == 1
    with library.editing() as data:
        data["trash"][0]["at"] = time.time() - 31 * 86400
    assert not library.load()["trash"] and not os.listdir(folder)
    library.delete([lib[1]])
    assert library.empty_trash() == 1 and not library.load()["trash"]


def test_a_chat_deletes_a_few_at_a_time(lib):
    with pytest.raises(ValueError, match="At most 25"):
        mcp_server.t_delete([f"K{i}" for i in range(26)])


def test_a_chat_never_replaces_a_file(lib, tmp_path):
    mine = tmp_path / "chapter.docx"
    mine.write_bytes(b"mine")
    out = mcp_server.t_create_doc(f"Text [@{lib[0]}].", str(mine))
    assert out["saved_to"].endswith("chapter (2).docx") and mine.read_bytes() == b"mine"
    for path in ("notes.txt", ".bashrc", "app.py"):
        with pytest.raises(ValueError, match="must end in"):
            mcp_server.t_create_doc("Text", str(tmp_path / path))
        with pytest.raises(ValueError, match="must end in"):
            mcp_server.t_bibtex(output_path=str(tmp_path / path))
    bib = tmp_path / "refs.bib"
    bib.write_text("by hand")
    mcp_server.t_bibtex(output_path=str(bib))
    assert "wind measurements" in bib.read_text() and (tmp_path / "refs.bib.bak").read_text() == "by hand"


@pytest.mark.parametrize("url", ["http://localhost:8585/", "http://127.0.0.1/", "http://10.0.0.1/a", "http://192.168.1.1/", "http://169.254.169.254/latest",
                                 "http://[::1]/", "http://router/", "http://nas.local/", "http://2130706433/", "http://0x7f000001/", "file:///etc/passwd", "ftp://example.org/x"])
def test_private_addresses_are_refused(url, monkeypatch):
    monkeypatch.delenv("CITRELLO_LOCAL_PAGES", raising=False)
    with pytest.raises(ValueError):
        core.public_address(url)
    assert core.public_address("https://www.nature.com/articles/nature14539")


def test_files_with_their_own_entities_are_refused():
    bomb = '<!DOCTYPE x [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;">]>'
    with pytest.raises(ValueError):
        library.parse_endnote_xml(bomb + "<xml><records><record><titles><title>&b;</title></titles></record></records></xml>")
    with pytest.raises(ET.ParseError):
        core.parse_xml((bomb + "<x/>").encode("utf-16"))
    assert doccheck._endnote_items("<EndNote><Cite><record><titles><title>A paper</title></titles></record></Cite></EndNote>")


def test_the_desktop_app_answers_this_computer_only():
    h = app.Handler.__new__(app.Handler)
    for host, ok in [("localhost:8585", True), ("127.0.0.1:8585", True), ("[::1]:8585", True), ("evil.example.com:8585", False),
                     ("localhost.evil.example.com", False)]:
        h.headers = {"Host": host}
        assert h.right_host() is ok, host


def test_a_correction_or_supplement_is_not_the_paper(monkeypatch):
    title = "Measured scour around offshore monopiles in the southern sea"
    raw = f"Olsen P, Berg K. {title}. Coastal Eng 2019;12:34-45."
    who = [{"family": "Olsen"}, {"family": "Berg"}]
    records = [{"DOI": "10.1000/abc.s001", "type": "component", "title": [title], "author": who},
               {"DOI": "10.1000/corr", "type": "journal-article", "title": [f"Correction: {title}"], "author": who},
               {"DOI": "10.1000/corr2", "type": "journal-article", "title": [f"Author Correction: {title}"], "author": who},
               {"DOI": "10.1000/abc", "type": "journal-article", "title": [title], "author": who}]
    monkeypatch.setattr(core, "http_json", lambda *a, **k: ({"message": {"items": records}}, {}))
    assert core._title_search(raw, {"title": title}, {})["DOI"] == "10.1000/abc"
    cited = raw.replace(title, f"Correction: {title}")
    assert core._title_search(cited, {"title": f"Correction: {title}"}, {})["DOI"] == "10.1000/corr"


def test_same_title_by_other_people_is_another_paper():
    a = {"title": "Introduction to the special issue", "author": [{"family": "Hart"}], "issued": {"date-parts": [[2011]]}}
    b = {"title": "Introduction to the special issue", "author": [{"family": "Moss"}], "issued": {"date-parts": [[2018]]}, "DOI": "10.1/x"}
    assert not library._same_record(a, b)
    assert library._same_record(a, dict(a, DOI="10.1/x"))
