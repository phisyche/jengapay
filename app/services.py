import json, threading, uuid
from datetime import timedelta
from decimal import Decimal
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from . import commerce, ledger
from .config import mid_rates, settings
from .models import (AuditEvent, Evidence, Funding, FxQuote, LedgerEntry, Milestone, Notification, Payout, Project, ProjectMember, UnmatchedPayment, User, Vendor, utcnow)
from .realtime import queue_event
from .providers import METHODS, MPESA, ProviderError, collections, funding_provider, normalize_msisdn, payout_provider


from .util import Err  # noqa: F401  (re-exported: callers use svc.Err)


def kes(minor: int) -> str:
    return f"KES {minor / 100:,.2f}"


def audience(db: Session, project_id: int) -> set[int]:
    db.flush()
    ids = set(db.scalars(select(ProjectMember.user_id).where(ProjectMember.project_id == project_id)))
    ids |= {u for u in db.scalars(select(Vendor.user_id).join(Milestone, Milestone.vendor_id == Vendor.id)
                                  .where(Milestone.project_id == project_id)) if u}
    return ids


def audit(db: Session, project_id, actor_id, action: str, **detail):
    db.add(AuditEvent(project_id=project_id, actor_id=actor_id, action=action, detail=json.dumps(detail, default=str)))
    if project_id:
        queue_event(db, audience(db, project_id), "project", project_id=project_id, action=action)
    else:
        queue_event(db, set(), "admin", action=action)


SMS_KINDS = {"funding", "payout", "evidence", "project"}


def notify(db: Session, user_ids, kind: str, title: str, body: str = "", project_id=None):
    for uid in {u for u in user_ids if u}:
        db.add(Notification(user_id=uid, kind=kind, title=title[:200], body=body[:400], project_id=project_id))
        queue_event(db, {uid}, "notify", user_id=uid, kind=kind, title=title, body=body, project_id=project_id)
        if kind in SMS_KINDS:
            from .messaging import enqueue
            enqueue(db, uid, f"JengaPay: {title}. {body}".strip())


def members(db: Session, project_id: int, roles=None) -> set[int]:
    db.flush()
    q = select(ProjectMember.user_id).where(ProjectMember.project_id == project_id)
    if roles:
        q = q.where(ProjectMember.role.in_(roles))
    return set(db.scalars(q))


def vendor_user(db: Session, vendor_id: int):
    v = db.get(Vendor, vendor_id)
    return v.user_id if v else None


# ---------- access ----------
def member_role(db: Session, user: User, project_id: int) -> str | None:
    if user.role == "admin":
        return "admin"
    m = db.scalar(select(ProjectMember).where(ProjectMember.project_id == project_id, ProjectMember.user_id == user.id))
    return m.role if m else None


def get_project(db: Session, user: User, project_id: int, roles: tuple[str, ...] | None = None, lock: bool = False) -> Project:
    q = select(Project).where(Project.id == project_id)
    if lock:
        q = q.with_for_update()  # no-op on SQLite; row lock on Postgres
    p = db.scalar(q)
    role = member_role(db, user, project_id) if p else None
    if not p or role is None:
        raise Err(404, "Project not found")
    if roles and role not in roles and role != "admin":
        raise Err(403, f"Requires role: {'/'.join(roles)}")
    return p


