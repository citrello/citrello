"""Where people stop when they sign in: /admin/signins (needs a local bridge, see test_bridge_e2e.py)."""
import json
import os
import time

import pytest

if not os.environ.get("CITRELLO_BRIDGE_E2E"):
    pytest.skip("needs a local bridge", allow_module_level=True)

import test_bridge_e2e as B  # noqa: E402


def signins():
    st, _, raw = B.call("GET", "/admin/signins", headers={"Authorization": "Bearer testreader"})
    assert st == 200, raw
    return json.loads(raw)


def count(data, step, place):
    return sum(s["n"] for s in data["steps"] if s["step"] == step and s["place"] == place)


def test_an_unfinished_sign_in_says_where_when_and_what_happened():
    who = f"stopped{int(time.time() * 1000)}@uni-somewhere.ac.uk"
    before = signins()
    B.call("POST", "/api/auth/start", {"email": who, "device_name": "Chrome (web app)"})
    B.call("POST", "/api/auth/verify", {"email": who, "code": "000000"})
    after = signins()
    row = [u for u in after["unfinished"] if u["who"] == f"st…({len(who.split('@')[0])})" and u["domain"] == "uni-somewhere.ac.uk"][0]
    assert row["place"] == "web" and row["wrong_codes"] == 1 and row["email_sent"] is True
    assert row["still_valid"] and not row["has_account"] and not row["test"] and row["last_code_at"]
    assert who not in json.dumps(after)  # the address is masked
    assert count(after, "asked", "web") == count(before, "asked", "web") + 1
    assert count(after, "wrong_code", "web") == count(before, "wrong_code", "web") + 1


def test_a_finished_sign_in_leaves_the_list_and_counts():
    who = f"finished{int(time.time() * 1000)}@uni-somewhere.ac.uk"
    before = signins()
    code = json.loads(B.call("POST", "/api/auth/start", {"email": who, "device_name": "Word (web app)"})[2])["dev_code"]
    B.call("POST", "/api/auth/verify", {"email": who, "code": code})
    after = signins()
    assert not [u for u in after["unfinished"] if u["who"] == f"fi…({len(who.split('@')[0])})"]
    assert sum(s["n"] for s in after["steps"] if s["step"] == "signed_in") == sum(s["n"] for s in before["steps"] if s["step"] == "signed_in") + 1


def test_signins_needs_the_key():
    assert B.call("GET", "/admin/signins")[0] in (401, 403)
