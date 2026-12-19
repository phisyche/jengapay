import json, time
from app import commerce, ledger
from app.db import SessionLocal
from .test_crud import cat_vendor
from .test_flow import uid


def sender(c, kyc=True):
    t, i = c.register(uid())
    return t, i


def deposit(c, t, ccy, amt):
    r = c.req("POST", "/wallet/deposit", t, json={"currency": ccy, "amount": amt, "instant": True})
    assert r.status_code == 201, r.text
    return r.json()


def bal(c, t, ccy):
    return next(b["balance"] for b in c.req("GET", "/wallet", t).json()["balances"] if b["currency"] == ccy)


def test_wallet_deposit_exchange_fund_and_invoices(c, admin):
    t, _ = sender(c)
    # a real (non-instant) deposit waits for the admin to confirm the bank transfer
    r = c.req("POST", "/wallet/deposit", t, json={"currency": "USD", "amount": 300}).json()
    assert r["status"] == "pending" and r["reference"].startswith("JPW") and bal(c, t, "USD") == 0
    assert any(x["id"] == r["id"] for x in c.req("GET", "/admin/wallet/pending", admin).json())
    assert c.req("POST", f"/admin/wallet/{r['id']}/confirm", admin).json()["status"] == "completed"
    assert c.req("POST", f"/admin/wallet/{r['id']}/confirm", admin).status_code == 409
    assert bal(c, t, "USD") == 300
    deposit(c, t, "USD", 100)
    # exchange: spread is against the customer, ledger stays balanced in every currency
    q = c.req("GET", "/wallet/quote?frm=USD&to=AED&amount=100", t).json()
    assert q["rate"] < q["mid_rate"]
    assert c.req("POST", "/wallet/convert", t, json={"from_currency": "USD", "to_currency": "AED", "amount": 100}).status_code == 201
    assert bal(c, t, "USD") == 300 and abs(bal(c, t, "AED") - q["you_get"]) < 0.01
    assert c.req("POST", "/wallet/convert", t, json={"from_currency": "USD", "to_currency": "USD", "amount": 10}).status_code == 422
    assert c.req("POST", "/wallet/convert", t, json={"from_currency": "AED", "to_currency": "USD", "amount": 99999}).status_code == 409
    assert c.req("POST", "/wallet/convert", t, json={"from_currency": "USD", "to_currency": "XYZ", "amount": 20}).status_code == 422
    tr = c.req("GET", "/admin/treasury", admin).json()
    assert tr["unbalanced"] == {} and "fx_position" in tr["currencies"]["USD"] and tr["currencies"]["AED"]["fx_position"] < 0
    # fund a project straight from the wallet
    p = c.req("POST", "/projects", t, json={"name": "From wallet", "kind": "business_startup", "budget_kes": 200_000, "duration_days": 90}).json()["id"]
    f = c.req("POST", "/wallet/fund-project", t, json={"project_id": p, "currency": "USD", "amount": 200, "idempotency_key": "wallet-fund-1"})
    assert f.status_code == 201, f.text
    assert c.req("POST", "/wallet/fund-project", t, json={"project_id": p, "currency": "USD", "amount": 200, "idempotency_key": "wallet-fund-1"}).json()["funding_id"] == f.json()["funding_id"]
    assert bal(c, t, "USD") == 100          # only charged once
    assert c.req("POST", "/wallet/fund-project", t, json={"project_id": p, "currency": "USD", "amount": 500}).status_code == 409
    d = c.req("GET", f"/projects/{p}", t).json()
    assert d["summary"]["escrow_kes"] > 20_000 and d["timeline"]["days_total"] == 90 and not d["timeline"]["overdue"]
    kinds = {i["kind"] for i in c.req("GET", "/invoices", t).json()}
    assert {"deposit", "exchange", "funding"} <= kinds
    inv = c.req("GET", f"/invoices/{next(i['id'] for i in c.req('GET', '/invoices?kind=funding', t).json())}", t).json()
    assert inv["status"] == "paid" and inv["number"].startswith("INV-") and sum(x["amount"] for x in inv["lines"]) == inv["total"]
    other, _ = sender(c)
    assert c.req("GET", f"/invoices/{inv['id']}", other).status_code == 404
    assert c.req("GET", "/admin/reconcile", admin).json()["ok"] is True


def test_invoice_documents_are_link_checked(c, admin):
    t, _ = sender(c)
    deposit(c, t, "USD", 50)
    iid = c.req("GET", "/invoices", t).json()[0]["id"]
    assert c.req("POST", f"/invoices/{iid}/docs", t, json={"url": "javascript:alert(1)", "name": "bad"}).status_code == 422
    assert c.req("POST", f"/invoices/{iid}/docs", t, json={"url": "https://docs.example.com/etims.pdf", "name": "eTIMS 0042", "kind": "etims"}).status_code == 201
    assert c.req("GET", f"/invoices/{iid}", t).json()["docs"][0]["kind"] == "etims"


def signed(slug, payload):
    body = json.dumps(payload).encode()
    return body, {"x-partner-signature": commerce.sign_partner(slug, body), "content-type": "application/json"}


