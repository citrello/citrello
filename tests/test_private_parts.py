"""Parts of Citrello are developed privately (the server, the website's pages, the claim check, Citrello for Word, the
browser extension). The deploys put them in place on GitHub's machines only: here only their stand-ins may be."""
import os
import subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PRIVATE = ("bridge/", "extension/", "docs/", "tools/", ".claude/", "site/public/word/", "site/public/img/", "site/wrangler.toml",
           "site/public/app/find.js", "tests/test_bridge_", "tests/test_word_", "tests/test_web_app.py", "tests/office_mock.js")


def test_only_the_stand_ins_are_public():
    tracked = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True).stdout.split("\n")
    assert [f for f in tracked if f.startswith(PRIVATE) or (f.startswith("site/public/") and f.endswith(".html") and "/app/" not in f)] == []
    for name in ("sources.py", "supervisor.py", "docconvert.py"):
        kept = subprocess.run(["git", "show", f":{name}"], cwd=ROOT, capture_output=True, text=True).stdout
        assert "This is a stand-in" in kept and len(kept) < 2000, name
