"""A library's copy with less than the document: what only the document has stays (library.fill_gaps, app.word_render)."""
import app
import library

FULL = {"type": "article-journal", "title": "Naps and the memory of made-up words", "author": [{"family": "Rivera", "given": "Ana"}],
        "issued": {"date-parts": [[2021]]}, "container-title": "Journal of Examples", "volume": "12", "issue": "3", "page": "45-58",
        "DOI": "10.5555/nap.2021"}
SHORT = {k: FULL[k] for k in ("type", "title", "author", "issued", "container-title")}


def test_missing_details_come_from_the_document():
    assert library.fill_gaps(SHORT, FULL) == FULL
    assert library.fill_gaps(dict(SHORT, **{"container-title": "J. Examples"}), dict(FULL, **{"container-title": "Journal Examples"}))["volume"] == "12"
    bare = {k: FULL[k] for k in ("title", "author", "issued")}
    assert library.fill_gaps(dict(bare, type="article"), FULL) == FULL


def test_another_programs_shapes():
    odd = dict(FULL, volume=12, issued={"raw": "in press"}, **{"container-title": ["Journal of Examples"]})
    got = library.fill_gaps(SHORT, odd)
    assert got["volume"] == "12" and got["issued"] == SHORT["issued"] and got["container-title"] == "Journal of Examples"
    assert library.fill_gaps(SHORT, {}) == SHORT


def test_what_the_library_has_never_changes():
    lib = dict(SHORT, volume="13", page="1-9")
    got = library.fill_gaps(lib, FULL)
    assert got["volume"] == "13" and got["page"] == "1-9" and got["issue"] == "3"
    assert lib == dict(SHORT, volume="13", page="1-9")  # the record itself isn't touched
    assert library.fill_gaps(FULL, None) == library.fill_gaps(FULL, SHORT) == FULL


def test_another_version_or_an_emptied_field_is_left_alone():
    preprint = dict(SHORT, **{"container-title": "exampleRxiv", "DOI": "10.5555/pre.1"})
    assert library.fill_gaps(preprint, FULL) == preprint
    assert library.fill_gaps(dict(SHORT, **{"container-title": "exampleRxiv"}), FULL) == dict(SHORT, **{"container-title": "exampleRxiv"})
    assert library.fill_gaps(dict(SHORT, issued={"date-parts": [[2017]]}), FULL)["issued"] == {"date-parts": [[2017]]}
    assert "volume" not in library.fill_gaps(dict(SHORT, issued={"date-parts": [[2017]]}), FULL)
    assert "issue" not in library.fill_gaps(SHORT, FULL, hand=["issue"])
    numbered = library.fill_gaps(dict(SHORT, number="e123"), FULL)
    assert numbered["number"] == "e123" and "page" not in numbered


def test_words_reference_list_keeps_them(tmp_path, monkeypatch):
    monkeypatch.setattr(library, "HOME", str(tmp_path))
    with library.editing() as data:
        library.add_csl(data, dict(SHORT), key="rivera2021")
    cite = lambda csl: {"items": [{"key": "rivera2021", "csl": csl}]}  # noqa: E731
    for order in ([cite(FULL)], [cite(FULL), cite(SHORT)], [cite(SHORT), cite(FULL)]):
        text = app.word_render("apa", order)["bibliography"][0]
        assert "12" in text and "45–58" in text and "10.5555/nap.2021" in text, text
    assert "volume" not in library.get(library.load(), "rivera2021")["csl"]  # the library stays as it was
