"""Create / read / update / delete for every account type, bank-transfer completion, one-click release and shop/school orders.
Rule of thumb: anything that has touched money is never deleted, only closed, suspended or archived."""
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from .files import safe_url
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from . import commerce, services as svc
from .util import check_password, guard as _guard, minor
from .db import get_db
from .models import (AuditEvent, Evidence, Funding, Milestone, Notification, Payout, Project, ProjectMember, User, Vendor)
from .security import current_user, hash_password, require_admin, verify_password

r = APIRouter()
ROLES = "^(diaspora|family|vendor|inspector|admin)$"


# ===================== profile (every role) =====================
class ProfileIn(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=120)
    country: str | None = Field(default=None, min_length=2, max_length=2)
    phone: str | None = Field(default=None, max_length=20)


@r.patch("/me")
def update_me(body: ProfileIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(user, k, v.upper() if k == "country" else v)
    svc.audit(db, None, user.id, "profile_updated")
    db.commit()
    return {"id": user.id, "name": user.name, "country": user.country, "phone": user.phone}


class PasswordIn(BaseModel):
    current: str
    new: str = Field(min_length=10, max_length=128)

    _pw = field_validator("new")(check_password)


@r.post("/me/password")
def change_password(body: PasswordIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not verify_password(body.current, user.password_hash):
        raise HTTPException(403, "Current password is wrong")
    user.password_hash = hash_password(body.new)
    svc.audit(db, None, user.id, "password_changed")
    db.commit()
    return {"ok": True}


def _delete_user(db: Session, u: User):
    owns = db.scalar(select(func.count()).select_from(ProjectMember).where(ProjectMember.user_id == u.id, ProjectMember.role == "owner"))
    if owns or db.scalar(select(func.count()).select_from(Funding).where(Funding.user_id == u.id)):
        raise HTTPException(409, "This account has projects or payments on record. Suspend it instead of deleting it.")
    v = db.scalar(select(Vendor).where(Vendor.user_id == u.id))
    if v and db.scalar(select(func.count()).select_from(Milestone).where(Milestone.vendor_id == v.id)):
        raise HTTPException(409, "This vendor has work on record. Suspend it instead of deleting it.")
    try:
        db.execute(delete(ProjectMember).where(ProjectMember.user_id == u.id))
        db.execute(delete(Notification).where(Notification.user_id == u.id))
        db.execute(update(AuditEvent).where(AuditEvent.actor_id == u.id).values(actor_id=None))
        if v:
            db.delete(v)
        db.delete(u)
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "This account is referenced by other records. Suspend it instead.")


@r.delete("/me")
def delete_me(user: User = Depends(current_user), db: Session = Depends(get_db)):
    if user.role == "admin":
        raise HTTPException(403, "Admin accounts are removed by another admin")
    _delete_user(db, user)
    db.commit()
    return {"deleted": True}


# ===================== admin: users =====================
class UserIn(BaseModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    name: str = Field(min_length=2, max_length=120)
    role: str = Field(pattern=ROLES)
    country: str | None = Field(default="KE", min_length=2, max_length=2)
    phone: str | None = None
    password: str = Field(min_length=10, max_length=128)
    kyc_status: str = Field(default="unverified", pattern="^(unverified|verified)$")

    _pw = field_validator("password")(check_password)


class UserPatch(BaseModel):
    email: str | None = Field(default=None, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    name: str | None = Field(default=None, min_length=2, max_length=120)
    role: str | None = Field(default=None, pattern=ROLES)
    country: str | None = Field(default=None, min_length=2, max_length=2)
    phone: str | None = None
    kyc_status: str | None = Field(default=None, pattern="^(unverified|verified)$")
    disabled: bool | None = None
    password: str | None = Field(default=None, min_length=10, max_length=128)

    _pw = field_validator("password")(check_password)


def _user_row(u: User):
    return {"id": u.id, "name": u.name, "email": u.email, "role": u.role, "country": u.country, "phone": u.phone,
            "kyc_status": u.kyc_status, "disabled": u.disabled, "joined": u.created_at.isoformat() + "Z"}


@r.post("/admin/users", status_code=201)
def admin_create_user(body: UserIn, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    email = body.email.lower()
    if db.scalar(select(User.id).where(User.email == email)):
        raise HTTPException(409, "Email already registered")
    u = User(email=email, name=body.name, role=body.role, country=(body.country or "KE").upper(), phone=body.phone,
             kyc_status=body.kyc_status, password_hash=hash_password(body.password))
    db.add(u)
    db.flush()
    svc.audit(db, None, admin.id, "user_created", user_id=u.id, role=u.role)
    db.commit()
    return _user_row(u)


@r.get("/admin/users/{uid}")
def admin_get_user(uid: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    u = db.get(User, uid)
    if not u:
        raise HTTPException(404, "User not found")
    n_proj = db.scalar(select(func.count()).select_from(ProjectMember).where(ProjectMember.user_id == uid)) or 0
    n_fund = db.scalar(select(func.count()).select_from(Funding).where(Funding.user_id == uid)) or 0
    return {**_user_row(u), "projects": n_proj, "fundings": n_fund}


@r.patch("/admin/users/{uid}")
def admin_update_user(uid: int, body: UserPatch, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    u = db.get(User, uid)
    if not u:
        raise HTTPException(404, "User not found")
    d = body.model_dump(exclude_none=True)
    if uid == admin.id and (d.get("disabled") or d.get("role", "admin") != "admin"):
        raise HTTPException(409, "You cannot disable or demote your own admin account")
    if "email" in d:
        d["email"] = d["email"].lower()
        if db.scalar(select(User.id).where(User.email == d["email"], User.id != uid)):
            raise HTTPException(409, "Email already registered")
    if "password" in d:
        u.password_hash = hash_password(d.pop("password"))
    for k, v in d.items():
        setattr(u, k, v.upper() if k == "country" else v)
    svc.audit(db, None, admin.id, "user_updated", user_id=uid, fields=sorted(body.model_dump(exclude_none=True)))
    db.commit()
    return _user_row(u)


@r.delete("/admin/users/{uid}")
def admin_delete_user(uid: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    u = db.get(User, uid)
    if not u:
        raise HTTPException(404, "User not found")
    if uid == admin.id:
        raise HTTPException(409, "You cannot delete your own account")
    _delete_user(db, u)
    svc.audit(db, None, admin.id, "user_deleted", user_id=uid, email=u.email)
    db.commit()
    return {"deleted": True}


# ===================== vendors =====================
class VendorPatch(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=160)
    category: str | None = None
    payout_type: str | None = Field(default=None, pattern="^(paybill|till|phone|bank)$")
    payout_account: str | None = Field(default=None, min_length=3, max_length=40)
    payout_reference: str | None = None
    kra_pin: str | None = None
    county: str | None = None
    status: str | None = Field(default=None, pattern="^(pending|verified|suspended)$")  # admin only


class AdminVendorIn(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    category: str
    payout_type: str = Field(pattern="^(paybill|till|phone|bank)$")
    payout_account: str = Field(min_length=3, max_length=40)
    payout_reference: str | None = None
    kra_pin: str | None = None
    county: str | None = None
    user_id: int | None = None
    status: str = Field(default="verified", pattern="^(pending|verified|suspended)$")


def _vendor_row(v: Vendor):
    return {"id": v.id, "name": v.name, "category": v.category, "county": v.county, "payout_type": v.payout_type,
            "payout_account": v.payout_account, "payout_reference": v.payout_reference, "kra_pin": v.kra_pin, "status": v.status, "user_id": v.user_id}


@r.post("/admin/vendors", status_code=201)
def admin_create_vendor(body: AdminVendorIn, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    v = Vendor(**body.model_dump())
    db.add(v)
    db.flush()
    svc.audit(db, None, admin.id, "vendor_created", vendor_id=v.id)
    db.commit()
    return _vendor_row(v)


@r.patch("/admin/vendors/{vid}")
def admin_update_vendor(vid: int, body: VendorPatch, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    v = db.get(Vendor, vid)
    if not v:
        raise HTTPException(404, "Vendor not found")
    for k, val in body.model_dump(exclude_none=True).items():
        setattr(v, k, val)
    svc.audit(db, None, admin.id, "vendor_updated", vendor_id=vid)
    db.commit()
    return _vendor_row(v)


@r.delete("/admin/vendors/{vid}")
def admin_delete_vendor(vid: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    v = db.get(Vendor, vid)
    if not v:
        raise HTTPException(404, "Vendor not found")
    if db.scalar(select(func.count()).select_from(Milestone).where(Milestone.vendor_id == vid)):
        raise HTTPException(409, "This vendor has work on record. Suspend it instead.")
    db.delete(v)
    svc.audit(db, None, admin.id, "vendor_deleted", vendor_id=vid, name=v.name)
    db.commit()
    return {"deleted": True}


def _my_vendor(db: Session, user: User) -> Vendor:
    v = db.scalar(select(Vendor).where(Vendor.user_id == user.id))
    if not v:
        raise HTTPException(404, "No vendor profile on this account")
    return v


@r.get("/vendors/me")
def my_vendor(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return _vendor_row(_my_vendor(db, user))


@r.patch("/vendors/me")
def update_my_vendor(body: VendorPatch, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """A vendor edits its own profile. Changing where money is paid sends it back to review, so nobody can redirect payouts silently."""
    v = _my_vendor(db, user)
    d = body.model_dump(exclude_none=True)
    d.pop("status", None)
    re_verify = any(k in d and d[k] != getattr(v, k) for k in ("payout_type", "payout_account", "payout_reference", "kra_pin"))
    for k, val in d.items():
        setattr(v, k, val)
    if re_verify and v.status == "verified":
        v.status = "pending"
        svc.notify(db, svc._admins(db), "admin", "Vendor payout details changed", f"{v.name} needs re-verification before it can be paid.")
    svc.audit(db, None, user.id, "vendor_self_updated", vendor_id=v.id, reverify=re_verify)
    db.commit()
    return {**_vendor_row(v), "needs_reverification": re_verify}


# ===================== projects =====================
class ProjectPatch(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=160)
    description: str | None = None
    county: str | None = None
    budget_kes: float | None = Field(default=None, gt=0)
    require_inspector: bool | None = None
    require_receipt: bool | None = None
    staged: bool | None = None
    duration_days: int | None = Field(default=None, ge=1, le=1825)
    status: str | None = Field(default=None, pattern="^(active|archived)$")


@r.patch("/projects/{pid}")
@_guard
def update_project(pid: int, body: ProjectPatch, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = svc.get_project(db, user, pid, ("owner",))
    d = body.model_dump(exclude_none=True)
    if "budget_kes" in d:
        new = minor(d.pop("budget_kes"))
        if new < svc.allocated(db, pid):
            raise svc.Err(422, "Budget cannot be lower than the milestones already planned")
        p.budget_minor = new
    if "duration_days" in d:
        commerce.set_duration(p, d.pop("duration_days"))
    for k, v in d.items():
        setattr(p, k, v)
    svc.audit(db, pid, user.id, "project_updated", fields=sorted(body.model_dump(exclude_none=True)))
    db.commit()
    return {"id": p.id, "name": p.name, "status": p.status}


@r.delete("/projects/{pid}")
@_guard
def delete_project(pid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = svc.get_project(db, user, pid, ("owner",))
    if db.scalar(select(func.count()).select_from(Funding).where(Funding.project_id == pid, Funding.status == "succeeded")) \
            or db.scalar(select(func.count()).select_from(Payout).join(Milestone, Payout.milestone_id == Milestone.id).where(Milestone.project_id == pid)):
        raise svc.Err(409, "Money has moved on this project, so it cannot be deleted. Archive it instead.")
    mids = list(db.scalars(select(Milestone.id).where(Milestone.project_id == pid)))
    if mids:
        db.execute(delete(Evidence).where(Evidence.milestone_id.in_(mids)))
    for tbl in (Milestone, ProjectMember):
        db.execute(delete(tbl).where(tbl.project_id == pid))
    db.execute(delete(Funding).where(Funding.project_id == pid))
    db.execute(update(AuditEvent).where(AuditEvent.project_id == pid).values(project_id=None))
    db.execute(update(Notification).where(Notification.project_id == pid).values(project_id=None))
    name = p.name
    db.delete(p)
    svc.audit(db, None, user.id, "project_deleted", name=name)
    db.commit()
    return {"deleted": True}


@r.get("/admin/projects")
def admin_projects(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    ps = db.scalars(select(Project).order_by(Project.id.desc())).all()
    sums = svc.summaries(db, ps)
    owners = {u.id: u.name for u in db.scalars(select(User).where(User.id.in_({p.owner_id for p in ps})))} if ps else {}
    return [{"id": p.id, "name": p.name, "kind": p.kind, "status": p.status, "owner": owners.get(p.owner_id), "budget_kes": p.budget_minor / 100,
             "funded_kes": sums[p.id]["funded_kes"], "released_kes": sums[p.id]["released_kes"]} for p in ps]


# ===================== milestones & evidence =====================
class MilestonePatch(BaseModel):
    title: str | None = Field(default=None, min_length=2, max_length=200)
    vendor_id: int | None = None
    amount_kes: float | None = Field(default=None, gt=0)


def _editable_ms(db, user, mid) -> tuple[Milestone, Project]:
    m = db.get(Milestone, mid)
    if not m:
        raise svc.Err(404, "Milestone not found")
    p = svc.get_project(db, user, m.project_id, ("owner",))
    if m.status not in ("PLANNED", "SUBMITTED"):
        raise svc.Err(409, f"A milestone that is {m.status} can no longer be changed")
    return m, p


@r.patch("/milestones/{mid}")
@_guard
def update_milestone(mid: int, body: MilestonePatch, user: User = Depends(current_user), db: Session = Depends(get_db)):
    m, p = _editable_ms(db, user, mid)
    d = body.model_dump(exclude_none=True)
    if "vendor_id" in d:
        v = db.get(Vendor, d["vendor_id"])
        if not v or v.status != "verified":
            raise svc.Err(422, "Vendor must exist and be verified")
        m.vendor_id = d["vendor_id"]
    if "amount_kes" in d:
        new = minor(d["amount_kes"])
        if svc.allocated(db, p.id) - m.amount_minor + new > p.budget_minor:
            raise svc.Err(422, "Milestones would exceed project budget")
        m.amount_minor = new
    if "title" in d:
        m.title = d["title"]
    svc.audit(db, p.id, user.id, "milestone_updated", milestone_id=mid, fields=sorted(d))
    db.commit()
    return {"id": m.id, "title": m.title, "amount_kes": m.amount_minor / 100, "vendor_id": m.vendor_id, "status": m.status}


@r.delete("/milestones/{mid}")
@_guard
def delete_milestone(mid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    m, p = _editable_ms(db, user, mid)
    db.execute(delete(Evidence).where(Evidence.milestone_id == mid))
    db.delete(m)
    svc.audit(db, p.id, user.id, "milestone_deleted", milestone_id=mid, title=m.title)
    db.commit()
    return {"deleted": True}


class EvidencePatch(BaseModel):
    note: str | None = None
    kind: str | None = Field(default=None, pattern="^(photo|receipt|delivery_note|voucher)$")
    url: str | None = None

    @field_validator("url")
    @classmethod
    def _url(cls, v):
        return safe_url(v)


def _my_evidence(db, user, eid) -> tuple[Evidence, Milestone]:
    e = db.get(Evidence, eid)
    if not e:
        raise svc.Err(404, "Evidence not found")
    m = db.get(Milestone, e.milestone_id)
    if m.status not in ("PLANNED", "SUBMITTED", "VERIFIED"):
        raise svc.Err(409, "Evidence is locked once the milestone is approved")
    if e.submitted_by != user.id and svc.member_role(db, user, m.project_id) not in ("owner", "admin"):
        raise svc.Err(403, "Only the author or the project owner can change this")
    return e, m


@r.patch("/evidence/{eid}")
@_guard
def update_evidence(eid: int, body: EvidencePatch, user: User = Depends(current_user), db: Session = Depends(get_db)):
    e, m = _my_evidence(db, user, eid)
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(e, k, v)
    svc.audit(db, m.project_id, user.id, "evidence_updated", evidence_id=eid)
    db.commit()
    return {"id": e.id, "kind": e.kind, "note": e.note, "url": e.url}


@r.delete("/evidence/{eid}")
@_guard
def delete_evidence(eid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    e, m = _my_evidence(db, user, eid)
    db.delete(e)
    db.flush()
    if m.status == "SUBMITTED" and not svc.evidence_count(db, m.id):
        m.status = "PLANNED"
    svc.audit(db, m.project_id, user.id, "evidence_deleted", evidence_id=eid)
    db.commit()
    return {"deleted": True}


# ===================== funding: proof, cancel, reject =====================
class ProofIn(BaseModel):
    reference: str = Field(min_length=3, max_length=60)
    proof_url: str | None = None

    @field_validator("proof_url")
    @classmethod
    def _url(cls, v):
        return safe_url(v)


@r.post("/fundings/{fid}/proof")
@_guard
def submit_proof(fid: int, body: ProofIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    f = db.get(Funding, fid)
    if not f or (f.user_id != user.id and user.role != "admin"):
        raise svc.Err(404, "Payment not found")
    if f.status != "pending" or f.method != "bank":
        raise svc.Err(409, "Proof can only be added to a pending bank transfer")
    f.proof_ref, f.proof_url = body.reference.strip(), body.proof_url
    svc.audit(db, f.project_id, user.id, "bank_proof_submitted", funding_id=f.id, reference=f.proof_ref)
    svc.notify(db, svc._admins(db), "admin", "Bank transfer to confirm", f"{svc.kes(f.source_minor)} {f.source_ccy}: sender reference {f.proof_ref}", f.project_id)
    db.commit()
    return {"status": f.status, "proof_ref": f.proof_ref}


@r.post("/fundings/{fid}/cancel")
@_guard
def cancel_funding(fid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    f = db.get(Funding, fid)
    if not f or (f.user_id != user.id and user.role != "admin"):
        raise svc.Err(404, "Payment not found")
    if f.status != "pending":
        raise svc.Err(409, f"A {f.status} payment cannot be cancelled")
    if f.method in ("mpesa_stk", "mpesa_paybill") and f.proof_ref:
        raise svc.Err(409, "Payment already reported; ask support")
    f.status, f.note = "cancelled", "Cancelled by " + ("admin" if user.role == "admin" else "sender")
    svc.audit(db, f.project_id, user.id, "funding_cancelled", funding_id=f.id)
    db.commit()
    return {"status": f.status}


class RejectIn(BaseModel):
    reason: str = Field(min_length=3, max_length=180)


@r.post("/admin/fundings/{fid}/reject")
@_guard
def reject_funding(fid: int, body: RejectIn, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    f = db.get(Funding, fid)
    if not f or f.status != "pending":
        raise svc.Err(409, "Only a pending payment can be rejected")
    f.status, f.note = "failed", body.reason
    svc.audit(db, f.project_id, admin.id, "funding_rejected", funding_id=f.id, reason=body.reason)
    svc.notify(db, [f.user_id], "funding", "Payment not confirmed", body.reason, f.project_id)
    db.commit()
    return {"status": f.status}


# ===================== release everything that is ready =====================
@r.post("/projects/{pid}/release-ready")
@_guard
def release_ready(pid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = svc.get_project(db, user, pid, ("owner",), lock=True)
    released, skipped, payout_ids = [], [], []
    for m in db.scalars(select(Milestone).where(Milestone.project_id == pid).order_by(Milestone.id)):
        if m.status in ("PAID", "PAYOUT_PENDING"):
            continue
        try:
            with db.begin_nested():
                po = svc.approve_milestone(db, user, p, m)
            payout_ids.append(po.id)
            released.append({"id": m.id, "title": m.title, "amount_kes": m.amount_minor / 100})
        except svc.Err as e:
            skipped.append({"id": m.id, "title": m.title, "reason": e.msg})
    db.commit()
    for i in payout_ids:
        svc.dispatch_payout(db, i)
    return {"released": released, "skipped": skipped, "released_kes": sum(x["amount_kes"] for x in released)}


# ===================== orders: vouchers, wholesale goods, school fees =====================
CATEGORY = {"voucher": "Supermarket", "goods": "Wholesale", "school_fees": "School"}


class OrderIn(BaseModel):
    type: str = Field(pattern="^(voucher|goods|school_fees)$")
    vendor_id: int
    amount_kes: float = Field(gt=0)
    recipient_name: str = Field(min_length=2, max_length=100)
    recipient_phone: str | None = Field(default=None, max_length=20)
    items: str | None = Field(default=None, max_length=400)       # goods: what to deliver
    delivery_county: str | None = None
    student_name: str | None = Field(default=None, max_length=100)  # school fees
    admission_no: str | None = Field(default=None, max_length=30)
    term: str | None = Field(default=None, max_length=40)
    note: str | None = Field(default=None, max_length=300)


@r.post("/orders", status_code=201)
@_guard
def create_order(body: OrderIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """An order is a one-milestone project: money sits in escrow until the merchant delivers and the sender releases it."""
    if user.role not in ("diaspora", "admin"):
        raise svc.Err(403, "Only senders can place orders")
    v = db.get(Vendor, body.vendor_id)
    if not v or v.status != "verified" or v.category != CATEGORY[body.type]:
        raise svc.Err(422, f"Pick a verified {CATEGORY[body.type].lower()} merchant")
    if body.type == "school_fees" and not (body.student_name and body.admission_no):
        raise svc.Err(422, "Student name and admission number are required")
    if body.type == "goods" and not body.items:
        raise svc.Err(422, "Describe what should be delivered")
    who = body.recipient_name.strip()
    if body.type == "voucher":
        name, title = f"{v.name} voucher for {who}", f"{v.name} e-voucher, KES {body.amount_kes:,.0f}"
        desc = f"E-voucher for {who}" + (f" ({body.recipient_phone})" if body.recipient_phone else "") + ". The merchant issues the code once paid."
    elif body.type == "goods":
        name, title = f"Goods for {who} from {v.name}", f"Delivery: {body.items[:120]}"
        desc = f"Deliver to {who}" + (f", {body.delivery_county}" if body.delivery_county else "") + (f" ({body.recipient_phone})" if body.recipient_phone else "") + f". Items: {body.items}"
    else:
        term = body.term or "this term"
        name, title = f"School fees: {body.student_name} ({term})", f"{term} fees for {body.student_name}, Adm {body.admission_no}"
        desc = f"Fees for {body.student_name} at {v.name}. Admission no. {body.admission_no}. Paid straight to the school; ask for the receipt."
    if body.note:
        desc += f" Note: {body.note}"
    p = Project(owner_id=user.id, name=name[:160], kind=body.type, county=body.delivery_county or v.county, description=desc,
                budget_minor=minor(body.amount_kes), require_receipt=True, staged=False)
    db.add(p)
    db.flush()
    db.add(ProjectMember(project_id=p.id, user_id=user.id, role="owner"))
    m = svc.create_milestone(db, user, p, title[:200], v.id, minor(body.amount_kes))
    if body.type == "school_fees":
        m.pay_ref = body.admission_no.strip()[:60]   # school Paybill account number = admission number
    svc.audit(db, p.id, user.id, "order_created", type=body.type, vendor_id=v.id)
    db.commit()
    return {"project_id": p.id, "milestone_id": m.id, "amount_kes": body.amount_kes, "vendor": v.name}
