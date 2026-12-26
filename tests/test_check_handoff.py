"""citrello.app's checker hands the app the paper with its results: the app keeps them as they are (no second
check), unless they look incomplete or were made offline; then it checks the paper itself."""
import json
import os
import time

import pytest


@pytest.fixture()
def app_mod(tmp_path, monkeypatch):
    monkeypatch.setenv("CITRELLO_HOME", str(tmp_path))
    monkeypatch.setenv("CITRELLO_NO_USAGE", "1")
    import library
    monkeypatch.setattr(library, "HOME", str(tmp_path))
    import app
    return app


def sample(tmp_path):
    import doccheck
    return doccheck.sample_paper()


def fake_report(online=True):
    return {"source": "word", "manager": "typed by hand", "managers": [], "online": online, "references": 1,
            "counts": {"verified": 1, "check": 0, "problem": 0}, "duplicates": [], "citation_issues": [],
            "refs": [{"number": 1, "csl": {"title": "Sustainable decommissioning of an offshore wind farm", "type": "article-journal"},
                      "raw": "[1] Topham…", "checks": [], "reliability": "verified"}]}


def test_results_from_the_website_are_kept(app_mod, tmp_path):
    cid = app_mod.start_check("paper.docx", sample(tmp_path), run_now=False)
    assert app_mod.CHECKS[cid]["state"] == "waiting"
    assert app_mod.use_report(cid, fake_report())
    c = app_mod.CHECKS[cid]
    assert c["state"] == "done" and c["report"]["references"] == 1
    # kept for Recent documents, and read back the same
    saved = json.load(open(os.path.join(c["dir"], "check.json"), encoding="utf-8"))
    assert saved["report"]["refs"][0]["csl"]["title"].startswith("Sustainable")
    assert app_mod.recent_checks()[0]["id"] == cid


@pytest.mark.parametrize("bad", [None, {}, {"refs": "x"}, fake_report(online=False),
                                 {**fake_report(), "refs": [{"number": 1}]}])
def test_incomplete_or_offline_results_are_not_used(app_mod, tmp_path, bad):
    cid = app_mod.start_check("paper.docx", sample(tmp_path), run_now=False)
    assert not app_mod.use_report(cid, bad)
    assert app_mod.CHECKS[cid]["state"] == "waiting"  # the request handler then checks the paper itself
    app_mod.CHECKS[cid]["run"]()
    assert app_mod.CHECKS[cid]["state"] == "done" and app_mod.CHECKS[cid]["report"]["references"] == 6


def test_a_check_already_done_is_not_replaced(app_mod, tmp_path):
    cid = app_mod.start_check("paper.docx", sample(tmp_path))
    for _ in range(200):
        if app_mod.CHECKS[cid]["state"] != "checking":
            break
        time.sleep(0.05)
    assert not app_mod.use_report(cid, fake_report())
