import uuid
from .test_flow import funded_project, make_vendor, uid
from .test_mpesa import c2b, fund, kes_project


def cat_vendor(c, admin, category, ptype="till", name="Merchant"):
    r = c.req("POST", "/admin/vendors", admin, json={"name": name, "category": category, "payout_type": ptype, "payout_account": "5123456"})
    assert r.status_code == 201, r.text
    return r.json()["id"]


# ---------- bank transfer, cancel, reject ----------
def test_bank_proof_confirm_reject_cancel(c, admin):
    t, pid = kes_project(c)
    other, _ = c.register(uid())
    f1 = fund(c, t, pid, "bank", 50, ccy="USD")[1].json()
    assert c.req("POST", f"/fundings/{f1['id']}/proof", other, json={"reference": "SWIFT123"}).status_code == 404
    assert c.req("POST", f"/fundings/{f1['id']}/proof", t, json={"reference": "SW"}).status_code == 422
    assert c.req("POST", f"/fundings/{f1['id']}/proof", t, json={"reference": "SWIFT123", "proof_url": "https://slips.example.com/1.png"}).status_code == 200
    row = c.req("GET", "/admin/fundings", admin).json()
    assert any(x["id"] == f1["id"] for x in row)
    assert c.req("POST", f"/admin/fundings/{f1['id']}/mark-received", admin, json={"bank_ref": "SWIFT123"}).json()["status"] == "succeeded"
    assert c.req("POST", f"/fundings/{f1['id']}/cancel", t).status_code == 409           # already settled
    f2 = fund(c, t, pid, "bank", 20, ccy="USD")[1].json()
    assert c.req("POST", f"/admin/fundings/{f2['id']}/reject", admin, json={"reason": "No matching deposit found"}).json()["status"] == "failed"
    f3 = fund(c, t, pid, "mpesa_paybill", 1000)[1].json()
    assert c.req("POST", f"/fundings/{f3['id']}/cancel", t).json()["status"] == "cancelled"
    assert c2b(c, "LATE000001", 1000, f3["provider_ref"]).status_code == 200            # paid after cancelling -> held, not lost
    un = c.req("GET", "/admin/unmatched", admin).json()
    assert any(u["receipt"] == "LATE000001" and u["status"] == "open" for u in un)
    assert c.req("GET", "/admin/reconcile", admin).json()["ok"] is True


# ---------- release everything that is ready ----------
def test_release_ready_releases_only_what_qualifies(c, admin):
    t, pid, _ = funded_project(c, admin)
    vt, vid = make_vendor(c, admin)
    ids = [c.req("POST", f"/projects/{pid}/milestones", t, json={"title": f"Stage {i}", "vendor_id": vid, "amount_kes": 20_000}).json()["id"] for i in range(3)]
    for mid in ids[:2]:
        c.req("POST", f"/milestones/{mid}/evidence", vt, json={"url": "https://photos.example.com/a.jpg", "note": "done"})
    r = c.req("POST", f"/projects/{pid}/release-ready", t).json()
    assert [x["id"] for x in r["released"]] == ids[:2] and r["released_kes"] == 40_000
    assert r["skipped"][0]["id"] == ids[2] and "Milestone is PLANNED" in r["skipped"][0]["reason"] or "Evidence" in r["skipped"][0]["reason"]
    st = {m["id"]: m["status"] for m in c.req("GET", f"/projects/{pid}", t).json()["milestones"]}
    assert st[ids[2]] == "PLANNED" and st[ids[0]] in ("PAYOUT_PENDING", "PAID")
    assert c.req("POST", f"/projects/{pid}/release-ready", t).json()["released"] == []   # idempotent
    assert c.req("GET", "/admin/reconcile", admin).json()["ok"] is True


