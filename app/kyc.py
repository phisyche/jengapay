"""Identity verification (KYC): sender submits ID photos + selfie, an admin reviews them.

Stored: only the uploaded files (via /uploads) and a status. We never store ID numbers or dates of birth.
Files are only reachable through the existing 5-minute signed links (/files/{id}/link); admins and the owner may open them.
"""
import logging
from datetime import datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import DateTime, ForeignKey, Integer, String, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from . import services as svc
from .config import settings
from .db import Base, get_db
from .models import Upload, User, utcnow
from .security import current_user, require_admin

log = logging.getLogger("jengapay.kyc")
r = APIRouter()
DOC_TYPES = ("national_id", "passport", "alien_id")
LOCKING = ("pending", "approved")  # attached files cannot be deleted in these states


class KycSubmission(Base):
    __tablename__ = "kyc_submissions"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    doc_type: Mapped[str] = mapped_column(String(20))  # national_id|passport|alien_id
    front_upload_id: Mapped[int] = mapped_column(ForeignKey("uploads.id"))
    back_upload_id: Mapped[int | None] = mapped_column(ForeignKey("uploads.id"), nullable=True)
    selfie_upload_id: Mapped[int] = mapped_column(ForeignKey("uploads.id"))
    status: Mapped[str] = mapped_column(String(10), default="pending", index=True)  # pending|approved|rejected
    reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    reviewer_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


def upload_ids(s: KycSubmission) -> list[int]:
    return [i for i in (s.front_upload_id, s.back_upload_id, s.selfie_upload_id) if i]


def is_locked(db: Session, upload_id: int) -> bool:
    """True when the upload is attached to a pending or approved KYC submission."""
    return db.scalar(select(KycSubmission.id).where(
        KycSubmission.status.in_(LOCKING),
        (KycSubmission.front_upload_id == upload_id) | (KycSubmission.back_upload_id == upload_id) | (KycSubmission.selfie_upload_id == upload_id))) is not None


# ---------------- verifier interface ----------------
class Verifier:
    """Interface for an identity-verification backend: `check(submission) -> dict`.

    The dict has at least {"provider": str, "decision": "manual" | "approved" | "rejected", "detail": str}.
    A real vendor (e.g. Smile ID, Onfido, Sumsub) would be a subclass here: read the images from the Upload rows,
    call the vendor's API (document check + selfie liveness/face match) AFTER the DB commit, and either return a
    decision or accept the vendor's webhook and call the same approve/reject helpers the admin routes use.
    Select it with env KYC_PROVIDER (default "manual"). No vendor is implemented or tested here.
    """
    name = "base"

    def check(self, submission: KycSubmission) -> dict:
        raise NotImplementedError


class ManualReview(Verifier):
    """Default: no automated check; the submission waits in the admin review queue."""
    name = "manual"

    def check(self, submission: KycSubmission) -> dict:
        return {"provider": self.name, "decision": "manual", "detail": "queued for admin review"}


PROVIDERS: dict[str, type[Verifier]] = {"manual": ManualReview}


def get_verifier() -> Verifier:
    import os
    name = (os.getenv("KYC_PROVIDER") or "manual").strip().lower()
    if name not in PROVIDERS:
        log.warning("KYC_PROVIDER=%r is not implemented; using manual review", name)
        name = "manual"
    return PROVIDERS[name]()


# ---------------- sender ----------------
class KycIn(BaseModel):
    doc_type: str = Field(pattern="^(national_id|passport|alien_id)$")
    front_upload_id: int = Field(gt=0)
    back_upload_id: int | None = Field(default=None, gt=0)
    selfie_upload_id: int = Field(gt=0)


def sub_out(s: KycSubmission) -> dict:
    return {"id": s.id, "doc_type": s.doc_type, "status": s.status, "reason": s.reason, "created_at": s.created_at.isoformat() + "Z",
            "decided_at": s.decided_at.isoformat() + "Z" if s.decided_at else None}


