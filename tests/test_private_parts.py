"""The private parts (in citrello/citrello-private) never land in this public repository by accident: the deploy
copies them into bridge/src/ only on GitHub's machines. Here only the stand-ins may be."""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_only_the_stand_ins_are_public():
    src = os.path.join(ROOT, "bridge", "src")
    ai = open(os.path.join(src, "ai.js"), encoding="utf-8").read()
    assert "SYSTEM" not in ai and "Anthropic" not in ai and "aren't part of this copy" in ai  # no prompts, no models
    billing = open(os.path.join(src, "billing.js"), encoding="utf-8").read()
    assert "checkout/sessions" not in billing and "aren't available in this copy" in billing
    admin = open(os.path.join(src, "admin.js"), encoding="utf-8").read()
    assert "<!doctype" not in admin.lower()
    assert not os.path.exists(os.path.join(ROOT, "bridge", "scripts", "stripe-setup.mjs"))
    assert not os.path.exists(os.path.join(ROOT, "extension"))
