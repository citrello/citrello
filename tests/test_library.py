import builtins
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import library  # noqa: E402


def test_load_and_save_wait_while_windows_holds_the_file(monkeypatch):
    # Windows: reading library.json while it's being replaced (or replacing it while it's read) fails for a moment
    before = library.load()
    try:
        library._save({"items": [{"id": "a"}], "projects": []})
        real_open, real_replace, n = builtins.open, os.replace, {"open": 0, "replace": 0}

        def flaky_open(path, *a, **k):
            if str(path) == library.library_path() and n["open"] < 2:
                n["open"] += 1
                raise PermissionError(13, "Permission denied")
            return real_open(path, *a, **k)

        def flaky_replace(src, dst):
            if n["replace"] < 2:
                n["replace"] += 1
                raise PermissionError(13, "Permission denied")
            return real_replace(src, dst)
        monkeypatch.setattr(builtins, "open", flaky_open)
        monkeypatch.setattr(os, "replace", flaky_replace)
        assert library.load()["items"][0]["id"] == "a"
        library._save({"items": [{"id": "b"}], "projects": []})
        assert library.load()["items"][0]["id"] == "b" and n == {"open": 2, "replace": 2}
        monkeypatch.undo()
    finally:
        library._save(before)


def test_rename_and_delete_a_project(tmp_path, monkeypatch):
    import latex
    monkeypatch.setattr(latex, "EXPORTS_FILE", str(tmp_path / "exports.json"))
    before = library.load()
    try:
        library._save({"items": [
            {"id": "1", "key": "a2020", "projects": ["Thesis", "Grant"], "csl": {"title": "A", "type": "article-journal", "issued": {"date-parts": [[2020]]}}},
            {"id": "2", "key": "b2021", "projects": ["Thesis"], "csl": {"title": "B", "type": "article-journal", "issued": {"date-parts": [[2021]]}}},
            {"id": "3", "key": "c2022", "projects": [], "csl": {"title": "C", "type": "article-journal", "issued": {"date-parts": [[2022]]}}}],
            "projects": ["Thesis", "Grant", "Empty"]})
        bib = tmp_path / "thesis.bib"
        latex.add_export("Thesis", str(bib))
        assert "a2020" in bib.read_text() and "b2021" in bib.read_text()
        # rename: everywhere, and the .bib follows the new name (never emptied on the way)
        assert library.rename_project("Thesis", "PhD thesis") == 2
        d = library.load()
        assert d["projects"] == ["PhD thesis", "Grant", "Empty"]
        assert [it["projects"] for it in d["items"]] == [["PhD thesis", "Grant"], ["PhD thesis"], []]
        assert [e["project"] for e in latex.list_exports()] == ["PhD thesis"] and "b2021" in bib.read_text()
        # renaming onto an existing project merges them
        assert library.rename_project("Grant", "PhD thesis") == 1
        d = library.load()
        assert d["projects"] == ["PhD thesis", "Empty"] and d["items"][0]["projects"] == ["PhD thesis"]
        # delete: the references stay, the .bib is kept as it was (no longer updated)
        text = bib.read_text()
        assert library.delete_project("PhD thesis") == 2
        d = library.load()
        assert len(d["items"]) == 3 and d["projects"] == ["Empty"] and all(not it["projects"] for it in d["items"])
        assert latex.list_exports() == [] and bib.read_text() == text
        assert library.delete_project("Empty") == 0 and library.load()["projects"] == []
        import pytest
        with pytest.raises(ValueError):
            library.rename_project("Nope", "X")
        with pytest.raises(ValueError):
            library.rename_project("Empty", " ")
    finally:
        library._save(before)


def test_no_answer_online_is_never_a_problem_with_the_paper(monkeypatch):
    import citrello_core as core
    with library.editing() as d:
        d["items"].clear()
        for i in range(4):
            library.add_csl(d, {"type": "article-journal", "title": f"Bird migration over inland lake number {i}",
                                "author": [{"family": f"Hart{i}"}], "issued": {"date-parts": [[2020]]}}, source="t")
    before = [(it["key"], it.get("reliability"), it["csl"]) for it in library.load()["items"]]
    monkeypatch.setattr(core, "crossref_lookup", lambda *a, **k: (None, None, {"error": "No connection to Crossref (x)"}))
    out = library.verify()
    assert out["problems"] == [] and len(out["not_checked"]) == 4 and "Crossref (" not in out["stopped"]
    assert [(it["key"], it.get("reliability"), it["csl"]) for it in library.load()["items"]] == before