@r.post("/kyc", status_code=201)
def submit(body: KycIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if user.role != "diaspora":
        raise svc.Err(403, "Only senders need to verify their identity")
    if user.kyc_status == "verified":
        raise svc.Err(409, "Your identity is already verified")
    if db.scalar(select(KycSubmission.id).where(KycSubmission.user_id == user.id, KycSubmission.status.in_(LOCKING))):
        raise svc.Err(409, "You already have a verification waiting for review")
    ids = [i for i in (body.front_upload_id, body.back_upload_id, body.selfie_upload_id) if i]
    if len(set(ids)) != len(ids):
        raise svc.Err(422, "Use a different file for each photo")
    ups = {u.id: u for u in db.scalars(select(Upload).where(Upload.id.in_(ids)))}
    if len(ups) != len(ids) or any(u.owner_id != user.id for u in ups.values()):
        raise svc.Err(404, "File not found")
    if not ups[body.selfie_upload_id].content_type.startswith("image/"):
        raise svc.Err(422, "The selfie must be a photo (JPG, PNG or WebP), not a PDF")
    s = KycSubmission(user_id=user.id, doc_type=body.doc_type, front_upload_id=body.front_upload_id,
                      back_upload_id=body.back_upload_id, selfie_upload_id=body.selfie_upload_id)
    db.add(s)
    db.flush()
    res = get_verifier().check(s)
    user.kyc_status = "pending"
    svc.audit(db, None, user.id, "kyc_submitted", submission_id=s.id, doc_type=s.doc_type, provider=res.get("provider"), decision=res.get("decision"))
    db.commit()
    return sub_out(s)


@r.get("/kyc/me")
def mine(user: User = Depends(current_user), db: Session = Depends(get_db)):
    s = db.scalar(select(KycSubmission).where(KycSubmission.user_id == user.id).order_by(KycSubmission.id.desc()))
    return {"kyc_status": user.kyc_status, "status": s.status if s else None, "reason": s.reason if s else None, "submission": sub_out(s) if s else None}


# ---------------- admin ----------------
class RejectIn(BaseModel):
    reason: str = Field(min_length=5, max_length=200)


@r.get("/admin/kyc")
def queue(status: str = Query("pending", pattern="^(pending|approved|rejected|all)$"), admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    q = select(KycSubmission, User).join(User, User.id == KycSubmission.user_id).order_by(KycSubmission.id)
    if status != "all":
        q = q.where(KycSubmission.status == status)
    return [{**sub_out(s), "user_id": u.id, "name": u.name, "email": u.email, "country": u.country,
             "front_upload_id": s.front_upload_id, "back_upload_id": s.back_upload_id, "selfie_upload_id": s.selfie_upload_id}
            for s, u in db.execute(q.limit(200)).all()]


def _pending(db: Session, sid: int) -> tuple[KycSubmission, User]:
    s = db.get(KycSubmission, sid)
    if not s:
        raise svc.Err(404, "Submission not found")
    if s.status != "pending":
        raise svc.Err(409, f"Already {s.status}")
    return s, db.get(User, s.user_id)


@r.post("/admin/kyc/{sid}/approve")
def approve(sid: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    s, u = _pending(db, sid)
    s.status, s.reviewer_id, s.decided_at, s.reason = "approved", admin.id, utcnow(), None
    u.kyc_status = "verified"
    svc.audit(db, None, admin.id, "kyc_approved", submission_id=s.id, user_id=u.id)
    svc.notify(db, [u.id], "kyc", "Identity verified", "Your sending limits have been raised.")
    db.commit()
    return sub_out(s)


@r.post("/admin/kyc/{sid}/reject")
def reject(sid: int, body: RejectIn, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    s, u = _pending(db, sid)
    reason = body.reason.strip()
    if len(reason) < 5:
        raise svc.Err(422, "Give a reason of at least 5 characters")
    s.status, s.reviewer_id, s.decided_at, s.reason = "rejected", admin.id, utcnow(), reason
    u.kyc_status = "unverified"
    svc.audit(db, None, admin.id, "kyc_rejected", submission_id=s.id, user_id=u.id, reason=reason)
    svc.notify(db, [u.id], "kyc", "Identity check not approved", f"{reason} You can submit new photos from your profile.")
    db.commit()
    return sub_out(s)
