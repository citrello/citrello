"""Claude checks through the bridge (local wrangler dev), with a pretend Claude API (tests/anthropic_mock.py).

The bridge must run with ANTHROPIC_BASE_URL=http://127.0.0.1:8799, ANTHROPIC_API_KEY=test-key,
DEV_RETURN_CODES=1 and ADMIN_TOKEN=testadmin (see .github/workflows/bridge.yml), then:
  CITRELLO_BRIDGE_E2E=1 CITRELLO_BRIDGE=http://localhost:8787 pytest tests/test_bridge_ai_e2e.py
"""
import json
import os
import time

import pytest

pytestmark = pytest.mark.skipif(os.environ.get("CITRELLO_BRIDGE_E2E") != "1", reason="needs a running bridge")

import anthropic_mock  # noqa: E402
from test_bridge_e2e import call  # noqa: E402


@pytest.fixture(scope="module")
def claude():
    srv = anthropic_mock.start()
    yield anthropic_mock.SEEN
    srv.stop()


def sign_in(email):
    st, _, raw = call("POST", "/api/auth/start", {"email": email})
    code = json.loads(raw)["dev_code"]
    st, _, raw = call("POST", "/api/auth/verify", {"email": email, "code": code, "device_name": "test"})
    assert st == 200
    return {"Authorization": "Bearer " + json.loads(raw)["token"]}


ITEM = {"id": "0", "claim": "Leaving the cables buried doubled the cost.",
        "papers": [{"ref": "0", "title": "Sustainable decommissioning", "passages": [
            "Removing the subsea export cables accounted for 42% of the total decommissioning cost. Leaving the cables buried in place halved that cost."]}]}


def test_claude_checks(claude):
    assert call("POST", "/api/ai/judge", {"items": [ITEM]})[0] == 401  # signed-in accounts only
    me = sign_in(f"ai{int(time.time())}@example.com")
    st, _, raw = call("GET", "/api/ai/quota", headers=me)
    q = json.loads(raw)
    assert st == 200 and q == dict(q, credits=100, bonus=100, plan=None, checks_left=33, ready=True)  # 100 free credits
    assert q["costs"] == {"claim": 3, "library": 8, "web": 25, "card": 1}

    # a verdict with the exact words from the paper: 3 credits per paper checked
    st, _, raw = call("POST", "/api/ai/judge", {"items": [ITEM]}, headers=me)
    assert st == 200, raw
    r = json.loads(raw)
    assert r["results"] == [dict(r["results"][0], id="0", paper="0", verdict="contradicts", passage=1)]
    assert "halved that cost" in r["results"][0]["quote"] and r["quota"]["credits"] == 97
    sent = claude[-1]
    assert sent["key"] == "test-key" and sent["body"]["model"] == "claude-sonnet-5-5"
    assert sent["body"]["output_config"]["format"]["type"] == "json_schema"  # a structured answer
    assert sent["body"]["fallbacks"] == "default"

    # finding a better source in the library: 8 credits a sentence, open to everyone with credits
    two = [dict(ITEM["papers"][0], ref=str(i)) for i in range(2)]
    st, _, raw = call("POST", "/api/ai/judge", {"kind": "library", "items": [dict(ITEM, papers=two)]}, headers=me)
    r = json.loads(raw)
    assert st == 200 and r["quota"]["credits"] == 89
    # the same sentence again (open-access papers, when the library has none): not charged again, a few times at most
    find = {"kind": "library", "find": r["find"], "items": [ITEM]}
    st, _, raw = call("POST", "/api/ai/find-words", {"claim": ITEM["claim"], "find": r["find"]}, headers=me)
    assert st == 200 and len(json.loads(raw)["queries"]) == 4
    other = dict(find, items=[dict(ITEM, claim="Another sentence altogether, about something else.")])
    assert call("POST", "/api/ai/judge", other, headers=me)[0] == 409     # paid for this sentence only
    for _ in range(4):
        st, _, raw = call("POST", "/api/ai/judge", find, headers=me)
        assert st == 200 and json.loads(raw)["quota"]["credits"] == 89 and json.loads(raw)["find"] == r["find"]
    n = len(claude)
    st, _, raw = call("POST", "/api/ai/judge", find, headers=me)
    assert st == 409 and json.loads(raw)["error"] == "find_over" and len(claude) == n

    # not enough credits left: a plain message, nothing sent to Claude
    email = json.loads(call("GET", "/api/me", headers=me)[2])["user"]["email"]
    admin = {"Authorization": "Bearer testadmin"}
    assert call("POST", "/admin/credits", {"email": email, "credits": -88})[0] == 401  # admin only
    st, _, raw = call("POST", "/admin/credits", {"email": email, "credits": -88, "why": "test"}, headers=admin)
    assert st == 200 and json.loads(raw)["balance"]["credits"] == 1
    n = len(claude)
    st, _, raw = call("POST", "/api/ai/judge", {"items": [ITEM]}, headers=me)
    d = json.loads(raw)
    assert st == 402 and d["error"] == "no_credits" and "Choose a plan" in d["error_description"] and len(claude) == n
    assert call("POST", "/api/ai/find-words", {"claim": ITEM["claim"]}, headers=me)[0] == 402 and len(claude) == n
    # credits given by hand (support, testers)
    assert json.loads(call("POST", "/admin/credits", {"email": email, "credits": 500}, headers=admin)[2])["balance"]["credits"] == 501
    assert call("POST", "/admin/credits", {"email": "nobody@example.com", "credits": 5}, headers=admin)[0] == 404
    assert call("POST", "/api/ai/judge", {"items": [ITEM]}, headers=me)[0] == 200

    # finding papers on the web is switched off (a web search can't show that none exists)
    n = len(claude)
    st, _, raw = call("POST", "/api/ai/find-web", {"claim": "Cable recovery is the costliest step."}, headers=me)
    assert st == 410 and json.loads(raw)["error"] == "not_offered" and len(claude) == n   # Claude wasn't asked
    assert call("POST", "/api/ai/judge", {"items": []}, headers=me)[0] == 400


