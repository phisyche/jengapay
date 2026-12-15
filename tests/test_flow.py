import itertools, uuid
from app import ledger
from app.db import SessionLocal

n = itertools.count(1)


def uid():
    return f"u{next(n)}-{uuid.uuid4().hex[:6]}@example.com"


def make_vendor(c, admin, ptype="paybill"):
    vt, vuid = c.register(uid(), "vendor", "Vendor Co")
    r = c.req("POST", "/vendors", vt, json={"name": "Test Hardware", "category": "Building materials", "payout_type": ptype, "payout_account": "522522", "payout_reference": "ACC1"})
    assert r.status_code == 201, r.text
    vid = r.json()["id"]
    assert c.req("POST", f"/admin/vendors/{vid}/verify", admin).status_code == 200
    return vt, vid


def funded_project(c, admin, usd=1000, budget=500_000, inspector=False):
    t, _ = c.register(uid())
    p = c.req("POST", "/projects", t, json={"name": "Test build", "kind": "house_build", "budget_kes": budget, "require_inspector": inspector}).json()
    q = c.req("POST", "/fx/quote", t, json={"currency": "USD", "amount": usd}).json()
    f = c.req("POST", f"/projects/{p['id']}/fund", t, json={"quote_id": q["quote_id"]}, headers={"Idempotency-Key": uuid.uuid4().hex}).json()
    r = c.webhook("/webhooks/funding", {"provider_ref": f["provider_ref"], "status": "succeeded", "amount_minor": usd * 100, "currency": "USD"})
    assert r.status_code == 200 and r.json()["status"] == "succeeded", r.text
    return t, p["id"], q


def test_quote_math(c):
    t, _ = c.register(uid())
    q = c.req("POST", "/fx/quote", t, json={"currency": "usd", "amount": 1000}).json()
    # 1% fee, 0.6% spread on 129.80 -> 129.02 rate; net = 990 USD * 129.02
    assert q["fee"] == 10.0
    assert abs(q["customer_rate"] - 129.80 * 0.994) < 1e-6
    assert abs(q["recipient_gets_kes"] - 990 * 129.80 * 0.994) < 1.0


def test_quote_rejects_bad_currency_and_tiny_amount(c):
    t, _ = c.register(uid())
    assert c.req("POST", "/fx/quote", t, json={"currency": "XXX", "amount": 100}).status_code == 422
    assert c.req("POST", "/fx/quote", t, json={"currency": "USD", "amount": 5}).status_code == 422


def test_funding_credits_escrow_and_ledger_balances(c, admin):
    t, pid, q = funded_project(c, admin)
    d = c.req("GET", f"/projects/{pid}", t).json()
    assert d["summary"]["escrow_kes"] == q["recipient_gets_kes"]
    with SessionLocal() as db:
        assert ledger.total(db) == 0
    assert c.req("GET", "/admin/reconcile", admin).json()["ok"] is True


def test_funding_idempotent_and_quote_single_use(c):
    t, _ = c.register(uid())
    p = c.req("POST", "/projects", t, json={"name": "Project", "kind": "other", "budget_kes": 100000}).json()
    q = c.req("POST", "/fx/quote", t, json={"currency": "USD", "amount": 100}).json()
    h = {"Idempotency-Key": "same-key-123"}
    a = c.req("POST", f"/projects/{p['id']}/fund", t, json={"quote_id": q["quote_id"]}, headers=h).json()
    b = c.req("POST", f"/projects/{p['id']}/fund", t, json={"quote_id": q["quote_id"]}, headers=h).json()
    assert a["id"] == b["id"]
    r = c.req("POST", f"/projects/{p['id']}/fund", t, json={"quote_id": q["quote_id"]}, headers={"Idempotency-Key": "other-key-456"})
    assert r.status_code == 409


def test_webhook_signature_and_replay_and_amount_mismatch(c):
    t, _ = c.register(uid())
    p = c.req("POST", "/projects", t, json={"name": "Project", "kind": "other", "budget_kes": 100000}).json()
    q = c.req("POST", "/fx/quote", t, json={"currency": "USD", "amount": 200}).json()
    f = c.req("POST", f"/projects/{p['id']}/fund", t, json={"quote_id": q["quote_id"]}, headers={"Idempotency-Key": uuid.uuid4().hex}).json()
    bad = c.tc.post("/webhooks/funding", json={"provider_ref": f["provider_ref"], "status": "succeeded"}, headers={"x-signature": "nope"})
    assert bad.status_code == 401
    mism = c.webhook("/webhooks/funding", {"provider_ref": f["provider_ref"], "status": "succeeded", "amount_minor": 999, "currency": "USD"})
    assert mism.status_code == 409
    ok = {"provider_ref": f["provider_ref"], "status": "succeeded", "amount_minor": 20000, "currency": "USD"}
    assert c.webhook("/webhooks/funding", ok).status_code == 200
    assert c.webhook("/webhooks/funding", ok).status_code == 200  # replay is harmless
    s = c.req("GET", f"/projects/{p['id']}", t).json()["summary"]
    assert s["funded_kes"] == q["recipient_gets_kes"]  # credited exactly once


