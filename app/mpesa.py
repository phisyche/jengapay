"""M-Pesa callbacks and the admin tools around them.

Daraja does not sign its callbacks, so the URLs carry a secret path token (MPESA_CALLBACK_TOKEN), can be
limited to Safaricom's source IPs (MPESA_ALLOWED_IPS), and STK results are re-checked with an STK Query
before any money is credited.  Safaricom retries until it gets HTTP 200, so every handler is idempotent
and always answers ACK once the request is authentic.
Note: Safaricom rejects registered URLs that contain words like "mpesa" or "query", so these paths avoid them.
"""
import secrets
from decimal import Decimal, InvalidOperation
from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session
from . import services as svc
from .config import settings
from .db import get_db
from .models import Funding, Payout, Project, UnmatchedPayment, User
from .providers import collections
from .security import require_admin

r = APIRouter()
ACK = {"ResultCode": 0, "ResultDesc": "Accepted"}


def _guard(token: str, request: Request):
    if not secrets.compare_digest(token, settings.mpesa_callback_token):
        raise HTTPException(404)
    if settings.mpesa_allowed_ips and (request.client.host if request.client else "") not in settings.mpesa_allowed_ips:
        raise HTTPException(403, "Source not allowed")


async def _json(request: Request) -> dict:
    try:
        d = await request.json()
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _minor(v) -> int:
    try:
        return int((Decimal(str(v)) * 100).to_integral_value())
    except (InvalidOperation, ValueError):
        return 0


@r.post("/webhooks/pay/{token}/stk")
async def stk_callback(token: str, request: Request, db: Session = Depends(get_db)):
    _guard(token, request)
    cb = (await _json(request)).get("Body", {}).get("stkCallback", {})
    cid = cb.get("CheckoutRequestID")
    f = db.scalar(select(Funding).where(Funding.provider_ref == cid, Funding.method == "mpesa_stk")) if cid else None
    if not f:
        svc.audit(db, None, None, "stk_unknown_reference", checkout_id=cid)
        db.commit()
        return ACK
    if f.status != "pending":
        return ACK
    if str(cb.get("ResultCode")) != "0":
        svc.confirm_funding(db, cid, False, None, None, note=cb.get("ResultDesc") or "Payment was not completed")
        db.commit()
        return ACK
    meta = {i.get("Name"): i.get("Value") for i in cb.get("CallbackMetadata", {}).get("Item", [])}
    receipt, amount, phone = str(meta.get("MpesaReceiptNumber") or ""), _minor(meta.get("Amount")), str(meta.get("PhoneNumber") or "")
    if not receipt:
        svc.audit(db, f.project_id, None, "stk_missing_receipt", funding_id=f.id)
        db.commit()
        return ACK
    try:  # never trust an unsigned callback on its own: confirm with Safaricom
        verified = str(collections().stk_query(cid).get("ResultCode")) == "0"
    except Exception:
        verified = False
    if not verified:
        svc.audit(db, f.project_id, None, "stk_unverified", funding_id=f.id, receipt=receipt)
        db.commit()
        return ACK  # stays pending; admin can re-check
    try:
        svc.confirm_funding(db, cid, True, amount, "KES", receipt=receipt, phone=phone)
    except svc.Err as e:  # real money arrived but does not match: hold it in suspense, fail the funding
        f.status, f.note = "failed", "Amount mismatch; held for review"
        svc.park_unmatched(db, receipt, amount, phone, f"JP{f.id}", e.msg)
    db.commit()
    return ACK


@r.post("/webhooks/pay/{token}/c2b/validation")
async def c2b_validation(token: str, request: Request, db: Session = Depends(get_db)):
    _guard(token, request)
    ref = str((await _json(request)).get("BillRefNumber") or "").strip().upper().replace(" ", "")
    f = db.scalar(select(Funding).where(Funding.provider_ref == ref, Funding.method == "mpesa_paybill")) if ref else None
    if not f or f.status != "pending":
        return {"ResultCode": "C2B00012", "ResultDesc": "Rejected"}  # invalid account number
    return ACK


@r.post("/webhooks/pay/{token}/c2b/confirmation")
async def c2b_confirmation(token: str, request: Request, db: Session = Depends(get_db)):
    _guard(token, request)
    d = await _json(request)
    receipt = str(d.get("TransID") or "")
    if receipt:
        svc.record_c2b(db, receipt, _minor(d.get("TransAmount")), d.get("MSISDN"), d.get("BillRefNumber"))
        db.commit()
    return ACK


