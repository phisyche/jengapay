"""Admin console, vendor/inspector dashboards, notifications, live event stream."""
import asyncio, json
from datetime import timedelta
from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from . import ledger
from . import services as svc
from .config import settings
from .db import SessionLocal, get_db
from .models import (AuditEvent, Evidence, Funding, LedgerEntry, Milestone, Notification, Payout, Project, ProjectMember, User, Vendor, utcnow)
from .realtime import hub
from .security import current_user, make_sse_ticket, read_sse_ticket, require_admin

r = APIRouter()


def _ms_row(db, m: Milestone):
    p, v = db.get(Project, m.project_id), db.get(Vendor, m.vendor_id)
    return {"id": m.id, "title": m.title, "status": m.status, "amount_kes": m.amount_minor / 100, "project_id": p.id,
            "project": p.name, "county": p.county, "vendor": v.name, "evidence_count": svc.evidence_count(db, m.id)}


# ---------- live stream ----------
@r.post("/events/ticket")
def sse_ticket(user: User = Depends(current_user)):
    return {"ticket": make_sse_ticket(user)}


@r.get("/events")
async def events(request: Request, ticket: str = Query(...)):
    uid = read_sse_ticket(ticket)
    with SessionLocal() as db:
        u = db.get(User, uid)
        if not u:
            raise HTTPException(401, "Unknown user")
        is_admin = u.role == "admin"
    sid, q = hub.subscribe(uid, is_admin)

    async def gen():
        try:
            yield "retry: 3000\n\n"
            yield f"data: {json.dumps({'type': 'hello', 'user_id': uid})}\n\n"
            while True:
                try:
                    ev = await asyncio.wait_for(q.get(), 15)
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
                    continue
                yield f"data: {json.dumps(ev, default=str)}\n\n"
        finally:
            hub.unsubscribe(sid)

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"})


# ---------- notifications ----------
@r.get("/notifications")
def notifications(user: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(Notification).where(Notification.user_id == user.id).order_by(Notification.id.desc()).limit(50)).all()
    unread = db.scalar(select(func.count()).select_from(Notification).where(Notification.user_id == user.id, Notification.read == False)) or 0  # noqa: E712
    return {"unread": unread, "items": [{"id": n.id, "kind": n.kind, "title": n.title, "body": n.body, "project_id": n.project_id,
                                         "read": n.read, "at": n.created_at.isoformat() + "Z"} for n in rows]}


@r.post("/notifications/read")
def mark_read(user: User = Depends(current_user), db: Session = Depends(get_db)):
    for n in db.scalars(select(Notification).where(Notification.user_id == user.id, Notification.read == False)):  # noqa: E712
        n.read = True
    db.commit()
    return {"ok": True}