def test_partner_store_order_commission_and_evidence(c, admin):
    vid = cat_vendor(c, admin, "Supermarket", name="Quickmart test")
    assert c.req("PATCH", f"/admin/vendors/{vid}/partner", admin, json={"partner_slug": "qm-test", "commission_bps": 250}).status_code == 200
    assert c.req("PATCH", f"/admin/vendors/{vid}/partner", admin, json={"partner_slug": "Bad Slug!", "commission_bps": 10}).status_code == 422
    t, _ = sender(c)
    assert any(x["slug"] == "qm-test" for x in c.req("GET", "/partners", t).json())
    o = c.req("POST", "/partners/qm-test/orders", t, json={"amount_kes": 10_000, "recipient_name": "Mama Grace", "recipient_phone": "0712345678", "duration_days": 14})
    assert o.status_code == 201, o.text
    o = o.json()
    assert o["voucher_code"] is None and not o["active"]                       # no code until the money is in escrow
    assert c.req("POST", f"/sim/partner-orders/{o['id']}/spend", t, json={}).status_code == 409
    deposit(c, t, "KES", 12_000)
    assert c.req("POST", "/wallet/fund-project", t, json={"project_id": o["project_id"], "currency": "KES", "amount": 10_200}).status_code == 201
    o = c.req("GET", "/partner/orders", t).json()[0]
    assert o["active"] and o["voucher_code"] and o["due_at"]
    mid = o["milestone_id"]
    # nothing is released before the store confirms, whatever else is attached
    c.req("POST", f"/milestones/{mid}/evidence", t, json={"kind": "receipt", "url": "https://r.example.com/1.jpg", "note": "receipt from Mama Grace"})
    assert c.req("POST", f"/milestones/{mid}/approve", t).status_code == 409
    # the store pushes till transactions through the signed webhook
    ext = commerce_order(o["id"])
    body, h = signed("qm-test", {"order_ref": ext, "txn_ref": "T-1001", "amount_kes": 4_000, "ts": int(time.time()), "branch": "Westlands", "items": [{"name": "Unga", "qty": 2}]})
    assert c.tc.post("/webhooks/partner/qm-test", content=body, headers=h).status_code == 200
    assert c.tc.post("/webhooks/partner/qm-test", content=body, headers=h).status_code == 200        # retry is idempotent
    assert c.tc.post("/webhooks/partner/qm-test", content=body, headers={**h, "x-partner-signature": "0" * 64}).status_code == 401
    old, ho = signed("qm-test", {"order_ref": ext, "txn_ref": "T-1002", "amount_kes": 1, "ts": int(time.time()) - 4000})
    assert c.tc.post("/webhooks/partner/qm-test", content=old, headers=ho).status_code == 401
    big, hb = signed("qm-test", {"order_ref": ext, "txn_ref": "T-1003", "amount_kes": 7_000, "ts": int(time.time())})
    assert c.tc.post("/webhooks/partner/qm-test", content=big, headers=hb).status_code == 409          # more than the voucher holds
    assert c.req("POST", f"/milestones/{mid}/approve", t).status_code == 409                          # only partly spent
    rest, hr = signed("qm-test", {"order_ref": ext, "txn_ref": "T-1004", "amount_kes": 6_000, "ts": int(time.time())})
    assert c.tc.post("/webhooks/partner/qm-test", content=rest, headers=hr).status_code == 200
    o = c.req("GET", "/partner/orders", t).json()[0]
    assert o["status"] == "redeemed" and o["spent_kes"] == 10_000 and len(o["txns"]) == 2
    ev = c.req("GET", f"/milestones/{mid}", t).json()["evidence"]
    assert any(e["kind"] == "partner_txn" for e in ev)
    # release: our cut is 2.5%, the store receives the rest, both are invoiced
    assert c.req("POST", f"/milestones/{mid}/approve", t).status_code == 200
    with SessionLocal() as db:
        assert ledger.balance(db, "revenue:commission") >= 25_000
    inv = next(i for i in c.req("GET", "/invoices?kind=payout", t).json() if i["milestone_id"] == mid)
    d = c.req("GET", f"/invoices/{inv['id']}", t).json()
    assert d["fee"] == 250 and d["total"] == 10_000 and d["vendor"] == "Quickmart test"
    assert c.req("GET", "/admin/reconcile", admin).json()["ok"] is True


def commerce_order(oid):
    from sqlalchemy import select
    from app.models import PartnerOrder
    with SessionLocal() as db:
        return db.scalar(select(PartnerOrder.external_ref).where(PartnerOrder.id == oid))


def test_duration_flags_overdue(c, admin):
    t, _ = sender(c)
    p = c.req("POST", "/projects", t, json={"name": "Timed", "kind": "other", "budget_kes": 50_000, "duration_days": 30}).json()["id"]
    tl = c.req("GET", f"/projects/{p}", t).json()["timeline"]
    assert tl["days_total"] == 30 and 29 <= tl["days_left"] <= 30
    assert c.req("PATCH", f"/projects/{p}", t, json={"duration_days": 60}).status_code == 200
    assert c.req("GET", f"/projects/{p}", t).json()["timeline"]["days_total"] == 60
    from datetime import timedelta
    from app.models import Project, utcnow
    with SessionLocal() as db:
        pr = db.get(Project, p)
        pr.created_at, pr.due_at = utcnow() - timedelta(days=10), utcnow() - timedelta(days=1)
        db.commit()
    assert c.req("GET", f"/projects/{p}", t).json()["timeline"]["overdue"] is True