@r.post("/webhooks/daraja/{token}/result")
async def daraja_result(token: str, request: Request, db: Session = Depends(get_db)):
    _guard(token, request)
    res = (await _json(request)).get("Result", {})
    cid = res.get("ConversationID")
    po = db.scalar(select(Payout).where(Payout.provider_ref == cid)) if cid else None
    if not po:
        svc.audit(db, None, None, "daraja_unknown_conversation", conversation_id=cid)
    else:
        ok = str(res.get("ResultCode")) == "0"
        svc.settle_payout(db, po, ok, cid, None if ok else (res.get("ResultDesc") or "Rejected by M-Pesa")[:200])
    db.commit()
    return ACK


@r.post("/webhooks/daraja/{token}/timeout")
async def daraja_timeout(token: str, request: Request, db: Session = Depends(get_db)):
    _guard(token, request)
    svc.audit(db, None, None, "daraja_timeout", body=str(await _json(request))[:300])
    db.commit()  # payout stays pending; reconcile flags it after an hour
    return ACK


# ---------- admin ----------
def _up(u: UnmatchedPayment):
    return {"id": u.id, "receipt": u.receipt, "amount_kes": u.amount_minor / 100, "msisdn": u.msisdn, "bill_ref": u.bill_ref,
            "reason": u.reason, "status": u.status, "funding_id": u.funding_id, "at": u.created_at.isoformat() + "Z"}


@r.get("/admin/unmatched")
def unmatched_list(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    return [_up(u) for u in db.scalars(select(UnmatchedPayment).order_by(UnmatchedPayment.id.desc()).limit(100))]


@r.post("/admin/unmatched/{uid}/allocate")
def unmatched_allocate(uid: int, body: dict, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    up = db.get(UnmatchedPayment, uid)
    if not up:
        raise HTTPException(404)
    svc.allocate_unmatched(db, admin, up, int(body.get("project_id") or 0))
    db.commit()
    return _up(up)


@r.post("/admin/unmatched/{uid}/refund")
def unmatched_refund(uid: int, body: dict, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    up = db.get(UnmatchedPayment, uid)
    if not up:
        raise HTTPException(404)
    ref = str(body.get("reference") or "").strip()
    if len(ref) < 3:
        raise HTTPException(422, "Enter the reversal or transfer reference")
    svc.refund_unmatched(db, admin, up, ref)
    db.commit()
    return _up(up)


@r.post("/admin/fundings/{fid}/mark-received")
def bank_received(fid: int, body: dict, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    f = db.get(Funding, fid)
    if not f:
        raise HTTPException(404)
    svc.mark_bank_received(db, admin, f, (body.get("bank_ref") or "").strip() or None)
    db.commit()
    return {"status": f.status}


@r.post("/admin/fundings/{fid}/recheck")
def stk_recheck(fid: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    """Ask Safaricom what happened to an STK prompt whose callback never arrived."""
    f = db.get(Funding, fid)
    if not f or f.method != "mpesa_stk" or f.status != "pending" or not f.provider_ref:
        raise HTTPException(409, "Nothing to re-check")
    res = collections().stk_query(f.provider_ref)
    code = str(res.get("ResultCode"))
    if code == "0":
        raise HTTPException(409, "Safaricom says the payment succeeded but the receipt number is only in the callback or statement; mark it via the statement")
    if code in ("1032", "1037", "1", "2001"):
        svc.confirm_funding(db, f.provider_ref, False, None, None, note=res.get("ResultDesc") or "Payment was not completed")
        db.commit()
    return {"status": f.status, "provider_code": code}


@r.post("/admin/mpesa/register-c2b")
def register_c2b(admin: User = Depends(require_admin)):
    if settings.funding_provider != "daraja":
        raise HTTPException(409, "FUNDING_PROVIDER is not daraja")
    return collections().register_c2b()


@r.post("/dev/simulate-stray")
def simulate_stray(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    """Demo only: a paybill payment that quotes an account number nobody owns."""
    if not (settings.demo or settings.env == "dev"):
        raise HTTPException(404)
    import random, string
    rc = "S" + "".join(random.choices(string.ascii_uppercase + string.digits, k=9))
    svc.record_c2b(db, rc, random.randrange(500, 10_000, 250) * 100, "2547" + "".join(random.choices(string.digits, k=8)), "JP" + "".join(random.choices(string.ascii_uppercase, k=4)))
    db.commit()
    return {"receipt": rc}