def test_unverified_limit_blocks_large_send(c):
    t, _ = c.register(uid())
    q = c.req("POST", "/fx/quote", t, json={"currency": "USD", "amount": 5000}).json()  # > KES 150k
    p = c.req("POST", "/projects", t, json={"name": "Project", "kind": "other", "budget_kes": 900000}).json()
    r = c.req("POST", f"/projects/{p['id']}/fund", t, json={"quote_id": q["quote_id"]}, headers={"Idempotency-Key": uuid.uuid4().hex})
    assert r.status_code == 403 and "KYC" in r.json()["detail"]


def test_milestone_lifecycle_and_payout_settlement(c, admin):
    t, pid, _ = funded_project(c, admin)
    vt, vid = make_vendor(c, admin)
    m = c.req("POST", f"/projects/{pid}/milestones", t, json={"title": "Foundation", "vendor_id": vid, "amount_kes": 40000}).json()
    # cannot approve without evidence
    assert c.req("POST", f"/milestones/{m['id']}/approve", t).status_code == 409
    e = c.req("POST", f"/milestones/{m['id']}/evidence", vt, json={"url": "https://photos.example.com/a.jpg", "note": "done"})
    assert e.status_code == 201 and e.json()["milestone_status"] == "SUBMITTED"
    before = c.req("GET", f"/projects/{pid}", t).json()["summary"]["escrow_kes"]
    r = c.req("POST", f"/milestones/{m['id']}/approve", t)
    assert r.status_code == 200 and r.json()["status"] == "PAYOUT_PENDING"
    mid = c.req("GET", f"/projects/{pid}", t).json()["summary"]
    assert mid["escrow_kes"] == before - 40000 and mid["in_flight_kes"] == 40000
    ref = c.req("GET", f"/milestones/{m['id']}", t).json()["payout"]["provider_ref"]
    assert ref.startswith("mockpay_")
    assert c.webhook("/webhooks/payout", {"provider_ref": ref, "status": "succeeded"}).status_code == 200
    assert c.webhook("/webhooks/payout", {"provider_ref": ref, "status": "failed", "reason": "late"}).status_code == 200  # ignored
    end = c.req("GET", f"/projects/{pid}", t).json()
    assert end["milestones"][0]["status"] == "PAID" and end["summary"]["released_kes"] == 40000
    assert c.req("GET", "/admin/reconcile", admin).json()["ok"] is True


def test_failed_payout_returns_funds_and_can_retry(c, admin):
    t, pid, _ = funded_project(c, admin)
    vt, vid = make_vendor(c, admin)
    m = c.req("POST", f"/projects/{pid}/milestones", t, json={"title": "Walls", "vendor_id": vid, "amount_kes": 30000}).json()
    c.req("POST", f"/milestones/{m['id']}/evidence", vt, json={"url": "https://photos.example.com/b.jpg"})
    escrow0 = c.req("GET", f"/projects/{pid}", t).json()["summary"]["escrow_kes"]
    c.req("POST", f"/milestones/{m['id']}/approve", t)
    ref = c.req("GET", f"/milestones/{m['id']}", t).json()["payout"]["provider_ref"]
    c.webhook("/webhooks/payout", {"provider_ref": ref, "status": "failed", "reason": "Invalid paybill"})
    d = c.req("GET", f"/projects/{pid}", t).json()
    assert d["milestones"][0]["status"] == "PAYOUT_FAILED" and d["summary"]["escrow_kes"] == escrow0
    assert c.req("POST", f"/milestones/{m['id']}/approve", t).status_code == 409  # must use retry
    r = c.req("POST", f"/milestones/{m['id']}/retry-payout", t)
    assert r.status_code == 200 and r.json()["status"] == "PAYOUT_PENDING" and r.json()["attempt"] == 2
    assert c.req("GET", "/admin/reconcile", admin).json()["ok"] is True


def test_cannot_overspend_escrow_or_budget(c, admin):
    t, pid, _ = funded_project(c, admin, usd=100, budget=500_000)  # ~12.8k KES in escrow
    vt, vid = make_vendor(c, admin)
    assert c.req("POST", f"/projects/{pid}/milestones", t, json={"title": "Big", "vendor_id": vid, "amount_kes": 600000}).status_code == 422
    m = c.req("POST", f"/projects/{pid}/milestones", t, json={"title": "Pricey", "vendor_id": vid, "amount_kes": 100000}).json()
    c.req("POST", f"/milestones/{m['id']}/evidence", vt, json={"url": "https://photos.example.com/c.jpg"})
    r = c.req("POST", f"/milestones/{m['id']}/approve", t)
    assert r.status_code == 409 and "escrow" in r.json()["detail"].lower()


