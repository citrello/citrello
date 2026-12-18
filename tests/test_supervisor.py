"""Paper cards (supervisor.py): the text Claude reads, quotes checked against the paper, cards kept in the library
and given to the connector. Claude itself is tested through the bridge in test_bridge_ai_e2e.py."""
import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
import fulltext  # noqa: E402
import library  # noqa: E402
import supervisor  # noqa: E402

TEXT = ("Sustainable decommissioning of an offshore wind farm. Abstract. Offshore wind farms must be removed at the end "
        "of their life. We modelled a 300 MW farm with 60 turbines in the North Sea.\n" + "Background paragraph. " * 400 +
        "\n4. Results\nRemoving the subsea export cables accounted for 42% of the total decommis-\nsioning cost. "
        "Vessel day rates were the largest uncertainty in every scenario.\n" + "Discussion text. " * 200)


@pytest.fixture
def lib(monkeypatch):
    monkeypatch.setenv("CITRELLO_NO_USAGE", "1")
    saved = library.load()
    with library.editing() as data:
        data.update(items=[], projects=[])
        library.add_csl(data, {"type": "article-journal", "title": "Sustainable decommissioning of an offshore wind farm",
                               "author": [{"family": "Topham", "given": "Eva"}], "issued": {"date-parts": [[2017]]}}, None, "test")
        library.add_csl(data, {"type": "article-journal", "title": "Deep learning",
                               "author": [{"family": "LeCun", "given": "Yann"}], "issued": {"date-parts": [[2015]]}}, None, "test")
    key = library.load()["items"][0]["key"]
    fulltext.attach(key, TEXT, "page")
    yield key
    with library.editing() as data:
        data.clear()
        data.update(saved)


def test_card_text_keeps_the_start_and_the_results():
    assert supervisor.card_text("short text") == "short text"
    long = "Title and abstract. " + "x " * 30000 + "\n5. Results\nThe key result is here.\n" + "y " * 30000
    t = supervisor.card_text(long)
    assert len(t) <= supervisor.MAX_SEND + 20 and t.startswith("Title and abstract.") and "The key result is here." in t


def test_quotes_are_found_whatever_the_spaces_and_hyphens():
    assert supervisor.quote_in("accounted for 42% of the total decommissioning cost", TEXT)  # "decommis-\nsioning"
    assert supervisor.quote_in("Vessel day rates were the largest uncertainty", TEXT.replace("Vessel day", "Vessel  day"))
    assert not supervisor.quote_in("accounted for 24% of the total decommissioning cost", TEXT)
    assert not supervisor.quote_in("the", TEXT)  # too short to prove anything


def test_inputs_needing_and_save(lib):
    other = [it["key"] for it in library.load()["items"] if it["key"] != lib][0]
    assert supervisor.needing() == [lib]  # the other paper has no text
    papers = supervisor.inputs([lib, other])
    assert [p["ref"] for p in papers] == [lib] and "42%" in papers[0]["text"]
    card = supervisor.save(lib, {"question": "How much does decommissioning cost?", "method": "A cost model.",
                                 "findings": [{"finding": "Cables are 42% of the cost.",
                                               "quote": "accounted for 42% of the total decommissioning cost"},
                                              {"finding": "Made up.", "quote": "This sentence is not in the paper at all."}],
                                 "limitations": "", "keywords": ["offshore wind", "costs"]})
    assert card["findings"][0]["quote"] and card["findings"][1]["quote"] == ""  # the made-up quote is dropped
    assert library.get(library.load(), lib)["card"] == card and supervisor.needing() == []
    assert supervisor.inputs([lib]) == []  # has a card now
    with pytest.raises(ValueError):
        supervisor.save("Nobody2000", {})


def test_app_endpoints_and_connector(lib, monkeypatch):
    import webapp
    import mcp_server

    def post(path, body):
        st, _, _, out = webapp.handle("POST", path, {"Content-Type": "application/json"}, json.dumps(body).encode())
        return st, json.loads(out)
    st, d = post("/api/supervisor/cards-needed", {})
    assert st == 200 and d["n"] == 1
    st, d = post("/api/supervisor/card-input", {"keys": []})
    assert [p["ref"] for p in d["papers"]] == [lib] and d["waiting"] == 1
    st, d = post("/api/supervisor/card-save", {"key": lib, "card": {"question": "Q?", "findings": [
        {"finding": "Vessels are uncertain.", "quote": "Vessel day rates were the largest uncertainty"}]}})
    assert st == 200 and d["card"]["findings"][0]["quote"]
    st, _, _, out = webapp.handle("GET", "/api/library/item?key=" + lib, {}, b"")
    assert json.loads(out)["card"]["question"] == "Q?"
    assert mcp_server.t_get(lib)["paper_card"]["question"] == "Q?"
    assert mcp_server.t_read_paper(lib, "vessel")["paper_card"]["findings"]
    assert post("/api/supervisor/card-save", {"key": "Nobody2000", "card": {}})[0] == 404
