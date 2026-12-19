"""Uploads, URL sanitising, public profiles and analytics."""
import hashlib
import hmac
import re
import time
from collections import defaultdict
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from . import services as svc
from .config import settings
from .db import get_db
from .models import Evidence, Funding, Milestone, Payout, Project, ProjectMember, Upload, User, Vendor
from .security import current_user

r = APIRouter()
MAX_BYTES = 5 * 1024 * 1024
SIGNATURES = [(b"\xff\xd8\xff", "image/jpeg"), (b"\x89PNG\r\n\x1a\n", "image/png"), (b"GIF8", "image/gif"), (b"%PDF-", "application/pdf")]
_FILE = re.compile(r"^/files/(\d{1,12})$")
_CTRL = re.compile(r"[\x00-\x20\x7f<>\"'\\`]")


def sniff(data: bytes) -> str | None:
    for sig, ct in SIGNATURES:
        if data.startswith(sig):
            return ct
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def safe_url(v: str | None) -> str | None:
    """Only absolute https URLs (no credentials, no control characters, real host) or our own /files/<id> links."""
    if v is None:
        return None
    v = v.strip()
    if not v:
        return None
    if _FILE.match(v):
        return v
    if len(v) > 500 or _CTRL.search(v):
        raise ValueError("Link contains characters that are not allowed")
    u = urlsplit(v)
    if u.scheme != "https" or not u.hostname or "." not in u.hostname or u.username or u.password:
        raise ValueError("Use a full https:// link (no logins in the link) or upload the file")
    if u.hostname.replace(".", "").isdigit() or u.hostname in ("localhost",):
        raise ValueError("Links to IP addresses or local hosts are not allowed")
    return v


# ---------------- uploads ----------------
_hits: dict[int, list[float]] = defaultdict(list)


@r.post("/uploads", status_code=201)
async def upload(request: Request, user: User = Depends(current_user), db: Session = Depends(get_db)):
    now = time.monotonic()
    _hits[user.id] = [t for t in _hits[user.id] if now - t < 60]
    if len(_hits[user.id]) >= 20:
        raise svc.Err(429, "Too many uploads. Try again in a minute.")
    _hits[user.id].append(now)
    declared = int(request.headers.get("content-length") or 0)
    if declared > MAX_BYTES:
        raise svc.Err(413, "File is larger than 5 MB")
    data = await request.body()
    if not data or len(data) > MAX_BYTES:
        raise svc.Err(413, "File must be between 1 byte and 5 MB")
    ct = sniff(data)
    if not ct:
        raise svc.Err(415, "Only JPG, PNG, GIF, WebP or PDF files are accepted")
    name = re.sub(r"[^A-Za-z0-9._ -]", "_", (request.headers.get("x-filename") or "file").split("/")[-1].split("\\")[-1])[:100] or "file"
    up = Upload(owner_id=user.id, filename=name, content_type=ct, size=len(data), data=data)
    db.add(up)
    svc.audit(db, None, user.id, "file_uploaded", size=len(data))
    db.commit()
    return {"id": up.id, "url": f"/files/{up.id}", "name": name, "size": up.size, "type": ct}


def _sig(fid: int, uid: int, exp: int) -> str:
    return hmac.new(settings.jwt_secret.encode(), f"{fid}.{uid}.{exp}".encode(), hashlib.sha256).hexdigest()[:32]


def _can_view(db: Session, user: User, up: Upload) -> bool:
    if user.role == "admin" or up.owner_id == user.id:
        return True
    url = f"/files/{up.id}"
    for e in db.scalars(select(Evidence).where(Evidence.url == url)):
        m = db.get(Milestone, e.milestone_id)
        v = db.get(Vendor, m.vendor_id)
        if (v and v.user_id == user.id) or svc.member_role(db, user, m.project_id):
            return True
    for f in db.scalars(select(Funding).where(Funding.proof_url == url)):
        if f.user_id == user.id or svc.member_role(db, user, f.project_id):
            return True
    return False


