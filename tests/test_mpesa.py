import base64, uuid
import httpx
import pytest
from app import providers
from app.config import settings
from app.providers import normalize_msisdn
from .test_flow import funded_project, make_vendor, uid

TOK = settings.mpesa_callback_token


def kes_project(c, budget=500_000):
    t, _ = c.register(uid())
    p = c.req("POST", "/projects", t, json={"name": "Shop", "kind": "business_startup", "budget_kes": budget}).json()
    return t, p["id"]


def fund(c, t, pid, method, amount, ccy="KES", **extra):
    q = c.req("POST", "/fx/quote", t, json={"currency": ccy, "amount": amount, "method": method})
    assert q.status_code == 200, q.text
    return q.json(), c.req("POST", f"/projects/{pid}/fund", t, json={"quote_id": q.json()["quote_id"], "method": method, **extra},
                           headers={"Idempotency-Key": uuid.uuid4().hex})


def stk_cb(c, cid, code=0, receipt="QKA1B2C3D4", amount=5000, desc="ok"):
    cb = {"CheckoutRequestID": cid, "ResultCode": code, "ResultDesc": desc}
    if code == 0:
        cb["CallbackMetadata"] = {"Item": [{"Name": "Amount", "Value": amount}, {"Name": "MpesaReceiptNumber", "Value": receipt},
                                           {"Name": "PhoneNumber", "Value": 254712345678}]}
    return c.tc.post(f"/webhooks/pay/{TOK}/stk", json={"Body": {"stkCallback": cb}})


def c2b(c, receipt, amount, ref):
    return c.tc.post(f"/webhooks/pay/{TOK}/c2b/confirmation", json={"TransID": receipt, "TransAmount": f"{amount:.2f}", "BillRefNumber": ref, "MSISDN": "hashed"})


def test_msisdn_normalisation():
    for raw in ("0712345678", "+254 712 345 678", "712345678", "254712345678", "0112345678"):
        assert normalize_msisdn(raw).startswith("254")
    for bad in ("", "071234", "0812345678", "abc"):
        with pytest.raises(ValueError):
            normalize_msisdn(bad)


def test_method_quotes_and_rules(c):
    t, _ = c.register(uid())
    q = c.req("POST", "/fx/quote", t, json={"currency": "KES", "amount": 10000, "method": "mpesa_stk"}).json()
    assert q["fee"] == 90.0 and q["customer_rate"] == 1.0 and q["recipient_gets_kes"] == 9910.0   # 0.9%, no FX spread
    assert c.req("POST", "/fx/quote", t, json={"currency": "USD", "amount": 100, "method": "mpesa_stk"}).status_code == 422
    assert c.req("POST", "/fx/quote", t, json={"currency": "KES", "amount": 100.5, "method": "mpesa_stk"}).status_code == 422
    assert c.req("POST", "/fx/quote", t, json={"currency": "KES", "amount": 1000, "method": "paypal"}).status_code == 422


def test_stk_push_happy_path_idempotent_and_books_balance(c, admin):
    t, pid = kes_project(c)
    _, r = fund(c, t, pid, "mpesa_stk", 5000, phone="0712 345 678")
    assert r.status_code == 201, r.text
    f = r.json()
    assert f["method"] == "mpesa_stk" and f["provider_ref"].startswith("ws_CO_") and f["phone"] == "254712345678" and f["status"] == "pending"
    assert stk_cb(c, f["provider_ref"], receipt="QKA1B2C3D4").json()["ResultCode"] == 0
    assert stk_cb(c, f["provider_ref"], receipt="QKA1B2C3D4").status_code == 200   # Safaricom retries
    s = c.req("GET", f"/projects/{pid}", t).json()["summary"]
    assert s["escrow_kes"] == 4955 and s["funded_kes"] == 4955                      # not double-credited
    row = c.req("GET", f"/projects/{pid}/fundings", t).json()[0]
    assert row["status"] == "succeeded" and row["receipt"] == "QKA1B2C3D4"
    assert c.req("GET", "/admin/reconcile", admin).json()["ok"] is True