# ---------- FX / quotes ----------
def _build_quote(db: Session, user: User, ccy: str, amount_minor: int, method: str) -> FxQuote:
    mid = mid_rates()[ccy]
    mid_ppm = int(mid * Decimal(1_000_000))
    spread = 0 if ccy == "KES" else settings.fx_spread_bps  # no FX happens on KES
    rate_ppm = mid_ppm * (10_000 - spread) // 10_000
    fee_bps = settings.method_fee_bps.get(method, settings.fee_bps)
    fee_src = -(-amount_minor * fee_bps // 10_000)  # ceil
    gross_kes = amount_minor * rate_ppm // 1_000_000
    fee_kes = fee_src * rate_ppm // 1_000_000
    q = FxQuote(id=f"q_{uuid.uuid4().hex[:20]}", user_id=user.id, source_ccy=ccy, source_minor=amount_minor, method=method,
                mid_rate_ppm=mid_ppm, rate_ppm=rate_ppm, fee_source_minor=fee_src, gross_kes=gross_kes,
                fee_kes=fee_kes, net_kes=gross_kes - fee_kes, expires_at=utcnow() + timedelta(seconds=settings.quote_ttl_seconds))
    db.add(q)
    db.flush()
    return q


def make_quote(db: Session, user: User, ccy: str, amount_minor: int, method: str = "card") -> FxQuote:
    ccy = ccy.upper()
    rates = mid_rates()
    if method not in METHODS:
        raise Err(422, f"Unknown payment method {method}")
    if ccy not in rates:
        raise Err(422, f"Unsupported currency {ccy}. Supported: {', '.join(sorted(rates))}")
    if method in MPESA and ccy != "KES":
        raise Err(422, "M-Pesa payments are in KES")
    if method == "mpesa_stk" and amount_minor % 100:
        raise Err(422, "M-Pesa amounts must be whole shillings")
    if amount_minor < settings.min_send_units * 100:
        raise Err(422, f"Minimum send is {settings.min_send_units} {ccy}")
    return _build_quote(db, user, ccy, amount_minor, method)


# ---------- funding ----------
def start_funding(db: Session, user: User, project: Project, quote_id: str, idem_key: str, method: str = "card", phone: str | None = None) -> Funding:
    existing = db.scalar(select(Funding).where(Funding.user_id == user.id, Funding.idempotency_key == idem_key))
    if existing:
        return existing
    if project.status != "active":
        raise Err(409, "Project is not active")
    q = db.get(FxQuote, quote_id)
    if not q or q.user_id != user.id:
        raise Err(404, "Quote not found")
    if q.expires_at < utcnow():
        raise Err(410, "Quote expired; request a new one")
    if q.method != method:
        raise Err(409, "Payment method does not match the quote; request a new quote")
    if method == "mpesa_stk":
        try:
            phone = normalize_msisdn(phone or "")
        except ValueError as e:
            raise Err(422, str(e))
    if db.scalar(select(Funding).where(Funding.quote_id == q.id)):
        raise Err(409, "Quote already used")
    if user.kyc_status != "verified" and q.gross_kes > settings.unverified_per_txn_kes * 100:
        raise Err(403, "KYC verification required for this amount")
    since = utcnow() - timedelta(hours=24)
    sent24 = db.scalar(select(func.coalesce(func.sum(Funding.gross_kes), 0)).where(
        Funding.user_id == user.id, Funding.created_at >= since, Funding.status != "failed")) or 0
    if sent24 + q.gross_kes > settings.daily_limit_kes * 100:
        raise Err(403, "24-hour sending limit exceeded")
    f = Funding(project_id=project.id, user_id=user.id, quote_id=q.id, idempotency_key=idem_key, source_ccy=q.source_ccy,
                source_minor=q.source_minor, gross_kes=q.gross_kes, fee_kes=q.fee_kes, net_kes=q.net_kes,
                method=method, payer_phone=phone if method == "mpesa_stk" else None)
    db.add(f)
    db.flush()
    if method == "card":
        co = funding_provider().create_checkout(f)
        f.provider_ref, f.checkout_url = co["provider_ref"], co["checkout_url"]
    elif method == "mpesa_paybill":
        f.provider_ref = f"JP{f.id}"      # the account number the sender types in M-Pesa
    elif method == "bank":
        f.provider_ref = f"JPB{f.id}"     # the payment reference for the bank transfer
    # mpesa_stk: the push is sent after commit (dispatch_stk) so a rollback can never orphan a prompt on someone's phone
    audit(db, project.id, user.id, "funding_started", funding_id=f.id, ccy=f.source_ccy, amount=f.source_minor, method=method)
    return f


def dispatch_stk(db: Session, funding_id: int) -> Funding:
    f = db.get(Funding, funding_id)
    if f.method != "mpesa_stk" or f.status != "pending" or f.provider_ref:
        return f
    try:
        f.provider_ref = collections().stk_push(f, f.payer_phone)
    except Exception as e:  # network or provider rejection: fail cleanly, the sender can retry with a new quote
        f.status, f.note = "failed", str(e)[:190]
        audit(db, f.project_id, None, "funding_failed", funding_id=f.id, reason=f.note)
        notify(db, [f.user_id], "funding", "M-Pesa request failed", "We could not send the payment prompt to your phone. Please try again.", f.project_id)
    db.commit()
    return f


def confirm_funding(db: Session, provider_ref: str, ok: bool, amount_minor: int | None, ccy: str | None,
                    receipt: str | None = None, phone: str | None = None, note: str | None = None) -> Funding:
    f = db.scalar(select(Funding).where(Funding.provider_ref == provider_ref))
    if not f:
        raise Err(404, "Unknown funding reference")
    if f.status != "pending":
        return f  # idempotent: webhooks are retried
    if not ok:
        f.status, f.note = "failed", (note[:190] if note else None)
        audit(db, f.project_id, None, "funding_failed", funding_id=f.id, reason=note)
        notify(db, [f.user_id], "funding", "Payment did not go through", (note or "Your funding was declined.") + " No money was taken into the project.", f.project_id)
        return f
    if amount_minor != f.source_minor or (ccy or "").upper() != f.source_ccy:
        audit(db, f.project_id, None, "funding_amount_mismatch", funding_id=f.id, got=amount_minor, ccy=ccy)
        raise Err(409, "Webhook amount/currency does not match funding; held for manual review")
    if receipt and db.scalar(select(Funding.id).where(Funding.receipt == receipt, Funding.id != f.id)):
        raise Err(409, "Receipt already used")
    f.status, f.receipt = "succeeded", receipt or f.receipt
    if phone and not f.payer_phone:
        f.payer_phone = phone[:70]
    ledger.post(db, "funding", "funding", f.id, [("clearing:funding", -f.gross_kes), (ledger.escrow(f.project_id), f.net_kes),
                                                  ("revenue:fees", f.fee_kes)], memo=f"{f.source_ccy} {f.source_minor/100:.2f}")
    commerce.issue_funding_invoice(db, f)
    audit(db, f.project_id, None, "funding_succeeded", funding_id=f.id, net_kes=f.net_kes)
    proj = db.get(Project, f.project_id)
    notify(db, members(db, f.project_id), "funding", "Funds received", f"{kes(f.net_kes)} is now held in escrow for {proj.name}.", f.project_id)
    return f


# ---------- milestones ----------
def allocated(db: Session, project_id: int) -> int:
    return db.scalar(select(func.coalesce(func.sum(Milestone.amount_minor), 0)).where(Milestone.project_id == project_id)) or 0


def create_milestone(db: Session, user: User, p: Project, title: str, vendor_id: int, amount_minor: int) -> Milestone:
    v = db.get(Vendor, vendor_id)
    if not v or v.status != "verified":
        raise Err(422, "Vendor must exist and be verified")
    if amount_minor <= 0:
        raise Err(422, "Amount must be positive")
    if allocated(db, p.id) + amount_minor > p.budget_minor:
        raise Err(422, "Milestones would exceed project budget")
    m = Milestone(project_id=p.id, title=title, vendor_id=vendor_id, amount_minor=amount_minor)
    db.add(m)
    db.flush()
    audit(db, p.id, user.id, "milestone_created", milestone_id=m.id, amount=amount_minor, vendor_id=vendor_id)
    return m


def add_evidence(db: Session, user: User, m: Milestone, url: str, note, lat, lon, kind: str = "photo") -> Evidence:
    role = member_role(db, user, m.project_id)
    vendor = db.get(Vendor, m.vendor_id)
    is_vendor_user = vendor.user_id == user.id
    if role not in ("owner", "inspector", "admin") and not is_vendor_user:
        raise Err(403, "Not allowed to add evidence")
    if m.status not in ("PLANNED", "SUBMITTED", "VERIFIED"):
        raise Err(409, f"Milestone is {m.status}")
    e = Evidence(milestone_id=m.id, submitted_by=user.id, url=url, note=note, lat=lat, lon=lon, kind=kind)
    db.add(e)
    if m.status == "PLANNED":
        m.status = "SUBMITTED"
    audit(db, m.project_id, user.id, "evidence_added", milestone_id=m.id, url=url, kind=kind)
    notify(db, members(db, m.project_id, ("owner", "inspector")) - {user.id}, "evidence", "New evidence submitted", m.title, m.project_id)
    return e


def receipt_count(db: Session, milestone_id: int) -> int:
    return db.scalar(select(func.count()).select_from(Evidence).where(Evidence.milestone_id == milestone_id, Evidence.kind.in_(("receipt", "delivery_note", "voucher")))) or 0


def evidence_count(db: Session, milestone_id: int) -> int:
    return db.scalar(select(func.count()).select_from(Evidence).where(Evidence.milestone_id == milestone_id)) or 0


def verify_milestone(db: Session, user: User, m: Milestone):
    if m.status != "SUBMITTED":
        raise Err(409, f"Milestone is {m.status}; needs SUBMITTED")
    m.status, m.verified_by = "VERIFIED", user.id
    audit(db, m.project_id, user.id, "milestone_verified", milestone_id=m.id)
    notify(db, members(db, m.project_id, ("owner",)), "milestone", "Inspector verified a milestone", f"{m.title} is ready for your approval.", m.project_id)


def reject_milestone(db: Session, user: User, m: Milestone, reason: str):
    if m.status not in ("SUBMITTED", "VERIFIED"):
        raise Err(409, f"Milestone is {m.status}")
    m.status, m.verified_by = "PLANNED", None
    audit(db, m.project_id, user.id, "milestone_rejected", milestone_id=m.id, reason=reason)
    notify(db, {vendor_user(db, m.vendor_id)} | members(db, m.project_id, ("owner",)) - {user.id}, "milestone", "Milestone sent back", f"{m.title}: {reason}", m.project_id)


def approve_milestone(db: Session, user: User, p: Project, m: Milestone) -> Payout:
    """Owner approves -> funds leave escrow into 'payout pending' and a payout is created."""
    if m.status == "PAYOUT_FAILED":
        raise Err(409, "Use retry-payout for a failed payout")
    ok_states = ("VERIFIED",) if p.require_inspector else ("SUBMITTED", "VERIFIED")
    if m.status not in ok_states:
        raise Err(409, f"Milestone is {m.status}; needs {'/'.join(ok_states)}")
    if evidence_count(db, m.id) < 1:
        raise Err(409, "Evidence required before release")
    if p.require_receipt and receipt_count(db, m.id) < 1:
        raise Err(409, "This project needs a receipt or delivery note before release")
    commerce.check_release(db, m)
    if p.staged:
        prev = db.scalar(select(Milestone).where(Milestone.project_id == p.id, Milestone.id < m.id, Milestone.status != "PAID").order_by(Milestone.id))
        if prev:
            raise Err(409, f"Release in order: '{prev.title}' must be paid first")
    return _open_payout(db, user, p, m)


def _open_payout(db: Session, user: User, p: Project, m: Milestone) -> Payout:
    vendor = db.get(Vendor, m.vendor_id)
    if vendor.status != "verified":
        raise Err(409, "Vendor is no longer verified")
    if ledger.balance(db, ledger.escrow(p.id)) < m.amount_minor:
        raise Err(409, "Insufficient escrow balance; fund the project first")
    m.attempt += 1
    comm = m.amount_minor * (vendor.commission_bps or 0) // 10_000   # our cut, kept out of what the merchant receives
    po = Payout(milestone_id=m.id, vendor_id=vendor.id, amount_minor=m.amount_minor - comm, commission_minor=comm, idempotency_key=f"m{m.id}-a{m.attempt}")
    db.add(po)
    db.flush()
    ledger.post(db, "payout_hold", "payout", po.id, [(ledger.escrow(p.id), -m.amount_minor), ("clearing:payout_pending", po.amount_minor)]
                + ([("revenue:commission", comm)] if comm else []))
    commerce.issue_payout_invoice(db, p, m, vendor, po)
    m.status, m.approved_by = "PAYOUT_PENDING", user.id
    audit(db, p.id, user.id, "payout_created", milestone_id=m.id, payout_id=po.id, amount=m.amount_minor)
    notify(db, [vendor.user_id], "payout", "Payment approved", f"{kes(m.amount_minor)} for {m.title} is on its way.", p.id)
    return po


def retry_payout(db: Session, user: User, p: Project, m: Milestone) -> Payout:
    if m.status != "PAYOUT_FAILED":
        raise Err(409, "Only failed payouts can be retried")
    return _open_payout(db, user, p, m)


def dispatch_payout(db: Session, payout_id: int):
    """Call after the creating transaction has COMMITTED so a rollback can never orphan a real payment."""
    po = db.get(Payout, payout_id)
    if po.status != "pending" or po.provider_ref:
        return po
    vendor = db.get(Vendor, po.vendor_id)
    po.account_ref = db.get(Milestone, po.milestone_id).pay_ref  # transient: read by the provider adapter
    try:
        po.provider_ref = payout_provider().send(po, vendor)
    except ProviderError as e:
        settle_payout(db, po, False, None, str(e)[:290])
    else:
        db.commit()
        if settings.payout_provider == "mock":
            if settings.mock_autosettle:
                settle_payout(db, po, True, po.provider_ref, None)
            elif settings.mock_settle_delay_s > 0:
                threading.Timer(settings.mock_settle_delay_s, _auto_settle, args=(po.id,)).start()
    db.commit()
    return po


def _auto_settle(payout_id: int):
    from .db import SessionLocal
    with SessionLocal() as db:
        po = db.get(Payout, payout_id)
        if po and po.status == "pending":
            settle_payout(db, po, True, po.provider_ref, None)
            db.commit()


def settle_payout(db: Session, po: Payout, ok: bool, provider_ref: str | None, reason: str | None):
    if po.status != "pending":
        return po  # idempotent
    m = db.get(Milestone, po.milestone_id)
    pid = m.project_id
    if ok:
        po.status = "succeeded"
        ledger.post(db, "payout_settle", "payout", po.id, [("clearing:payout_pending", -po.amount_minor), ("clearing:payout_settled", po.amount_minor)])
        m.status, m.paid_at = "PAID", utcnow()
        commerce.mark_paid(db, "payout", po.id, "payout")
        audit(db, pid, None, "payout_succeeded", milestone_id=m.id, payout_id=po.id)
        v = db.get(Vendor, po.vendor_id)
        notify(db, members(db, pid) | {v.user_id}, "payout", "Payment delivered", f"{kes(po.amount_minor)} reached {v.name} for {m.title}.", pid)
    else:
        po.status, po.failure_reason = "failed", reason
        ledger.post(db, "payout_reverse", "payout", po.id, [("clearing:payout_pending", -po.amount_minor), (ledger.escrow(pid), po.amount_minor + po.commission_minor)]
                    + ([("revenue:commission", -po.commission_minor)] if po.commission_minor else []))
        commerce.void_invoice(db, "payout", po.id, "payout")
        m.status = "PAYOUT_FAILED"
        audit(db, pid, None, "payout_failed", milestone_id=m.id, payout_id=po.id, reason=reason)
        notify(db, members(db, pid, ("owner",)), "payout", "Payout failed", f"{m.title}: funds returned to escrow. You can retry.", pid)
    return po


# ---------- reporting ----------
def summaries(db: Session, projects: list[Project]) -> dict[int, dict]:
    """Project money summaries in 3 queries for any number of projects."""
    ids = [p.id for p in projects]
    if not ids:
        return {}
    by: dict[tuple[int, str], int] = {}
    alloc: dict[int, int] = {}
    for pid, status, amt in db.execute(select(Milestone.project_id, Milestone.status, func.sum(Milestone.amount_minor)).where(Milestone.project_id.in_(ids)).group_by(Milestone.project_id, Milestone.status)):
        by[(pid, status)] = int(amt)
        alloc[pid] = alloc.get(pid, 0) + int(amt)
    funded = {pid: int(v) for pid, v in db.execute(select(Funding.project_id, func.sum(Funding.net_kes)).where(Funding.project_id.in_(ids), Funding.status == "succeeded").group_by(Funding.project_id))}
    esc = {a: int(v) for a, v in db.execute(select(LedgerEntry.account, func.sum(LedgerEntry.amount_minor)).where(LedgerEntry.account.in_([ledger.escrow(i) for i in ids])).group_by(LedgerEntry.account))}
    out = {}
    for p in projects:
        paid = by.get((p.id, "PAID"), 0)
        out[p.id] = {"budget_kes": p.budget_minor / 100, "funded_kes": funded.get(p.id, 0) / 100, "allocated_kes": alloc.get(p.id, 0) / 100, "released_kes": paid / 100,
                     "in_flight_kes": by.get((p.id, "PAYOUT_PENDING"), 0) / 100, "escrow_kes": esc.get(ledger.escrow(p.id), 0) / 100,
                     "progress_pct": round(100 * paid / p.budget_minor, 1) if p.budget_minor else 0}
    return out


def summary(db: Session, p: Project) -> dict:
    return summaries(db, [p])[p.id]


def reconcile(db: Session) -> dict:
    issues = []
    for ccy, v in ledger.unbalanced(db).items():
        issues.append({"type": "ledger_unbalanced", "currency": ccy, "sum": v})
    for p in db.scalars(select(Project)):
        funded = db.scalar(select(func.coalesce(func.sum(Funding.net_kes), 0)).where(Funding.project_id == p.id, Funding.status == "succeeded")) or 0
        out = db.scalar(select(func.coalesce(func.sum(Payout.amount_minor + Payout.commission_minor), 0)).join(Milestone, Milestone.id == Payout.milestone_id)
                        .where(Milestone.project_id == p.id, Payout.status.in_(("pending", "succeeded")))) or 0
        bal = ledger.balance(db, ledger.escrow(p.id))
        if bal != funded - out:
            issues.append({"type": "escrow_mismatch", "project_id": p.id, "ledger": bal, "expected": funded - out})
        if bal < 0:
            issues.append({"type": "negative_escrow", "project_id": p.id, "ledger": bal})
    open_unm = db.scalar(select(func.coalesce(func.sum(UnmatchedPayment.amount_minor), 0)).where(UnmatchedPayment.status == "open")) or 0
    if ledger.balance(db, "suspense:unmatched") != open_unm:
        issues.append({"type": "suspense_mismatch", "ledger": ledger.balance(db, "suspense:unmatched"), "expected": open_unm})
    stale = utcnow() - timedelta(hours=1)
    for po in db.scalars(select(Payout).where(Payout.status == "pending", Payout.created_at < stale)):
        issues.append({"type": "payout_pending_over_1h", "payout_id": po.id, "provider_ref": po.provider_ref})
    return {"ok": not issues, "issues": issues}


# ---------- M-Pesa C2B (Paybill), unmatched money, bank ----------
def _admins(db: Session) -> list[int]:
    return list(db.scalars(select(User.id).where(User.role == "admin")))


def park_unmatched(db: Session, receipt: str, amount_minor: int, msisdn: str | None, bill_ref: str | None, reason: str) -> UnmatchedPayment:
    """Money we hold but cannot attribute. It sits in suspense until an admin allocates or refunds it."""
    up = UnmatchedPayment(receipt=receipt, amount_minor=amount_minor, msisdn=(msisdn or "")[:70], bill_ref=(bill_ref or "")[:60], reason=reason[:120])
    db.add(up)
    db.flush()
    ledger.post(db, "unmatched", "unmatched", up.id, [("clearing:funding", -amount_minor), ("suspense:unmatched", amount_minor)], memo=receipt)
    audit(db, None, None, "unmatched_payment", receipt=receipt, amount=amount_minor, reason=reason)
    notify(db, _admins(db), "admin", "Unmatched M-Pesa payment", f"{kes(amount_minor)} ({receipt}): {reason}")
    return up


def record_c2b(db: Session, receipt: str, amount_minor: int, msisdn: str | None, bill_ref: str | None) -> str:
    """Paybill confirmation. Idempotent on the M-Pesa receipt. Returns matched|unmatched|duplicate."""
    if db.scalar(select(Funding.id).where(Funding.receipt == receipt)) or db.scalar(select(UnmatchedPayment.id).where(UnmatchedPayment.receipt == receipt)):
        return "duplicate"
    ref = (bill_ref or "").strip().upper().replace(" ", "")
    f = db.scalar(select(Funding).where(Funding.provider_ref == ref, Funding.method == "mpesa_paybill")) if ref else None
    reason = None
    if not f:
        reason = "Unknown account reference"
    elif f.status != "pending":
        reason = f"Payment {ref} is already {f.status}"
    elif f.source_minor != amount_minor:
        reason = f"Paid {kes(amount_minor)} but {kes(f.source_minor)} was expected"
    if reason:
        park_unmatched(db, receipt, amount_minor, msisdn, bill_ref, reason)
        return "unmatched"
    confirm_funding(db, ref, True, amount_minor, "KES", receipt=receipt, phone=msisdn)
    return "matched"


def allocate_unmatched(db: Session, admin: User, up: UnmatchedPayment, project_id: int) -> Funding:
    if up.status != "open":
        raise Err(409, f"Already {up.status}")
    p = db.get(Project, project_id)
    if not p or p.status != "active":
        raise Err(404, "Active project not found")
    owner = db.get(User, p.owner_id)
    q = _build_quote(db, owner, "KES", up.amount_minor, "mpesa_paybill")
    f = Funding(project_id=p.id, user_id=owner.id, quote_id=q.id, idempotency_key=f"unmatched-{up.id}", status="succeeded", method="mpesa_paybill",
                provider_ref=f"UNM{up.id}", receipt=up.receipt, payer_phone=up.msisdn, source_ccy="KES", source_minor=q.source_minor,
                gross_kes=q.gross_kes, fee_kes=q.fee_kes, net_kes=q.net_kes, note="Allocated by admin")
    db.add(f)
    db.flush()
    ledger.post(db, "allocation", "unmatched", up.id, [("suspense:unmatched", -up.amount_minor), (ledger.escrow(p.id), f.net_kes), ("revenue:fees", f.fee_kes)])
    up.status, up.funding_id, up.resolved_at = "allocated", f.id, utcnow()
    audit(db, p.id, admin.id, "funding_succeeded", funding_id=f.id, net_kes=f.net_kes, allocated_from=up.receipt)
    notify(db, members(db, p.id), "funding", "Funds received", f"{kes(f.net_kes)} is now held in escrow for {p.name}.", p.id)
    return f


def refund_unmatched(db: Session, admin: User, up: UnmatchedPayment, reference: str):
    """Record that the money was sent back to the payer OUTSIDE this system (M-Pesa reversal / bank)."""
    if up.status != "open":
        raise Err(409, f"Already {up.status}")
    ledger.post(db, "refund", "unmatched", up.id, [("suspense:unmatched", -up.amount_minor), ("clearing:refunds", up.amount_minor)], memo=reference[:100])
    up.status, up.resolved_at, up.reason = "refunded", utcnow(), f"Refunded: {reference}"[:120]
    audit(db, None, admin.id, "unmatched_refunded", receipt=up.receipt, reference=reference)


def mark_bank_received(db: Session, admin: User, f: Funding, bank_ref: str | None) -> Funding:
    if f.method != "bank" or f.status != "pending":
        raise Err(409, "Only pending bank transfers can be marked received")
    audit(db, f.project_id, admin.id, "bank_marked_received", funding_id=f.id, bank_ref=bank_ref)
    return confirm_funding(db, f.provider_ref, True, f.source_minor, f.source_ccy, receipt=(bank_ref or None))
