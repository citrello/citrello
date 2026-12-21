"""Plans and payments through the bridge (local wrangler dev) with a pretend Stripe (tests/stripe_mock.py).

The bridge must run with STRIPE_SECRET_KEY=rk_test_mock, STRIPE_API_BASE=http://127.0.0.1:8798, DEV_RETURN_CODES=1
and ADMIN_TOKEN=testadmin (see .github/workflows/bridge.yml), then:
  CITRELLO_BRIDGE_E2E=1 CITRELLO_BRIDGE=http://localhost:8787 pytest tests/test_bridge_billing_e2e.py
"""
import json
import os
import time

import pytest

pytestmark = pytest.mark.skipif(os.environ.get("CITRELLO_BRIDGE_E2E") != "1", reason="needs a running bridge")

import anthropic_mock  # noqa: E402
import stripe_mock  # noqa: E402
from test_bridge_ai_e2e import ITEM, sign_in  # noqa: E402
from test_bridge_e2e import call  # noqa: E402


@pytest.fixture(scope="module")
def mocks():
    s, c = stripe_mock.start(), anthropic_mock.start()
    yield stripe_mock.STATE
    s.stop()
    c.stop()


def webhook(kind, obj_id):
    return call("POST", "/api/stripe/webhook", {"type": kind, "data": {"object": {"id": obj_id}}})


def test_plans_and_credits(mocks):
    assert call("GET", "/api/billing")[0] == 401
    me = sign_in(f"bill{int(time.time())}@example.com")
    q = lambda: json.loads(call("GET", "/api/ai/quota", headers=me)[2])  # noqa: E731

    # the plans, with Stripe's prices
    st, _, raw = call("GET", "/api/billing", headers=me)
    b = json.loads(raw)
    assert st == 200 and b["credits"] == 100 and b["plan"] is None and b["billing"] is True
    plans = {p["id"]: p for p in b["plans"]}
    assert plans["student"]["credits_per_month"] == 1000 and plans["researcher"]["credits_per_month"] == 4000
    assert plans["student"]["prices"]["month"] == {"id": "price_sm", "amount": 600, "currency": "gbp"}
    assert plans["researcher"]["prices"]["year"]["amount"] == 15000
    assert mocks["seen"][-1][3] == "Bearer rk_test_mock" and mocks["seen"][-1][4] == "2025-03-31.basil"

    # Stripe's payment page (Managed Payments: Stripe is the seller of record)
    st, _, raw = call("POST", "/api/billing/checkout", {"plan": "student", "interval": "month"}, headers=me)
    assert st == 200, raw
    url = json.loads(raw)["url"]
    sid = url.rsplit("/", 1)[1]
    p = mocks["sessions"][sid]["params"]
    assert p["mode"] == "subscription" and p["managed_payments[enabled]"] == "true" and p["line_items[0][price]"] == "price_sm"
    assert p["customer_email"].startswith("bill") and p["client_reference_id"] and p["success_url"].endswith("/thanks?plan=student")
    assert call("POST", "/api/billing/checkout", {"plan": "gold"}, headers=me)[0] == 400

    # nothing changes until Stripe says the payment went through; a made-up session changes nothing
    assert q()["plan"] is None
    assert webhook("checkout.session.completed", "cs_made_up")[0] == 502
    assert q()["plan"] is None
    st, _, raw = webhook("checkout.session.completed", sid)
    assert st == 200 and json.loads(raw)["plan"] == "student", raw
    assert "name" not in json.loads(raw)  # read from Stripe for the greeting ("Hi Sam,"), not sent back
    assert any(m == "GET" and pth.startswith("/v1/subscriptions/") and q.get("expand[0]") == ["customer"] for m, pth, q, *_ in mocks["seen"])
    assert json.loads(raw).get("thanked") is True  # the thank-you email, once: Stripe's next events don't send it again
    st, _, raw = webhook("customer.subscription.created", mocks["sessions"][sid]["subscription"])
    assert st == 200 and "thanked" not in json.loads(raw), raw
    b = q()
    assert b["plan"]["id"] == "student" and b["plan"]["left"] == 1000 and b["credits"] == 1100  # the month's + the free 100

    # the plan's credits are spent first
    two = [dict(ITEM["papers"][0], ref=str(i)) for i in range(2)]
    assert call("POST", "/api/ai/judge", {"items": [dict(ITEM, papers=two)]}, headers=me)[0] == 200
    b = q()
    assert b["plan"]["left"] == 994 and b["bonus"] == 100 and b["credits"] == 1094

    # one plan at a time: switching and cancelling happen on Stripe's page
    assert call("POST", "/api/billing/checkout", {"plan": "researcher"}, headers=me)[0] == 409
    st, _, raw = call("POST", "/api/billing/portal", headers=me)
    assert st == 200 and json.loads(raw)["url"].startswith("https://billing.stripe.test/portal?c=cus_")

    # switched to Researcher: Stripe says so, the bridge reads it back
    sub = mocks["sessions"][sid]["subscription"]
    stripe_mock.set_plan(sub, key="citrello_researcher_monthly")
    st, _, raw = webhook("customer.subscription.updated", sub)
    assert st == 200 and "thanked" not in json.loads(raw), raw
    b = q()
    assert b["plan"]["id"] == "researcher" and b["plan"]["left"] == 3994

    # cancelled in the app: keeps working until the paid month ends; resuming undoes it
    st, _, raw = call("POST", "/api/billing/cancel", {}, headers=me)
    assert st == 200, raw
    b = json.loads(raw)
    assert b["plan"]["id"] == "researcher" and b["plan"]["cancels"] is True and mocks["subs"][sub]["cancel_at_period_end"] is True
    assert q()["plan"]["cancels"] is True
    st, _, raw = call("POST", "/api/billing/cancel", {"resume": True}, headers=me)
    assert st == 200 and json.loads(raw)["plan"]["cancels"] is False and mocks["subs"][sub]["cancel_at_period_end"] is False
    other = sign_in(f"bill-none{int(time.time())}@example.com")
    assert call("POST", "/api/billing/cancel", {}, headers=other)[0] == 404

    # cancelled and ended: back to the free credits that are left
    stripe_mock.set_plan(sub, status="canceled")
    assert webhook("customer.subscription.deleted", sub)[0] == 200
    b = q()
    assert b["plan"] is None and b["credits"] == 100

    # events Citrello doesn't use are acknowledged and ignored
    st, _, raw = call("POST", "/api/stripe/webhook", {"type": "charge.refunded", "data": {"object": {"id": "ch_1"}}})
    assert st == 200 and json.loads(raw)["ignored"] == "charge.refunded"