def test_stk_requires_valid_phone_and_matching_method(c):
    t, pid = kes_project(c)
    _, r = fund(c, t, pid, "mpesa_stk", 5000, phone="12345")
    assert r.status_code == 422
    q = c.req("POST", "/fx/quote", t, json={"currency": "KES", "amount": 5000, "method": "mpesa_paybill"}).json()
    r = c.req("POST", f"/projects/{pid}/fund", t, json={"quote_id": q["quote_id"], "method": "mpesa_stk", "phone": "0712345678"}, headers={"Idempotency-Key": uuid.uuid4().hex})
    assert r.status_code == 409


def test_stk_cancelled_by_customer_marks_failed_with_reason(c):
    t, pid = kes_project(c)
    f = fund(c, t, pid, "mpesa_stk", 2000, phone="0712345678")[1].json()
    stk_cb(c, f["provider_ref"], code=1032, desc="Request cancelled by user")
    row = c.req("GET", f"/projects/{pid}/fundings", t).json()[0]
    assert row["status"] == "failed" and "cancelled" in row["note"].lower()
    assert c.req("GET", f"/projects/{pid}", t).json()["summary"]["escrow_kes"] == 0


def test_callback_token_and_unknown_reference(c):
    assert c.tc.post("/webhooks/pay/wrong-token/stk", json={}).status_code == 404
    assert c.tc.post("/webhooks/daraja/wrong-token/result", json={}).status_code == 404
    assert stk_cb(c, "ws_CO_nobody").status_code == 200   # authentic but unknown: acknowledged, nothing credited


def test_stk_not_credited_when_safaricom_query_disagrees(c, monkeypatch):
    t, pid = kes_project(c)
    f = fund(c, t, pid, "mpesa_stk", 3000, phone="0712345678")[1].json()
    monkeypatch.setattr(providers.MockCollections, "stk_query", lambda self, cid: {"ResultCode": "1032"})
    stk_cb(c, f["provider_ref"], receipt="FORGED00001", amount=3000)
    assert c.req("GET", f"/projects/{pid}/fundings", t).json()[0]["status"] == "pending"
    assert c.req("GET", f"/projects/{pid}", t).json()["summary"]["escrow_kes"] == 0


def test_paybill_match_duplicate_and_unmatched_allocation(c, admin):
    t, pid = kes_project(c)
    _, r = fund(c, t, pid, "mpesa_paybill", 10000)
    f = r.json()
    ref = f["instructions"]["account"]
    assert ref == f["provider_ref"] and ref.startswith("JP") and f["instructions"]["amount"] == 10000
    assert c2b(c, "RCP0000001", 10000, ref.lower() + " ").status_code == 200   # case/space tolerant
    c2b(c, "RCP0000001", 10000, ref)                                           # duplicate delivery
    assert c.req("GET", f"/projects/{pid}", t).json()["summary"]["escrow_kes"] == 9910
    # wrong account number and wrong amount both land in suspense, not escrow
    c2b(c, "RCP0000002", 700, "JP99999999")
    f2 = fund(c, t, pid, "mpesa_paybill", 4000)[1].json()
    c2b(c, "RCP0000003", 3999, f2["provider_ref"])
    un = {u["receipt"]: u for u in c.req("GET", "/admin/unmatched", admin).json()}
    assert un["RCP0000002"]["status"] == "open" and un["RCP0000003"]["amount_kes"] == 3999
    assert c.req("GET", "/admin/reconcile", admin).json()["ok"] is True
    # admin allocates one to the project and refunds the other
    a = c.req("POST", f"/admin/unmatched/{un['RCP0000003']['id']}/allocate", admin, json={"project_id": pid})
    assert a.status_code == 200 and a.json()["status"] == "allocated"
    assert c.req("POST", f"/admin/unmatched/{un['RCP0000003']['id']}/allocate", admin, json={"project_id": pid}).status_code == 409
    assert c.req("POST", f"/admin/unmatched/{un['RCP0000002']['id']}/refund", admin, json={"reference": "x"}).status_code == 422
    assert c.req("POST", f"/admin/unmatched/{un['RCP0000002']['id']}/refund", admin, json={"reference": "REV-123"}).json()["status"] == "refunded"
    assert c.req("GET", f"/projects/{pid}", t).json()["summary"]["escrow_kes"] == 9910 + 3999 - 36   # 0.9% fee, ceil
    assert c.req("GET", "/admin/reconcile", admin).json()["ok"] is True
    assert c.tc.post(f"/webhooks/pay/{TOK}/c2b/validation", json={"BillRefNumber": "NOPE"}).json()["ResultCode"] == "C2B00012"


