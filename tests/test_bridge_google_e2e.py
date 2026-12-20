"""'Continue with Google' against a local bridge (wrangler dev with GOOGLE_CLIENT_ID and GOOGLE_CERTS_URL pointing at
tests/google_mock.py): a good ID token signs in; a token for another app, expired, unverified or wrongly signed doesn't.

  CITRELLO_BRIDGE_E2E=1 CITRELLO_BRIDGE=http://localhost:8787 pytest tests/test_bridge_google_e2e.py
"""
import os
import time

import pytest

pytestmark = pytest.mark.skipif(os.environ.get("CITRELLO_BRIDGE_E2E") != "1", reason="needs a running bridge")

import bridge_client as bc  # noqa: E402

google_mock = pytest.importorskip("google_mock")  # tests/ is on the path (conftest)


@pytest.fixture(autouse=True)
def _account(tmp_path, monkeypatch):
    monkeypatch.setattr(bc, "ACCOUNT_FILE", str(tmp_path / "account.json"), raising=False)
    google_mock.start()
    yield
    try:
        bc.sign_out()
    except Exception:
        pass


def test_the_server_offers_google():
    assert bc.sign_in_options()["google_client_id"] == google_mock.CLIENT_ID


def test_continue_with_google():
    email = f"g{int(time.time() * 1000)}@example.org"
    user = bc.google_sign_in(google_mock.id_token(email.upper()), newsletter=True, terms=True)
    assert user["email"] == email and user["newsletter"]
    me = bc.account_info()
    assert me["user"]["email"] == email
    # the same Google account again: the same Citrello account
    again = bc.google_sign_in(google_mock.id_token(email), terms=True)
    assert again["id"] == user["id"]


@pytest.mark.parametrize("bad, says", [
    (lambda e: google_mock.id_token(e, aud="someone-else.apps.googleusercontent.com"), "didn't work"),
    (lambda e: google_mock.id_token(e, exp_in=-60), "took too long"),
    (lambda e: google_mock.id_token(e, verified=False), "didn't confirm"),
    (lambda e: google_mock.id_token(e, key=google_mock.other_key()), "didn't work"),
    (lambda e: google_mock.id_token(e, iss="https://evil.example"), "didn't work"),
    (lambda e: "not-a-token", "didn't work"),
])
def test_tokens_that_are_refused(bad, says):
    with pytest.raises(bc.BridgeError) as e:
        bc.google_sign_in(bad("nope@example.org"), terms=True)
    assert says in str(e.value)
    assert not bc.load_account()
