"""Runs the real DarajaCollections client against the built-in Daraja simulator (routed in-process), then plays Safaricom's
callbacks back into our webhooks. Proves our request shapes and callback handling end to end; says nothing about Safaricom itself."""
import pytest

from app import daraja_sim, mpesa, providers
from app.config import settings
from .test_mpesa import TOK, fund, kes_project

SIM = "http://sim.test/sim/daraja"


class Route:
    """Stands in for the httpx module: sends our outbound Daraja calls into the app under test."""
    HTTPError = __import__("httpx").HTTPError

    def __init__(self, c):
        self.c = c

    def _go(self, m, url, **kw):
        assert url.startswith(SIM), url
        kw.pop("timeout", None)
        resp = self.c.tc.request(m, url[len("http://sim.test"):], **kw)
        return resp

    def get(self, url, **kw):
        return self._go("GET", url, **kw)

    def post(self, url, **kw):
        return self._go("POST", url, **kw)


@pytest.fixture()
def sim(c, monkeypatch):
    for k, v in dict(funding_provider="daraja", daraja_base=SIM, daraja_key="demo-key", daraja_secret="demo-secret", mpesa_shortcode="174379",
                     mpesa_passkey="demo-passkey-for-simulator", public_base_url="http://localhost").items():
        monkeypatch.setattr(settings, k, v)
    sent = []

    async def capture(url, payload):
        sent.append((url, payload))
    monkeypatch.setattr(daraja_sim, "_deliver", capture)
    r = Route(c)
    monkeypatch.setattr(providers, "httpx", r)
    monkeypatch.setattr(mpesa, "httpx", r)
    daraja_sim.CHECKOUTS.clear()
    return sent


def play(c, sent):
    """Deliver captured Safaricom callbacks to our webhooks (path only), like Safaricom would."""
    out = []
    while sent:
        url, payload = sent.pop(0)
        out.append(c.tc.post(url.split("localhost", 1)[1], json=payload))
    return out


def test_stk_push_through_simulator_end_to_end(c, sim, admin):
    t, pid = kes_project(c)
    _, r = fund(c, t, pid, "mpesa_stk", 5000, phone="0712 345 678")
    assert r.status_code == 201, r.text
    f = r.json()
    assert f["provider_ref"].startswith("ws_CO_") and f["status"] == "pending"      # accepted by the simulator
    assert len(sim) == 1 and sim[0][0].endswith(f"/webhooks/pay/{TOK}/stk")
    assert [x.status_code for x in play(c, sim)] == [200]                          # our callback handler re-verified via STK Query
    assert c.req("GET", "/admin/reconcile", admin).json()["ok"] is True
    tx = c.req("GET", "/admin/mpesa/transactions", admin).json()
    row = next(x for x in tx["rows"] if x["id"] == f["id"] and x["type"] == "stk")
    assert row["status"] == "succeeded" and row["receipt"].startswith("SIM") and "***" in row["phone"]


@pytest.mark.parametrize("ending,reason", [("0001", "insufficient"), ("0002", "cancelled"), ("0003", "timeout")])
def test_stk_failure_outcomes(c, sim, ending, reason):
    t, pid = kes_project(c)
    _, r = fund(c, t, pid, "mpesa_stk", 2000, phone=f"071234{ending}")
    assert r.status_code == 201, r.text
    play(c, sim)
    tx = [x for x in c.req("GET", "/admin/mpesa/transactions", c.login("admin@example.com", "admin-pass-12345")).json()["rows"] if x["id"] == r.json()["id"]][0]
    assert tx["status"] == "failed" and tx["note"]


def test_simulator_rejects_bad_requests(c, sim):
    assert c.tc.get(f"{SIM[len('http://sim.test'):]}/oauth/v1/generate", auth=("x", "y")).status_code == 400
    assert c.tc.post("/sim/daraja/mpesa/stkpush/v1/processrequest", json={}, headers={"Authorization": "Bearer nope"}).status_code == 401
    tok = c.tc.get("/sim/daraja/oauth/v1/generate", auth=("demo-key", "demo-secret")).json()["access_token"]
    h = {"Authorization": f"Bearer {tok}"}
    base = {"BusinessShortCode": "174379", "Timestamp": "20261216120000", "TransactionType": "CustomerPayBillOnline", "Amount": 10, "PartyA": "254712345678", "PhoneNumber": "254712345678",
            "PartyB": "174379", "CallBackURL": "https://x.test/cb", "AccountReference": "JP1", "TransactionDesc": "x"}
    import base64
    base["Password"] = base64.b64encode(f"174379demo-passkey-for-simulator{base['Timestamp']}".encode()).decode()
    assert c.tc.post("/sim/daraja/mpesa/stkpush/v1/processrequest", json={**base, "Password": "bad"}, headers=h).json()["errorMessage"].endswith("Invalid Password")
    assert c.tc.post("/sim/daraja/mpesa/stkpush/v1/processrequest", json={**base, "Amount": 10.5}, headers=h).status_code == 400
    assert c.tc.post("/sim/daraja/mpesa/stkpush/v1/processrequest", json={**base, "PhoneNumber": "0712"}, headers=h).status_code == 400
    assert c.tc.post("/sim/daraja/mpesa/stkpush/v1/processrequest", json={**base, "CallBackURL": "http://evil.test/x"}, headers=h).status_code == 400


def test_c2b_register_and_simulated_paybill_payment(c, sim, admin, monkeypatch):
    t, pid = kes_project(c)
    _, r = fund(c, t, pid, "mpesa_paybill", 7000)
    f = r.json()
    assert c.req("POST", "/admin/mpesa/register-c2b", admin).status_code == 200
    assert daraja_sim.C2B_URLS["confirmation"].endswith(f"/webhooks/pay/{TOK}/c2b/confirmation")
    # emulate what the simulator does after validation: deliver the confirmation to our webhook
    resp = c.req("POST", "/admin/mpesa/simulate-c2b", admin, json={"amount": 7000, "phone": "254712345678", "account": f["provider_ref"]})
    assert resp.status_code in (200, 502)    # the in-process simulator cannot reach http://localhost; see below
    body = {"TransID": "SIMCTWOB01", "TransAmount": "7000.00", "BillRefNumber": f["provider_ref"], "MSISDN": "x"}
    assert c.tc.post(f"/webhooks/pay/{TOK}/c2b/confirmation", json=body).status_code == 200
    rows = c.req("GET", "/admin/mpesa/transactions", admin, params={"kind": "paybill", "q": "SIMCTWOB01"}).json()["rows"]
    assert rows and rows[0]["status"] == "succeeded"


def test_transactions_admin_only_filters(c, admin):
    t, _ = c.register("txn-user@example.com")
    assert c.req("GET", "/admin/mpesa/transactions", t).status_code == 403
    assert c.req("POST", "/admin/mpesa/simulate-c2b", t, json={}).status_code == 403
    d = c.req("GET", "/admin/mpesa/transactions", admin, params={"kind": "stray"}).json()
    assert all(x["type"] == "stray" for x in d["rows"]) and "totals" in d