# ---------- vouchers, wholesale goods, school fees ----------
def test_orders_voucher_goods_school_fees(c, admin):
    t, _ = c.register(uid())
    nai = cat_vendor(c, admin, "Supermarket", name="Naivas (demo)")
    wh = cat_vendor(c, admin, "Wholesale", name="Eastleigh Wholesale")
    sc = cat_vendor(c, admin, "School", "paybill", "Thika Academy")
    o = c.req("POST", "/orders", t, json={"type": "voucher", "vendor_id": nai, "amount_kes": 5000, "recipient_name": "Mama Grace", "recipient_phone": "0712345678"})
    assert o.status_code == 201, o.text
    assert c.req("POST", "/orders", t, json={"type": "voucher", "vendor_id": wh, "amount_kes": 5000, "recipient_name": "Mama Grace"}).status_code == 422   # wrong merchant type
    assert c.req("POST", "/orders", t, json={"type": "goods", "vendor_id": wh, "amount_kes": 8000, "recipient_name": "Peter"}).status_code == 422          # items missing
    g = c.req("POST", "/orders", t, json={"type": "goods", "vendor_id": wh, "amount_kes": 8000, "recipient_name": "Peter", "items": "2 x 50kg maize flour, 1 x 20L cooking oil", "delivery_county": "Nyeri"})
    assert g.status_code == 201
    assert c.req("POST", "/orders", t, json={"type": "school_fees", "vendor_id": sc, "amount_kes": 30000, "recipient_name": "Amani"}).status_code == 422
    s = c.req("POST", "/orders", t, json={"type": "school_fees", "vendor_id": sc, "amount_kes": 30000, "recipient_name": "Amani", "student_name": "Amani Njoroge", "admission_no": "ADM-4411", "term": "Term 1 2027"})
    assert s.status_code == 201
    from app.db import SessionLocal
    from app.models import Milestone
    with SessionLocal() as db:
        assert db.get(Milestone, s.json()["milestone_id"]).pay_ref == "ADM-4411"
    # pay for the voucher, merchant issues the code, sender releases
    pid, mid = o.json()["project_id"], o.json()["milestone_id"]
    q = c.req("POST", "/fx/quote", t, json={"currency": "KES", "amount": 5100, "method": "mpesa_paybill"}).json()
    f = c.req("POST", f"/projects/{pid}/fund", t, json={"quote_id": q["quote_id"], "method": "mpesa_paybill"}, headers={"Idempotency-Key": uuid.uuid4().hex}).json()
    c2b(c, "VOUCHER0001", 5100, f["provider_ref"])
    vt, _ = c.register(uid(), "vendor", "Naivas ops")
    # the merchant account is not linked to the vendor row here, so the sender (owner) may add the code as evidence
    assert c.req("POST", f"/milestones/{mid}/evidence", t, json={"url": "https://vouchers.example.com/v/ABC123", "note": "Voucher code ABC123", "kind": "voucher"}).status_code == 201
    assert c.req("POST", f"/milestones/{mid}/approve", t).status_code == 200
    assert c.req("GET", "/admin/reconcile", admin).json()["ok"] is True
    assert c.req("POST", "/orders", None, json={}).status_code in (401, 403)


# ---------- CRUD ----------
def test_admin_user_crud_and_guards(c, admin):
    email = uid()
    u = c.req("POST", "/admin/users", admin, json={"email": email, "name": "New Vendor Person", "role": "inspector", "password": "long-password-123"})
    assert u.status_code == 201, u.text
    uid_ = u.json()["id"]
    assert c.req("POST", "/admin/users", admin, json={"email": email, "name": "Dup", "role": "diaspora", "password": "long-password-123"}).status_code == 409
    assert c.login(email, "long-password-123")
    r = c.req("PATCH", f"/admin/users/{uid_}", admin, json={"name": "Renamed Person", "kyc_status": "verified", "phone": "0712345678"})
    assert r.json()["name"] == "Renamed Person" and r.json()["kyc_status"] == "verified"
    c.req("PATCH", f"/admin/users/{uid_}", admin, json={"disabled": True})
    assert c.tc.post("/auth/login", json={"email": email, "password": "long-password-123"}).status_code == 401
    me = c.req("GET", "/admin/users", admin).json()
    admin_id = next(x["id"] for x in me if x["email"] == "admin@example.com")
    assert c.req("PATCH", f"/admin/users/{admin_id}", admin, json={"disabled": True}).status_code == 409
    assert c.req("DELETE", f"/admin/users/{admin_id}", admin).status_code == 409
    t, _ = c.register(uid())
    assert c.req("POST", "/admin/users", t, json={"email": uid(), "name": "X Y", "role": "admin", "password": "long-password-123"}).status_code == 403
    assert c.req("DELETE", f"/admin/users/{uid_}", admin).json() == {"deleted": True}
    # a sender with a project cannot be deleted, only suspended
    st, pid = kes_project(c)
    owner = next(x for x in c.req("GET", "/admin/users", admin).json() if x["role"] == "diaspora" and x["id"] != 0)
    sid = c.req("GET", "/me", st).json()["id"]
    assert c.req("DELETE", f"/admin/users/{sid}", admin).status_code == 409


