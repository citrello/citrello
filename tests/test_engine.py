"""The engine that runs Citrello in the browser (Pyodide) comes from citrello.app itself: packaging/build_web_check.py."""
import importlib.util
import os
import re

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture
def build():
    spec = importlib.util.spec_from_file_location("build_web_check", os.path.join(ROOT, "packaging", "build_web_check.py"))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_the_pages_load_the_engine_that_is_built(build):
    for name in ("app/worker.js", "check-worker.js"):
        js = open(os.path.join(ROOT, "site", "public", name), encoding="utf-8").read()
        assert re.search(r'const PYODIDE = new URL\("([^"]+)"', js).group(1) == f"/engine/{build.ENGINE_VERSION}/"
        assert "jsdelivr" not in js
        for packages in re.findall(r"loadPackage\(\[([^\]]+)\]", js):  # a page can't ask for one that isn't there
            assert {p.strip(' "') for p in packages.split(",")} <= set(build.APP_PYODIDE)


def test_what_a_package_needs_comes_with_it(build):
    lock = {"packages": {n: {"file_name": n + ".whl", "sha256": "f" + n, "depends": d} for n, d in {
        "lxml": [], "micropip": ["packaging"], "packaging": [], "typing-extensions": [], "sqlite3": [], "ssl": ["openssl"],
        "openssl": [], "pyyaml": [], "numpy": []}.items()}}
    files = build.engine_files(lock)
    assert files["openssl.whl"] == "fopenssl" and "packaging.whl" in files and "numpy.whl" not in files


def test_a_refused_download_is_tried_again_and_a_wrong_file_stops_the_build(build, tmp_path, monkeypatch):
    import hashlib
    import io
    answers = [OSError("403"), io.BytesIO(b"engine"), io.BytesIO(b"something else")]

    def urlopen(url, timeout):
        a = answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return a
    monkeypatch.setattr(build, "ENGINE_OUT", str(tmp_path))
    monkeypatch.setattr(build.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(build.time, "sleep", lambda s: None)
    sha = hashlib.sha256(b"engine").hexdigest()
    build._fetch("a.js", sha)
    assert (tmp_path / "a.js").read_bytes() == b"engine"
    build._fetch("a.js", sha)  # here already: not downloaded again
    assert len(answers) == 1
    with pytest.raises(SystemExit):
        build._fetch("b.js", sha)
    assert not (tmp_path / "b.js").exists()