def test_bank_transfer_marked_received_by_admin(c, admin):
    t, pid = kes_project(c)
    f = fund(c, t, pid, "bank", 50, ccy="USD")[1].json()
    assert f["instructions"]["reference"].startswith("JPB") and f["status"] == "pending"
    assert c.req("POST", f"/admin/fundings/{f['id']}/mark-received", t, json={}).status_code in (401, 403)
    assert c.req("POST", f"/admin/fundings/{f['id']}/mark-received", admin, json={"bank_ref": "SWIFT-ABC123"}).json()["status"] == "succeeded"
    assert c.req("POST", f"/admin/fundings/{f['id']}/mark-received", admin, json={}).status_code == 409
    assert c.req("GET", "/admin/reconcile", admin).json()["ok"] is True


def test_daraja_result_callback_settles_and_fails_payouts(c, admin):
    t, pid, _ = funded_project(c, admin)
    vt, vid = make_vendor(c, admin)
    refs = []
    for title in ("Slab A", "Slab B"):
        m = c.req("POST", f"/projects/{pid}/milestones", t, json={"title": title, "vendor_id": vid, "amount_kes": 10000}).json()
        c.req("POST", f"/milestones/{m['id']}/evidence", vt, json={"url": "https://photos.example.com/a.jpg", "note": "done"})
        c.req("POST", f"/milestones/{m['id']}/approve", t)
        refs.append((m["id"], c.req("GET", f"/milestones/{m['id']}", t).json()["payout"]["provider_ref"]))
    post = lambda ref, code, desc: c.tc.post(f"/webhooks/daraja/{TOK}/result", json={"Result": {"ResultCode": code, "ResultDesc": desc, "ConversationID": ref}})
    assert post(refs[0][1], 0, "ok").json()["ResultCode"] == 0
    post(refs[1][1], 2001, "The initiator information is invalid.")
    st = {m["title"]: m["status"] for m in c.req("GET", f"/projects/{pid}", t).json()["milestones"]}
    assert st == {"Slab A": "PAID", "Slab B": "PAYOUT_FAILED"}
    assert c.tc.post(f"/webhooks/daraja/{TOK}/timeout", json={"x": 1}).status_code == 200
    assert c.req("GET", "/admin/reconcile", admin).json()["ok"] is True


def test_daraja_stk_request_shape(monkeypatch):
    settings.funding_provider = "daraja"
    settings.mpesa_shortcode, settings.mpesa_passkey = "174379", "PASSKEY"
    seen = {}

    def fake_post(url, json=None, headers=None, timeout=None):
        seen.update(url=url, body=json, headers=headers)
        return httpx.Response(200, json={"ResponseCode": "0", "CheckoutRequestID": "ws_CO_123"})
    monkeypatch.setattr(providers.httpx, "post", fake_post)
    monkeypatch.setattr(providers, "_daraja_token", lambda: "tok")
    try:
        class F: id, source_minor = 42, 150_000
        ref = providers.collections().stk_push(F, "254712345678")
    finally:
        settings.funding_provider = "mock"
    b = seen["body"]
    assert ref == "ws_CO_123" and seen["url"].endswith("/mpesa/stkpush/v1/processrequest") and seen["headers"]["Authorization"] == "Bearer tok"
    assert b["Amount"] == 1500 and b["PartyA"] == b["PhoneNumber"] == "254712345678" and b["AccountReference"] == "JP42"
    assert base64.b64decode(b["Password"]).decode() == f"174379PASSKEY{b['Timestamp']}" and len(b["Timestamp"]) == 14
    assert b["CallBackURL"].endswith(f"/webhooks/pay/{TOK}/stk") and "mpesa" not in b["CallBackURL"].lower().replace("mpesa_", "")