def test_cloud_copy_endpoints():
    """The cloud copy of a web-app library: signed-in accounts, gzip files only, one per account, deleted with it."""
    import gzip
    assert call("GET", "/api/cloud")[0] == 401
    me = sign_in(f"cloud{int(time.time())}@example.com")
    st, _, raw = call("GET", "/api/cloud", headers=me)
    assert st == 200 and json.loads(raw) == dict(json.loads(raw), ready=True, exists=False)
    import http.client
    from test_bridge_e2e import U

    def put(body, extra=None):
        c = http.client.HTTPConnection(U.hostname, U.port or 80, timeout=30)
        c.request("PUT", "/api/cloud", body, {**me, "X-Items": "2", "X-Texts": "1", "X-Device": "browser-test", **(extra or {})})
        r = c.getresponse()
        return r.status, json.loads(r.read())
    assert put(b"not gzip")[0] == 400
    data = gzip.compress(json.dumps({"citrello_cloud": 1, "library": {"items": []}, "fulltext": {}}).encode())
    st, info = put(data)
    assert st == 200 and info["exists"] and info["items"] == 2 and info["texts"] == 1 and info["device"] == "browser-test"
    c = http.client.HTTPConnection(U.hostname, U.port or 80, timeout=30)
    c.request("GET", "/api/cloud/data", headers=me)
    r = c.getresponse()
    assert r.status == 200 and r.read() == data
    assert call("DELETE", "/api/cloud", headers=me)[0] == 200
    assert json.loads(call("GET", "/api/cloud", headers=me)[2])["exists"] is False


PAPER = ("Offshore wind farms must be removed at the end of their life, and the costs of decommissioning are rarely "
         "published by operators. We modelled the decommissioning of a 300 MW farm with 60 turbines in the North Sea. "
         "Removing the subsea export cables accounted for 42% of the total decommissioning cost in our model. "
         "Vessel day rates were the largest uncertainty in every scenario we ran. ") * 6


def test_paper_cards(claude):
    """A paper card: the small model reads the paper's text, 1 credit per paper; the answer is a card per paper."""
    papers = [{"ref": "Topham2017", "title": "Sustainable decommissioning", "text": PAPER},
              {"ref": "Short2020", "title": "Too short", "text": "Only an abstract."}]  # too little text: not sent, not charged
    assert call("POST", "/api/ai/card", {"papers": papers})[0] == 401
    me = sign_in(f"card{int(time.time())}@example.com")
    st, _, raw = call("POST", "/api/ai/card", {"papers": papers}, headers=me)
    assert st == 200, raw
    r = json.loads(raw)
    assert [c["ref"] for c in r["cards"]] == ["Topham2017"] and r["quota"]["credits"] == 99
    c = r["cards"][0]
    assert c["findings"] and c["findings"][0]["quote"] in PAPER and c["question"]
    sent = claude[-1]["body"]
    assert sent["model"] == "claude-haiku-5-5" and sent["output_config"]["format"]["type"] == "json_schema"
    assert "Short2020" not in sent["messages"][0]["content"]
    assert call("POST", "/api/ai/card", {"papers": [papers[1]]}, headers=me)[0] == 400  # nothing worth reading
