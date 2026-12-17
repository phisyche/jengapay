import base64
import uuid

from app.config import settings

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")
PDF = b"%PDF-1.4\n%test\n"


def up(c, tok, data=PNG):
    r = c.req("POST", "/uploads", tok, content=data, headers={"x-filename": "id.png", "content-type": "application/octet-stream"})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def sender(c):
    tok, uid = c.register(f"k{uuid.uuid4().hex[:8]}@example.com")
    return tok, uid


def submit(c, tok, doc="national_id", back=True, selfie=None):
    body = {"doc_type": doc, "front_upload_id": up(c, tok), "back_upload_id": up(c, tok) if back else None, "selfie_upload_id": selfie or up(c, tok)}
    return c.req("POST", "/kyc", tok, json=body)


def me(c, tok):
    return c.req("GET", "/me", tok).json()["kyc_status"]


def test_happy_path_approve(c, admin):
    t, uid = sender(c)
    assert me(c, t) == "unverified"
    r = submit(c, t)
    assert r.status_code == 201 and r.json()["status"] == "pending"
    assert me(c, t) == "pending"
    m = c.req("GET", "/kyc/me", t).json()
    assert m["status"] == "pending" and m["kyc_status"] == "pending"
    q = c.req("GET", "/admin/kyc?status=pending", admin).json()
    row = next(x for x in q if x["user_id"] == uid)
    assert row["email"] and row["front_upload_id"] and row["selfie_upload_id"] and row["doc_type"] == "national_id"
    # reviewer opens the file through a signed link
    link = c.req("GET", f"/files/{row['front_upload_id']}/link", admin).json()["url"]
    assert c.req("GET", link).status_code == 200
    assert c.req("POST", f"/admin/kyc/{row['id']}/approve", admin).json()["status"] == "approved"
    assert me(c, t) == "verified"
    assert c.req("POST", f"/admin/kyc/{row['id']}/approve", admin).status_code == 409
    notes = c.req("GET", "/notifications", t).json()
    assert "Identity verified" in str(notes)
    assert submit(c, t).status_code == 409  # already verified


def test_reject_then_resubmit(c, admin):
    t, uid = sender(c)
    sid = submit(c, t, doc="passport", back=False).json()["id"]
    assert c.req("POST", f"/admin/kyc/{sid}/reject", admin, json={"reason": "no"}).status_code == 422
    assert c.req("POST", f"/admin/kyc/{sid}/reject", admin, json={}).status_code == 422
    assert c.req("POST", f"/admin/kyc/{sid}/reject", admin, json={"reason": "x" * 201}).status_code == 422
    assert c.req("POST", f"/admin/kyc/{sid}/reject", admin, json={"reason": "Photo is blurry"}).status_code == 200
    assert me(c, t) == "unverified"
    m = c.req("GET", "/kyc/me", t).json()
    assert m["status"] == "rejected" and m["reason"] == "Photo is blurry"
    r2 = submit(c, t)
    assert r2.status_code == 201 and me(c, t) == "pending"
    assert c.req("GET", "/kyc/me", t).json()["submission"]["id"] == r2.json()["id"]


def test_upload_ownership_and_selfie_type(c):
    a, _ = sender(c)
    b, _ = sender(c)
    mine, theirs = up(c, a), up(c, b)
    base = {"doc_type": "national_id", "front_upload_id": mine}
    assert c.req("POST", "/kyc", a, json={**base, "selfie_upload_id": theirs}).status_code == 404
    assert c.req("POST", "/kyc", a, json={**base, "selfie_upload_id": 999999}).status_code == 404
    assert c.req("POST", "/kyc", a, json={**base, "selfie_upload_id": up(c, a, PDF)}).status_code == 422  # selfie not an image
    assert c.req("POST", "/kyc", a, json={**base, "selfie_upload_id": mine}).status_code == 422  # same file twice
    assert c.req("POST", "/kyc", a, json={**base, "doc_type": "driving", "selfie_upload_id": up(c, a)}).status_code == 422
    assert me(c, a) == "unverified"
    # a PDF is fine for the document itself
    assert c.req("POST", "/kyc", a, json={"doc_type": "passport", "front_upload_id": up(c, a, PDF), "selfie_upload_id": up(c, a)}).status_code == 201


def test_one_open_submission_and_roles(c):
    t, _ = sender(c)
    assert submit(c, t).status_code == 201
    assert submit(c, t).status_code == 409
    v, _ = c.register(f"v{uuid.uuid4().hex[:8]}@example.com", role="vendor")
    assert submit(c, v).status_code == 403


def test_non_admin_cannot_list_or_decide(c, admin):
    t, _ = sender(c)
    sid = submit(c, t).json()["id"]
    assert c.req("GET", "/admin/kyc", t).status_code == 403
    assert c.req("POST", f"/admin/kyc/{sid}/approve", t).status_code == 403
    assert c.req("POST", f"/admin/kyc/{sid}/reject", t, json={"reason": "nope nope"}).status_code == 403
    assert c.req("GET", "/admin/kyc").status_code in (401, 403)
    assert me(c, t) == "pending"


def test_unverified_cap_applies_while_pending_then_lifts(c, admin):
    from .test_mpesa import fund, kes_project
    t, pid = kes_project(c)
    big = settings.unverified_per_txn_kes + 1000
    assert fund(c, t, pid, "mpesa_paybill", big)[1].status_code == 403
    sid = submit(c, t).json()["id"]
    assert fund(c, t, pid, "mpesa_paybill", big)[1].status_code == 403  # pending is capped like unverified
    assert c.req("POST", f"/admin/kyc/{sid}/approve", admin).status_code == 200
    assert fund(c, t, pid, "mpesa_paybill", big)[1].status_code in (200, 201)


def test_owner_cannot_delete_attached_files(c, admin):
    t, _ = sender(c)
    s = submit(c, t).json()
    row = next(x for x in c.req("GET", "/admin/kyc", admin).json() if x["id"] == s["id"])
    ids = [row["front_upload_id"], row["back_upload_id"], row["selfie_upload_id"]]
    for i in ids:
        assert c.req("DELETE", f"/files/{i}", t).status_code == 409
    free = up(c, t)
    assert c.req("DELETE", f"/files/{free}", t).status_code == 200  # unrelated upload still deletable
    c.req("POST", f"/admin/kyc/{s['id']}/approve", admin)
    assert c.req("DELETE", f"/files/{ids[0]}", t).status_code == 409  # approved: still locked
    t2, _ = sender(c)
    s2 = submit(c, t2).json()
    row2 = next(x for x in c.req("GET", "/admin/kyc", admin).json() if x["id"] == s2["id"])
    c.req("POST", f"/admin/kyc/{s2['id']}/reject", admin, json={"reason": "Not readable"})
    assert c.req("DELETE", f"/files/{row2['front_upload_id']}", t2).status_code == 200  # rejected: released


def test_other_user_cannot_open_kyc_files(c):
    t, _ = sender(c)
    other, _ = sender(c)
    submit(c, t)
    mine = up(c, t)
    assert c.req("GET", f"/files/{mine}/link", other).status_code == 404
    assert c.req("GET", f"/files/{mine}/link", t).status_code == 200