@r.get("/files/{fid}/link")
def file_link(fid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    up = db.get(Upload, fid)
    if not up or not _can_view(db, user, up):
        raise svc.Err(404, "File not found")
    exp = int(time.time()) + 300
    return {"url": f"/files/{fid}?u={user.id}&e={exp}&s={_sig(fid, user.id, exp)}"}


@r.get("/files/{fid}")
def file_get(fid: int, u: int = Query(...), e: int = Query(...), s: str = Query(...), db: Session = Depends(get_db)):
    if e < time.time() or not hmac.compare_digest(s, _sig(fid, u, e)):
        raise svc.Err(403, "This link has expired")
    up = db.get(Upload, fid)
    if not up:
        raise svc.Err(404, "File not found")
    return Response(up.data, media_type=up.content_type, headers={
        "Content-Disposition": f'inline; filename="{up.filename}"', "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'; img-src 'self' data:; style-src 'unsafe-inline'; sandbox", "Cache-Control": "private, no-store"})


@r.delete("/files/{fid}")
def file_delete(fid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    up = db.get(Upload, fid)
    if not up or (up.owner_id != user.id and user.role != "admin"):
        raise svc.Err(404, "File not found")
    url = f"/files/{fid}"
    if db.scalar(select(Evidence.id).where(Evidence.url == url)) or db.scalar(select(Funding.id).where(Funding.proof_url == url)):
        raise svc.Err(409, "This file is attached to a record. Remove it there first.")
    from .kyc import is_locked
    if is_locked(db, fid):
        raise svc.Err(409, "This file is part of an identity check and cannot be deleted.")
    from .kyc import KycSubmission
    # a rejected submission only holds these files by foreign key (Postgres enforces it): drop that row so the photos really go
    db.execute(delete(KycSubmission).where(KycSubmission.status == "rejected", (KycSubmission.front_upload_id == fid) | (KycSubmission.back_upload_id == fid) | (KycSubmission.selfie_upload_id == fid)))
    db.delete(up)
    db.commit()
    return {"deleted": True}


# ---------------- profiles ----------------
@r.get("/profiles/vendor/{vid}")
def vendor_profile(vid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    v = db.get(Vendor, vid)
    if not v or (v.status != "verified" and user.role != "admin" and v.user_id != user.id):
        raise svc.Err(404, "Vendor not found")
    paid = db.scalars(select(Milestone).where(Milestone.vendor_id == vid, Milestone.status == "PAID").order_by(Milestone.id.desc())).all()
    active = db.scalar(select(func.count(Milestone.id)).where(Milestone.vendor_id == vid, Milestone.status.notin_(["PAID"]))) or 0
    own = user.role == "admin" or v.user_id == user.id
    out = {"id": v.id, "name": v.name, "category": v.category, "county": v.county, "status": v.status, "payout_type": v.payout_type,
           "completed_jobs": len(paid), "active_jobs": active, "total_paid_kes": sum(m.amount_minor for m in paid) / 100,
           "recent": [{"title": m.title, "amount_kes": m.amount_minor / 100} for m in paid[:5]]}
    if own:
        out.update(payout_account=v.payout_account, payout_reference=v.payout_reference, kra_pin=v.kra_pin, user_id=v.user_id)
    return out


@r.get("/profiles/user/{uid}")
def user_profile(uid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    u = db.get(User, uid)
    if not u:
        raise svc.Err(404, "Person not found")
    mine = {pm.project_id for pm in db.scalars(select(ProjectMember).where(ProjectMember.user_id == user.id))}
    shared = [pm.project_id for pm in db.scalars(select(ProjectMember).where(ProjectMember.user_id == uid)) if pm.project_id in mine]
    if user.role != "admin" and user.id != uid and not shared:
        raise svc.Err(404, "Person not found")
    out = {"id": u.id, "name": u.name, "role": u.role, "country": u.country, "kyc_status": u.kyc_status, "joined": u.created_at.isoformat() + "Z"}
    if user.role == "admin" or user.id == uid:
        out.update(email=u.email, phone=u.phone, disabled=u.disabled)
        ids = [pm.project_id for pm in db.scalars(select(ProjectMember).where(ProjectMember.user_id == uid))]
        out["projects"] = [{"id": p.id, "name": p.name, "kind": p.kind, "status": p.status} for p in db.scalars(select(Project).where(Project.id.in_(ids or [0])))]
    else:
        out["shared_projects"] = [p.name for p in db.scalars(select(Project).where(Project.id.in_(shared)))]
    return out


# ---------------- analytics ----------------
def _series(rows, days=14):
    from datetime import datetime, timedelta
    today = datetime.utcnow().date()
    keys = [(today - timedelta(days=i)) for i in range(days - 1, -1, -1)]
    agg = defaultdict(float)
    for d, amt in rows:
        agg[d.date()] += amt / 100
    return [k.strftime("%d %b") for k in keys], [round(agg[k], 2) for k in keys]


@r.get("/analytics")
def analytics(user: User = Depends(current_user), db: Session = Depends(get_db)):
    charts = []

    def bar(title, labels, values, unit="KES", kind="bar"):
        charts.append({"title": title, "labels": labels, "values": values, "unit": unit, "type": kind})

    if user.role == "admin":
        fs = db.scalars(select(Funding).where(Funding.status == "succeeded")).all()
        lab, val = _series([(f.created_at, f.gross_kes) for f in fs])
        bar("Money received, last 14 days", lab, val, kind="line")
        by = defaultdict(float)
        for f in fs:
            by[f.method or "card"] += f.gross_kes / 100
        bar("Received by payment method", list(by), [round(x, 2) for x in by.values()])
        po = defaultdict(float)
        for p in db.scalars(select(Payout)):
            po[p.status] += p.amount_minor / 100
        bar("Payouts by status", list(po), [round(x, 2) for x in po.values()])
        kinds = defaultdict(int)
        for p in db.scalars(select(Project)):
            kinds[p.kind] += 1
        bar("Projects by kind", list(kinds), list(kinds.values()), unit="projects")
        roles = defaultdict(int)
        for u in db.scalars(select(User)):
            roles[u.role] += 1
        bar("People by role", list(roles), list(roles.values()), unit="people")
        top = db.execute(select(Vendor.name, func.sum(Milestone.amount_minor)).join(Milestone, Milestone.vendor_id == Vendor.id).where(Milestone.status == "PAID").group_by(Vendor.name).order_by(func.sum(Milestone.amount_minor).desc()).limit(6)).all()
        bar("Top vendors by amount paid", [t[0][:22] for t in top], [t[1] / 100 for t in top])
    elif user.role == "vendor":
        vids = [v.id for v in db.scalars(select(Vendor).where(Vendor.user_id == user.id))]
        ms = db.scalars(select(Milestone).where(Milestone.vendor_id.in_(vids or [0]))).all()
        st_ = defaultdict(float)
        for m in ms:
            st_[m.status] += m.amount_minor / 100
        bar("Your jobs by status", list(st_), [round(x, 2) for x in st_.values()])
        pays = db.scalars(select(Payout).where(Payout.milestone_id.in_([m.id for m in ms] or [0]), Payout.status == "succeeded")).all()
        lab, val = _series([(p.created_at, p.amount_minor) for p in pays], 30)
        bar("Paid to you, last 30 days", lab, val, kind="line")
    else:
        ids = [pm.project_id for pm in db.scalars(select(ProjectMember).where(ProjectMember.user_id == user.id))]
        ps = db.scalars(select(Project).where(Project.id.in_(ids or [0]))).all()
        sm = svc.summaries(db, ps)
        sums = [(p, sm[p.id]) for p in ps]
        if sums:
            bar("Funded vs released per project", [p.name[:20] for p, _ in sums], [s["funded_kes"] for _, s in sums])
            bar("Released to vendors", [p.name[:20] for p, _ in sums], [s["released_kes"] for _, s in sums])
            bar("Progress (% of budget paid out)", [p.name[:20] for p, _ in sums], [round(s["progress_pct"], 1) for _, s in sums], unit="%")
        fs = db.scalars(select(Funding).where(Funding.project_id.in_(ids or [0]), Funding.status == "succeeded")).all()
        if fs:
            lab, val = _series([(f.created_at, f.gross_kes) for f in fs], 30)
            bar("Money sent, last 30 days", lab, val, kind="line")
    return {"charts": charts}