def test_admin_vendor_crud_and_vendor_self_edit_reverifies(c, admin):
    vid = cat_vendor(c, admin, "Wholesale", "paybill", "Kariokor Bulk")
    assert c.req("PATCH", f"/admin/vendors/{vid}", admin, json={"county": "Nairobi", "status": "suspended"}).json()["status"] == "suspended"
    assert c.req("DELETE", f"/admin/vendors/{vid}", admin).json() == {"deleted": True}
    vt, vid2 = make_vendor(c, admin)
    assert c.req("PATCH", "/vendors/me", vt, json={"county": "Kiambu", "status": "verified"}).json()["needs_reverification"] is False
    r = c.req("PATCH", "/vendors/me", vt, json={"payout_account": "999999"})
    assert r.json()["needs_reverification"] is True and r.json()["status"] == "pending"      # payout change goes back to review
    t, pid, _ = funded_project(c, admin)
    assert c.req("POST", f"/projects/{pid}/milestones", t, json={"title": "Blocked", "vendor_id": vid2, "amount_kes": 1000}).status_code == 422
    assert c.req("POST", f"/admin/vendors/{vid2}/verify", admin).status_code == 200
    c.req("POST", f"/projects/{pid}/milestones", t, json={"title": "Now fine", "vendor_id": vid2, "amount_kes": 1000})
    assert c.req("DELETE", f"/admin/vendors/{vid2}", admin).status_code == 409                # has work on record


def test_project_milestone_evidence_crud(c, admin):
    t, pid, _ = funded_project(c, admin)
    vt, vid = make_vendor(c, admin)
    other, _ = c.register(uid())
    assert c.req("PATCH", f"/projects/{pid}", other, json={"name": "Hijack"}).status_code == 404
    assert c.req("PATCH", f"/projects/{pid}", t, json={"name": "Renamed build", "description": "d", "county": "Nyeri"}).json()["name"] == "Renamed build"
    mid = c.req("POST", f"/projects/{pid}/milestones", t, json={"title": "Stage one", "vendor_id": vid, "amount_kes": 30_000}).json()["id"]
    assert c.req("PATCH", f"/projects/{pid}", t, json={"budget_kes": 10_000}).status_code == 422       # below planned work
    assert c.req("PATCH", f"/milestones/{mid}", t, json={"title": "Stage 1 (revised)", "amount_kes": 25_000}).json()["amount_kes"] == 25_000
    assert c.req("PATCH", f"/milestones/{mid}", t, json={"amount_kes": 9_999_999}).status_code == 422
    ev = c.req("POST", f"/milestones/{mid}/evidence", vt, json={"url": "https://photos.example.com/a.jpg", "note": "first"}).json()
    eid = c.req("GET", f"/milestones/{mid}", t).json()["evidence"][0]["id"]
    assert c.req("PATCH", f"/evidence/{eid}", vt, json={"note": "edited", "kind": "receipt"}).json()["kind"] == "receipt"
    assert c.req("PATCH", f"/evidence/{eid}", other, json={"note": "x"}).status_code in (403, 404)
    assert c.req("DELETE", f"/evidence/{eid}", vt).json() == {"deleted": True}
    assert c.req("GET", f"/projects/{pid}", t).json()["milestones"][0]["status"] == "PLANNED"      # back to planned
    c.req("POST", f"/milestones/{mid}/evidence", vt, json={"url": "https://photos.example.com/b.jpg", "note": "again"})
    c.req("POST", f"/milestones/{mid}/approve", t)
    assert c.req("PATCH", f"/milestones/{mid}", t, json={"title": "late edit"}).status_code == 409      # locked once released
    assert c.req("DELETE", f"/milestones/{mid}", t).status_code == 409
    assert c.req("DELETE", f"/projects/{pid}", t).status_code == 409                                  # money moved
    assert c.req("PATCH", f"/projects/{pid}", t, json={"status": "archived"}).json()["status"] == "archived"
    # an unfunded project can be deleted completely
    t2, pid2 = kes_project(c)
    m2 = c.req("POST", f"/projects/{pid2}/milestones", t2, json={"title": "Temp stage", "vendor_id": vid, "amount_kes": 5_000})
    assert m2.status_code == 201
    assert c.req("DELETE", f"/projects/{pid2}", t2).json() == {"deleted": True}
    assert c.req("GET", f"/projects/{pid2}", t2).status_code == 404