def test_money_view(mocks):
    """/admin/money (read key): each person's credits and the exact Claude cost of their checks, what their plan costs,
    and Stripe's money by month (paid, fees, net)."""
    assert call("GET", "/admin/money")[0] == 401
    email = f"money{int(time.time())}@example.com"
    me = sign_in(email)
    sid = json.loads(call("POST", "/api/billing/checkout", {"plan": "student", "interval": "year"}, headers=me)[2])["url"].rsplit("/", 1)[1]
    assert webhook("checkout.session.completed", sid)[0] == 200
    assert call("POST", "/api/ai/judge", {"items": [ITEM]}, headers=me)[0] == 200
    mocks["txs"][:] = [{"id": "txn_1", "type": "charge", "amount": 5000, "fee": 410, "net": 4590, "currency": "gbp",
                        "created": int(time.time()) - 60,
                        "fee_details": [{"type": "stripe_fee", "description": "Stripe processing fees", "amount": 235},
                                        {"type": "stripe_fee", "description": "Managed Payments fee", "amount": 175}]},
                       {"id": "txn_3", "type": "stripe_fee", "amount": -25, "fee": 0, "net": -25, "currency": "gbp",
                        "created": int(time.time()) - 50},
                       {"id": "txn_2", "type": "payout", "amount": -4590, "fee": 0, "net": -4590, "currency": "gbp",
                        "created": int(time.time()) - 30}]
    st, _, raw = call("GET", "/admin/money", headers={"Authorization": "Bearer testreader"})
    assert st == 200, raw
    m = json.loads(raw)
    me_row = next(p for p in m["people"] if p["email"] == email)
    assert me_row["plan"] == "student" and me_row["interval"] == "year"
    assert me_row["price"] == {"amount": 50, "currency": "gbp", "interval": "year"} and me_row["per_month"] == 4.17
    assert me_row["credits_30d"] == 3 and me_row["checks_30d"] == 1
    assert me_row["claude_usd_30d"] > 0 and me_row["estimated"] is False  # written down per call
    month = m["months"][-1]
    # payouts aren't income; a fee on its own line is a fee
    assert month["gross"] == 50 and month["fees"] == 4.35 and month["net"] == 45.65 and month["payments"] == 1
    assert month["fee_parts"]["stripe_fee: Managed Payments fee"] == 1.75 and month["fee_parts"]["line: stripe_fee"] == 0.25
    assert m["claude"]["logged_calls"] >= 1 and m["stripe_error"] is None