def test_farming_staged_release_and_receipt_rule(c, admin):
    t, _ = c.register(uid())
    p = c.req("POST", "/projects", t, json={"name": "Maize plot", "kind": "farming", "budget_kes": 300_000, "require_receipt": True, "staged": True}).json()
    pid = p["id"]
    assert c.req("GET", f"/projects/{pid}", t).json()["staged"] is True
    q = c.req("POST", "/fx/quote", t, json={"currency": "KES", "amount": 140_000, "method": "mpesa_paybill"}).json()
    f = c.req("POST", f"/projects/{pid}/fund", t, json={"quote_id": q["quote_id"], "method": "mpesa_paybill"}, headers={"Idempotency-Key": uuid.uuid4().hex}).json()
    c2b(c, "FARMRCPT01", 140_000, f["provider_ref"])
    vt, vid = make_vendor(c, admin, "till")
    m1 = c.req("POST", f"/projects/{pid}/milestones", t, json={"title": "Seeds and inputs", "vendor_id": vid, "amount_kes": 40_000}).json()
    m2 = c.req("POST", f"/projects/{pid}/milestones", t, json={"title": "Irrigation kit", "vendor_id": vid, "amount_kes": 50_000}).json()
    ev = lambda m, kind: c.req("POST", f"/milestones/{m['id']}/evidence", vt, json={"url": "https://photos.example.com/x.jpg", "note": "n", "kind": kind})
    assert ev(m1, "bogus").status_code == 422
    assert ev(m2, "receipt").status_code == 201
    # tranche 2 cannot jump the queue, even with a receipt
    r = c.req("POST", f"/milestones/{m2['id']}/approve", t)
    assert r.status_code == 409 and "Seeds and inputs" in r.json()["detail"]
    # tranche 1: a photo alone is not enough, a delivery note unlocks it
    assert ev(m1, "photo").status_code == 201
    assert "receipt or delivery note" in c.req("POST", f"/milestones/{m1['id']}/approve", t).json()["detail"]
    assert ev(m1, "delivery_note").status_code == 201
    assert c.req("GET", f"/projects/{pid}", t).json()["milestones"][0]["receipts"] == 1
    assert c.req("POST", f"/milestones/{m1['id']}/approve", t).status_code == 200
    ref = c.req("GET", f"/milestones/{m1['id']}", t).json()["payout"]["provider_ref"]
    c.webhook("/webhooks/payout", {"provider_ref": ref, "status": "succeeded"})
    assert c.req("POST", f"/milestones/{m2['id']}/approve", t).status_code == 200   # now in order
    assert c.req("GET", "/admin/reconcile", admin).json()["ok"] is True


def test_seed_farm_and_ensure_columns_on_old_database(c):
    from app.db import SessionLocal, engine, ensure_columns
    from app.seed import seed_demo
    from sqlalchemy import inspect, text
    with engine.begin() as cx:
        cx.execute(text("ALTER TABLE projects DROP COLUMN staged"))
    ensure_columns()
    assert "staged" in {x["name"] for x in inspect(engine).get_columns("projects")}
    with SessionLocal() as db:
        seed_demo(db)
        seed_demo(db)   # idempotent
        from sqlalchemy import select
        from app.models import Project
        farm = db.scalar(select(Project).where(Project.name == "Nyeri avocado farm"))
        assert farm is not None  # flags reset when the column is re-added on an already-seeded DB