# ---------- project extras ----------
@r.get("/projects/{pid}/fundings")
def project_fundings(pid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    svc.get_project(db, user, pid)
    rows = db.scalars(select(Funding).where(Funding.project_id == pid).order_by(Funding.id.desc()))
    return [{"id": f.id, "status": f.status, "currency": f.source_ccy, "send_amount": f.source_minor / 100, "net_kes": f.net_kes / 100,
             "fee_kes": f.fee_kes / 100, "at": f.created_at.isoformat() + "Z", "provider_ref": f.provider_ref,
             "method": f.method, "receipt": f.receipt, "phone": f.payer_phone, "note": f.note,
             "checkout_url": f.checkout_url if f.status == "pending" else None} for f in rows]


@r.get("/projects/{pid}/members")
def project_members(pid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    svc.get_project(db, user, pid)
    rows = db.execute(select(ProjectMember.role, User).join(User, User.id == ProjectMember.user_id).where(ProjectMember.project_id == pid))
    return [{"user_id": u.id, "name": u.name, "role": role} for role, u in rows]


@r.get("/milestones/{mid}")
def milestone_detail(mid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    m = db.get(Milestone, mid)
    if not m:
        raise HTTPException(404, "Milestone not found")
    v = db.get(Vendor, m.vendor_id)
    if not (v.user_id == user.id):
        svc.get_project(db, user, m.project_id)
    ev = db.scalars(select(Evidence).where(Evidence.milestone_id == mid).order_by(Evidence.id))
    po = db.scalars(select(Payout).where(Payout.milestone_id == mid).order_by(Payout.id.desc())).first()
    return {**_ms_row(db, m), "verified": m.verified_by is not None, "payout": po and {"status": po.status, "provider_ref": po.provider_ref, "failure_reason": po.failure_reason},
            "evidence": [{"id": e.id, "url": e.url, "kind": e.kind, "note": e.note, "lat": e.lat, "lon": e.lon, "at": e.created_at.isoformat() + "Z",
                          "by": db.get(User, e.submitted_by).name} for e in ev]}


@r.post("/projects/{pid}/viewers", status_code=201)
def add_viewer(pid: int, body: dict, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = svc.get_project(db, user, pid, ("owner",))
    email = str(body.get("email", "")).lower()
    other = db.scalar(select(User).where(User.email == email))
    if not other:
        raise HTTPException(404, "No account with that email. Ask them to sign up as Family first.")
    if db.scalar(select(ProjectMember).where(ProjectMember.project_id == pid, ProjectMember.user_id == other.id)):
        raise HTTPException(409, "Already on this project")
    db.add(ProjectMember(project_id=pid, user_id=other.id, role="viewer"))
    svc.audit(db, pid, user.id, "viewer_added", user_id=other.id)
    svc.notify(db, [other.id], "project", "You were added to a project", f"{user.name} shared {p.name} with you.", pid)
    db.commit()
    return {"ok": True}


# ---------- vendor / inspector dashboards ----------
@r.get("/vendor/dashboard")
def vendor_dashboard(user: User = Depends(current_user), db: Session = Depends(get_db)):
    if user.role != "vendor":
        raise HTTPException(403, "Vendors only")
    vs = db.scalars(select(Vendor).where(Vendor.user_id == user.id)).all()
    ids = [v.id for v in vs]
    ms = db.scalars(select(Milestone).where(Milestone.vendor_id.in_(ids)).order_by(Milestone.id.desc())).all() if ids else []
    paid = sum(m.amount_minor for m in ms if m.status == "PAID")
    due = sum(m.amount_minor for m in ms if m.status in ("PLANNED", "SUBMITTED", "VERIFIED", "PAYOUT_PENDING", "PAYOUT_FAILED"))
    return {"profiles": [{"id": v.id, "name": v.name, "status": v.status, "payout_type": v.payout_type, "payout_account": v.payout_account,
                          "category": v.category} for v in vs],
            "paid_kes": paid / 100, "upcoming_kes": due / 100, "jobs": [_ms_row(db, m) for m in ms]}


@r.get("/inspector/queue")
def inspector_queue(user: User = Depends(current_user), db: Session = Depends(get_db)):
    if user.role != "inspector":
        raise HTTPException(403, "Inspectors only")
    pids = list(db.scalars(select(ProjectMember.project_id).where(ProjectMember.user_id == user.id, ProjectMember.role == "inspector")))
    ms = db.scalars(select(Milestone).where(Milestone.project_id.in_(pids)).order_by(Milestone.id.desc())).all() if pids else []
    rows = [_ms_row(db, m) for m in ms]
    return {"to_verify": [x for x in rows if x["status"] == "SUBMITTED"], "other": [x for x in rows if x["status"] != "SUBMITTED"]}


# ---------- admin console ----------
@r.get("/admin/stats")
def admin_stats(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    def one(q):
        return db.scalar(q) or 0
    roles = dict(db.execute(select(User.role, func.count()).group_by(User.role)).all())
    escrow_total = one(select(func.sum(LedgerEntry.amount_minor)).where(LedgerEntry.account.like("escrow:%")))
    series = {}
    since = utcnow() - timedelta(days=13)
    for f in db.scalars(select(Funding).where(Funding.status == "succeeded", Funding.created_at >= since)):
        d = f.created_at.date().isoformat()
        series[d] = series.get(d, 0) + f.gross_kes
    days = [(utcnow() - timedelta(days=i)).date().isoformat() for i in range(13, -1, -1)]
    return {
        "users": roles, "live_connections": hub.count(),
        "projects": one(select(func.count()).select_from(Project)),
        "funded_gross_kes": one(select(func.sum(Funding.gross_kes)).where(Funding.status == "succeeded")) / 100,
        "fees_kes": ledger.balance(db, "revenue:fees") / 100,
        "escrow_kes": escrow_total / 100,
        "paid_out_kes": ledger.balance(db, "clearing:payout_settled") / 100,
        "in_flight_kes": ledger.balance(db, "clearing:payout_pending") / 100,
        "pending_payouts": one(select(func.count()).select_from(Payout).where(Payout.status == "pending")),
        "failed_payouts": one(select(func.count()).select_from(Payout).where(Payout.status == "failed")),
        "pending_vendors": one(select(func.count()).select_from(Vendor).where(Vendor.status == "pending")),
        "unverified_senders": one(select(func.count()).select_from(User).where(User.role == "diaspora", User.kyc_status != "verified")),
        "funding_series": [{"day": d, "kes": series.get(d, 0) / 100} for d in days],
        "reconcile": svc.reconcile(db),
    }


@r.get("/admin/users")
def admin_users(role: str | None = None, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    q = select(User).order_by(User.id)
    if role:
        q = q.where(User.role == role)
    return [{"id": u.id, "name": u.name, "email": u.email, "role": u.role, "country": u.country, "kyc_status": u.kyc_status, "phone": u.phone, "disabled": u.disabled,
             "locked": bool(u.locked_until and u.locked_until > utcnow()), "totp_enabled": bool(u.totp_enabled), "joined": u.created_at.isoformat() + "Z"} for u in db.scalars(q)]


@r.get("/admin/vendors")
def admin_vendors(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    return [{"id": v.id, "name": v.name, "category": v.category, "county": v.county, "payout_type": v.payout_type,
             "payout_account": v.payout_account, "payout_reference": v.payout_reference, "kra_pin": v.kra_pin, "status": v.status, "partner_slug": v.partner_slug, "commission_bps": v.commission_bps} for v in db.scalars(select(Vendor).order_by(Vendor.status.desc(), Vendor.id))]


@r.post("/admin/vendors/{vendor_id}/suspend")
def suspend_vendor(vendor_id: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    v = db.get(Vendor, vendor_id)
    if not v:
        raise HTTPException(404, "Vendor not found")
    v.status = "suspended"
    svc.audit(db, None, admin.id, "vendor_suspended", vendor_id=v.id)
    db.commit()
    return {"id": v.id, "status": v.status}


@r.get("/admin/payouts")
def admin_payouts(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    out = []
    for po in db.scalars(select(Payout).order_by(Payout.id.desc()).limit(100)):
        m = db.get(Milestone, po.milestone_id)
        out.append({"id": po.id, "status": po.status, "amount_kes": po.amount_minor / 100, "milestone": m.title, "project_id": m.project_id,
                    "vendor": db.get(Vendor, po.vendor_id).name, "provider_ref": po.provider_ref, "reason": po.failure_reason,
                    "at": po.created_at.isoformat() + "Z"})
    return out


@r.get("/admin/fundings")
def admin_fundings(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    out = []
    for f in db.scalars(select(Funding).order_by(Funding.id.desc()).limit(100)):
        out.append({"id": f.id, "status": f.status, "project_id": f.project_id, "sender": db.get(User, f.user_id).name,
                    "currency": f.source_ccy, "send_amount": f.source_minor / 100, "gross_kes": f.gross_kes / 100,
                    "fee_kes": f.fee_kes / 100, "net_kes": f.net_kes / 100, "at": f.created_at.isoformat() + "Z",
                    "method": f.method, "receipt": f.receipt, "provider_ref": f.provider_ref, "note": f.note,
                    "proof_ref": f.proof_ref, "proof_url": f.proof_url})
    return out


@r.get("/admin/audit")
def admin_audit(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    out = []
    for e in db.scalars(select(AuditEvent).order_by(AuditEvent.id.desc()).limit(150)):
        a = db.get(User, e.actor_id).name if e.actor_id else "system"
        out.append({"id": e.id, "at": e.created_at.isoformat() + "Z", "actor": a, "action": e.action, "project_id": e.project_id,
                    "detail": json.loads(e.detail or "{}")})
    return out


@r.get("/admin/ledger")
def admin_ledger(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    rows = db.execute(select(LedgerEntry.account, func.sum(LedgerEntry.amount_minor), func.count()).group_by(LedgerEntry.account).order_by(LedgerEntry.account)).all()
    return {"accounts": [{"account": a, "balance_kes": (b or 0) / 100, "entries": n} for a, b, n in rows], "total_kes": ledger.total(db) / 100}


@r.post("/admin/payouts/{payout_id}/settle")
def admin_settle(payout_id: int, ok: bool = Query(True), admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    """Manual settlement for a payout the provider never confirmed (after checking the M-Pesa statement)."""
    po = db.get(Payout, payout_id)
    if not po:
        raise HTTPException(404, "Payout not found")
    if po.status != "pending":
        raise HTTPException(409, f"Payout already {po.status}")
    svc.settle_payout(db, po, ok, po.provider_ref, None if ok else "Manually failed by admin")
    svc.audit(db, None, admin.id, "payout_manual_settle", payout_id=po.id, ok=ok)
    db.commit()
    return {"status": po.status}


# ---------- demo ----------
@r.get("/demo/accounts")
def demo_accounts(db: Session = Depends(get_db)):
    if not settings.demo:
        raise HTTPException(404)
    rows = db.scalars(select(User).where(User.email.like("%@demo.jengapay")).order_by(User.id))
    return {"password": settings.demo_password, "accounts": [{"email": u.email, "name": u.name, "role": u.role} for u in rows]}
