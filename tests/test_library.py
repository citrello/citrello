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