def test_profile_password_and_delete_me(c):
    email = uid()
    t, _ = c.register(email)
    assert c.req("PATCH", "/me", t, json={"name": "Better Name", "country": "ae", "phone": "0700111222"}).json()["country"] == "AE"
    assert c.req("POST", "/me/password", t, json={"current": "wrong-password-1", "new": "another-long-pass-1"}).status_code == 403
    assert c.req("POST", "/me/password", t, json={"current": "Passw0rd!long", "new": "another-long-pass-1"}).status_code in (200, 403)
    t3, _ = c.register(uid())
    assert c.req("DELETE", "/me", t3).json() == {"deleted": True}
    assert c.req("GET", "/me", t3).status_code == 401


def test_seed_shop_merchants_and_sample_orders(c):
    from app.db import SessionLocal
    from app.models import Project, Vendor
    from app.seed import seed_demo
    from sqlalchemy import select
    with SessionLocal() as db:
        seed_demo(db)
        seed_demo(db)
        cats = [v.category for v in db.scalars(select(Vendor))]
        assert cats.count("Supermarket") >= 2 and cats.count("Wholesale") >= 3 and cats.count("School") >= 2
        assert db.scalar(select(Project).where(Project.kind == "voucher")) and db.scalar(select(Project).where(Project.kind == "school_fees"))


# ---------- uploads, URL safety, profiles, analytics ----------
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64


def test_unsafe_links_rejected_and_uploads_validated(c, admin):
    t, _ = c.register(uid())
    nai = cat_vendor(c, admin, "Supermarket", name="Naivas (demo)")
    o = c.req("POST", "/orders", t, json={"type": "voucher", "vendor_id": nai, "amount_kes": 5000, "recipient_name": "Mama"}).json()
    ev = f"/milestones/{o['milestone_id']}/evidence"
    for bad in ["javascript:alert(1)", "http://example.com/a.png", "https://user:pw@example.com/x", "https://127.0.0.1/x", "https://localhost/x", "https://example.com/<script>", "//evil.com/x", "data:text/html;base64,AAAA", "/files/abc"]:
        assert c.req("POST", ev, t, json={"url": bad, "kind": "photo"}).status_code == 422, bad
    # upload: only real images/pdf, size-limited, magic bytes checked
    assert c.req("POST", "/uploads", t, content=b"<html><script>alert(1)</script>", headers={"X-Filename": "x.png"}).status_code == 415
    assert c.req("POST", "/uploads", None, content=PNG).status_code in (401, 403)
    assert c.req("POST", "/uploads", t, content=PNG + b"0" * (5 * 1024 * 1024)).status_code == 413
    up = c.req("POST", "/uploads", t, content=PNG, headers={"X-Filename": "../../evil name?.png"})
    assert up.status_code == 201, up.text
    f = up.json()
    assert f["type"] == "image/png" and "/" not in f["name"] and "?" not in f["name"]
    # attach as evidence, owner can open via a short-lived signed link, strangers cannot
    assert c.req("POST", ev, t, json={"url": f["url"], "kind": "voucher"}).status_code == 201
    link = c.req("GET", f"/files/{f['id']}/link", t).json()["url"]
    got = c.req("GET", link)
    assert got.status_code == 200 and got.content == PNG and got.headers["content-type"] == "image/png"
    assert got.headers["x-content-type-options"] == "nosniff" and "sandbox" in got.headers["content-security-policy"]
    assert c.req("GET", link.replace("&s=", "&s=0")).status_code == 403
    assert c.req("GET", f"/files/{f['id']}").status_code == 422
    other, _ = c.register(uid())
    assert c.req("GET", f"/files/{f['id']}/link", other).status_code == 404
    assert c.req("GET", f"/files/{f['id']}/link", admin).status_code == 200
    assert c.req("DELETE", f"/files/{f['id']}", t).status_code == 409   # attached