def test_inspector_required_flow_and_roles(c, admin):
    t, pid, _ = funded_project(c, admin, inspector=True)
    vt, vid = make_vendor(c, admin)
    it, _ = c.register(uid(), "inspector", "Inspector")
    stranger, _ = c.register(uid())
    m = c.req("POST", f"/projects/{pid}/milestones", t, json={"title": "Roof", "vendor_id": vid, "amount_kes": 20000}).json()
    c.req("POST", f"/milestones/{m['id']}/evidence", vt, json={"url": "https://photos.example.com/d.jpg"})
    assert c.req("POST", f"/milestones/{m['id']}/approve", t).status_code == 409  # not verified yet
    assert c.req("POST", f"/milestones/{m['id']}/verify", it).status_code == 404  # not on project
    me = c.req("GET", "/me", it).json()
    import sqlalchemy as sa
    assert c.req("POST", f"/projects/{pid}/inspectors", t, json={"email": me["email"]}).status_code == 201
    assert c.req("POST", f"/milestones/{m['id']}/verify", t).status_code == 403  # owner cannot self-verify
    assert c.req("POST", f"/milestones/{m['id']}/verify", it).status_code == 200
    assert c.req("POST", f"/milestones/{m['id']}/approve", it).status_code == 403  # inspector cannot release funds
    assert c.req("POST", f"/milestones/{m['id']}/approve", t).status_code == 200
    # strangers see nothing
    assert c.req("GET", f"/projects/{pid}", stranger).status_code == 404
    assert c.req("POST", f"/milestones/{m['id']}/approve", stranger).status_code == 404


def test_family_viewer_is_read_only(c, admin):
    t, pid, _ = funded_project(c, admin)
    ft, _ = c.register(uid(), "family", "Mum")
    email = c.req("GET", "/me", ft).json()["email"]
    assert c.req("POST", f"/projects/{pid}/viewers", t, json={"email": email}).status_code == 201
    assert c.req("GET", f"/projects/{pid}", ft).json()["my_role"] == "viewer"
    q = c.req("POST", "/fx/quote", ft, json={"currency": "USD", "amount": 100}).json()
    r = c.req("POST", f"/projects/{pid}/fund", ft, json={"quote_id": q["quote_id"]}, headers={"Idempotency-Key": uuid.uuid4().hex})
    assert r.status_code == 403


def test_vendor_must_be_verified_and_admin_only_routes(c, admin):
    t, pid, _ = funded_project(c, admin)
    vt, _ = c.register(uid(), "vendor")
    vid = c.req("POST", "/vendors", vt, json={"name": "New Co", "category": "x", "payout_type": "till", "payout_account": "123456"}).json()["id"]
    assert c.req("POST", f"/projects/{pid}/milestones", t, json={"title": "X", "vendor_id": vid, "amount_kes": 1000}).status_code == 422
    assert c.req("POST", f"/admin/vendors/{vid}/verify", t).status_code == 403
    assert c.req("GET", "/admin/stats", t).status_code == 403
    assert c.req("GET", "/admin/stats").status_code == 401


def test_admin_endpoints_shape(c, admin):
    funded_project(c, admin)
    s = c.req("GET", "/admin/stats", admin).json()
    assert s["funded_gross_kes"] > 0 and len(s["funding_series"]) == 14 and s["reconcile"]["ok"]
    for path in ("users", "vendors", "payouts", "fundings", "audit", "ledger"):
        assert c.req("GET", f"/admin/{path}", admin).status_code == 200, path
    assert abs(c.req("GET", "/admin/ledger", admin).json()["total_kes"]) < 1e-9


def test_notifications_created_and_marked_read(c, admin):
    t, pid, _ = funded_project(c, admin)
    n = c.req("GET", "/notifications", t).json()
    assert n["unread"] >= 1 and n["items"][0]["title"] == "Funds received"
    c.req("POST", "/notifications/read", t)
    assert c.req("GET", "/notifications", t).json()["unread"] == 0


def test_auth_basics(c):
    e = uid()
    c.register(e)
    assert c.tc.post("/auth/register", json={"email": e, "name": "Dup", "password": "correct-horse-1"}).status_code == 409
    assert c.tc.post("/auth/login", json={"email": e, "password": "wrong-password"}).status_code == 401
    assert c.tc.post("/auth/register", json={"email": uid(), "name": "Adm", "password": "correct-horse-1", "role": "admin"}).status_code == 422
    assert c.tc.post("/auth/register", json={"email": uid(), "name": "Short", "password": "short"}).status_code == 422