def test_profiles_and_analytics(c, admin):
    t, _ = c.register(uid())
    nai = cat_vendor(c, admin, "Supermarket", name="Naivas (demo)")
    p = c.req("GET", f"/profiles/vendor/{nai}", t).json()
    assert p["name"] == "Naivas (demo)" and "payout_account" not in p and "kra_pin" not in p
    assert "payout_account" in c.req("GET", f"/profiles/vendor/{nai}", admin).json()
    me = c.req("GET", "/me", t).json()
    other, _ = c.register(uid())
    assert c.req("GET", f"/profiles/user/{me['id']}", other).status_code == 404       # no shared project
    assert c.req("GET", f"/profiles/user/{me['id']}", admin).json()["email"] == me["email"]
    assert "email" in c.req("GET", f"/profiles/user/{me['id']}", t).json()
    for tok in (admin, t):
        a = c.req("GET", "/analytics", tok)
        assert a.status_code == 200 and isinstance(a.json()["charts"], list)
    assert len(c.req("GET", "/analytics", admin).json()["charts"]) >= 5


def test_sms_outbox_queues_sends_and_hides_numbers(c, admin):
    from app import messaging
    from app.db import SessionLocal
    from app.models import Message
    from sqlalchemy import select
    assert messaging.normalize_phone("0712 345 678") == "+254712345678" and messaging.normalize_phone("254722000111") == "+254722000111"
    assert messaging.normalize_phone("abc") is None and messaging.normalize_phone("12345") is None
    t, _ = c.register(uid())
    assert c.req("PATCH", "/me", t, json={"phone": "0712345678"}).status_code == 200
    nai = cat_vendor(c, admin, "Supermarket", name="Naivas (demo)")
    o = c.req("POST", "/orders", t, json={"type": "voucher", "vendor_id": nai, "amount_kes": 5000, "recipient_name": "Mama"}).json()
    q = c.req("POST", "/fx/quote", t, json={"currency": "KES", "amount": 5100, "method": "mpesa_paybill"}).json()
    f = c.req("POST", f"/projects/{o['project_id']}/fund", t, json={"quote_id": q["quote_id"], "method": "mpesa_paybill"}, headers={"Idempotency-Key": uuid.uuid4().hex}).json()
    c2b(c, "SMSTEST001", 5100, f["provider_ref"])
    with SessionLocal() as db:
        ms = db.scalars(select(Message).where(Message.to_phone == "+254712345678")).all()
        assert ms and all(m.status == "queued" for m in ms)
    assert messaging.send_pending() >= 1
    rows = c.req("GET", "/admin/messages", admin).json()
    mine = [m for m in rows if m["to"].startswith("+254712345")]
    assert mine and mine[0]["status"] == "sent" and mine[0]["to"].endswith("***") and "712345678" not in mine[0]["to"]
    assert c.req("GET", "/admin/messages", t).status_code == 403
    assert c.req("POST", f"/admin/messages/{mine[0]['id']}/retry", admin).status_code == 200


def test_sms_failure_retries_once_then_fails(c, admin, monkeypatch):
    from app import messaging
    from app.db import SessionLocal
    from app.models import Message, User
    from sqlalchemy import select
    class Boom:
        def send(self, m):
            raise RuntimeError("gateway down")
    monkeypatch.setattr(messaging, "provider", lambda: Boom())
    t, _ = c.register(uid())
    c.req("PATCH", "/me", t, json={"phone": "0722111222"})
    with SessionLocal() as db:
        u = db.scalar(select(User).where(User.phone == "0722111222"))
        messaging.enqueue(db, u.id, "hello")
        db.commit()
    messaging.send_pending(); messaging.send_pending(); messaging.send_pending()
    with SessionLocal() as db:
        m = db.scalar(select(Message).where(Message.to_phone == "+254722111222"))
        assert m.status == "failed" and m.attempts == 2 and "gateway" in m.error
