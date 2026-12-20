"""Commerce layer: invoices behind every payment, multi-currency wallet + exchange, partner-store orders, treasury view.

Money is integer minor units (cents). The ledger nets to zero PER CURRENCY (see ledger.post).
Ledger accounts added here:
  wallet:<user>:<ccy>     customer balance held by us (liability)
  clearing:wallet_in      money received into wallets (bank/card), negative = inflow
  fx:pos:<ccy>            our house position from exchanges (positive = we hold it, negative = we owe it / are short)
  revenue:commission      our cut of merchant payouts
  revenue:fx:<ccy>        FX spread earned, booked in the currency we bought
"""
import hashlib, hmac, json, math, secrets, time
from datetime import timedelta
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import fx, ledger, pricing
from .config import mid_rates, settings
from .db import get_db
from .files import safe_url
from .models import (Evidence, Funding, Invoice, InvoiceDoc, LedgerEntry, Message, Milestone, PartnerOrder, PartnerTxn, Project,
                     ProjectMember, User, Vendor, WalletTxn, utcnow)
from .security import current_user, require_admin
from .util import Err, guard as _guard, minor as _minor

r = APIRouter(tags=["commerce"])


def _svc():
    from . import services   # lazy: services imports this module
    return services


def _fail(status: int, msg: str):
    raise Err(status, msg)


# ============================== project / milestone duration ==============================
def timeline_info(p: Project, done: bool = False, now=None) -> dict | None:
    """Planned duration vs. elapsed. Start is the day the project was created."""
    if not p.due_at:
        return None
    now = now or utcnow()
    total = max((p.due_at - p.created_at).total_seconds(), 1)
    elapsed = (now - p.created_at).total_seconds()
    left = math.ceil((p.due_at - now).total_seconds() / 86400)
    return {"start": p.created_at.isoformat() + "Z", "due": p.due_at.isoformat() + "Z", "days_total": p.duration_days,
            "days_elapsed": max(int(elapsed // 86400), 0), "days_left": left, "pct_time": min(100, max(0, round(100 * elapsed / total))),
            "overdue": bool(left < 0 and p.status == "active" and not done)}


def set_duration(p: Project, days: int | None):
    p.duration_days = days
    p.due_at = p.created_at + timedelta(days=days) if days else None


# ============================== invoices ==============================
def _issue(db: Session, *, kind: str, ref_type: str, ref_id: int, user_id: int, ccy: str, lines: list[dict], fee: int = 0,
           subtotal: int | None = None, total: int | None = None, project_id=None, milestone_id=None, vendor_id=None, paid=False) -> Invoice:
    ex = db.scalar(select(Invoice).where(Invoice.ref_type == ref_type, Invoice.ref_id == ref_id, Invoice.kind == kind))
    if ex:
        return ex
    sub = sum(x["amount_minor"] for x in lines) if subtotal is None else subtotal
    inv = Invoice(number=secrets.token_hex(10), kind=kind, user_id=user_id, project_id=project_id, milestone_id=milestone_id, vendor_id=vendor_id,
                  ref_type=ref_type, ref_id=ref_id, currency=ccy, subtotal_minor=sub, fee_minor=fee, total_minor=sub + fee if total is None else total,
                  lines=json.dumps(lines), status="paid" if paid else "issued", paid_at=utcnow() if paid else None)
    db.add(inv)
    db.flush()
    inv.number = f"INV-{utcnow():%Y}-{inv.id:06d}"
    return inv


def issue_funding_invoice(db: Session, f: Funding):
    p = db.get(Project, f.project_id)
    src = f"{f.source_ccy} {f.source_minor / 100:,.2f}"
    _issue(db, kind="funding", ref_type="funding", ref_id=f.id, user_id=f.user_id, ccy="KES", project_id=f.project_id, paid=True, fee=f.fee_kes, subtotal=f.net_kes,
           total=f.gross_kes, lines=[{"desc": f"Escrow deposit for {p.name} (you paid {src} by {f.method.replace('_', ' ')})", "amount_minor": f.net_kes},
                                     {"desc": "Service fee", "amount_minor": f.fee_kes}])
    on_funded(db, f.project_id)


def backfill_invoices(db: Session) -> int:
    """Idempotent: payments made before invoices existed get one. Run at startup."""
    from .models import Payout
    n = 0
    have_f = set(db.scalars(select(Invoice.ref_id).where(Invoice.ref_type == "funding")))
    for f in db.scalars(select(Funding).where(Funding.status == "succeeded")):
        if f.id not in have_f:
            issue_funding_invoice(db, f)
            n += 1
    have_p = set(db.scalars(select(Invoice.ref_id).where(Invoice.ref_type == "payout")))
    for po in db.scalars(select(Payout)):
        if po.id not in have_p:
            m = db.get(Milestone, po.milestone_id)
            inv = issue_payout_invoice(db, db.get(Project, m.project_id), m, db.get(Vendor, po.vendor_id), po)
            inv.status = {"succeeded": "paid", "failed": "void"}.get(po.status, "issued")
            n += 1
    return n


def issue_payout_invoice(db: Session, p: Project, m: Milestone, vendor: Vendor, po) -> Invoice:
    lines = [{"desc": f"{m.title} ({vendor.name})", "amount_minor": m.amount_minor}]
    if po.commission_minor:
        lines.append({"desc": f"Platform commission {vendor.commission_bps / 100:g}% (deducted from the merchant)", "amount_minor": -po.commission_minor})
    return _issue(db, kind="payout", ref_type="payout", ref_id=po.id, user_id=p.owner_id, ccy="KES", project_id=p.id, milestone_id=m.id, vendor_id=vendor.id,
                  lines=lines, subtotal=m.amount_minor, fee=po.commission_minor, total=m.amount_minor)


def _set_status(db: Session, ref_type: str, ref_id: int, kind: str, status: str):
    inv = db.scalar(select(Invoice).where(Invoice.ref_type == ref_type, Invoice.ref_id == ref_id, Invoice.kind == kind))
    if inv and inv.status != "void":
        inv.status, inv.paid_at = status, (utcnow() if status == "paid" else None)


def mark_paid(db, ref_type, ref_id, kind):
    _set_status(db, ref_type, ref_id, kind, "paid")


def void_invoice(db, ref_type, ref_id, kind):
    _set_status(db, ref_type, ref_id, kind, "void")


def _can_see(db: Session, user: User, inv: Invoice) -> str | None:
    """Returns 'admin' | 'owner' | 'vendor' | 'member' or None."""
    if user.role == "admin":
        return "admin"
    if inv.user_id == user.id:
        return "owner"
    if inv.vendor_id and db.scalar(select(Vendor.id).where(Vendor.id == inv.vendor_id, Vendor.user_id == user.id)):
        return "vendor"
    if inv.project_id and db.scalar(select(ProjectMember.id).where(ProjectMember.project_id == inv.project_id, ProjectMember.user_id == user.id)):
        return "member"
    return None


def _project_names(db: Session, ids) -> dict[int, str]:
    ids = {i for i in ids if i}
    return {i: n for i, n in db.execute(select(Project.id, Project.name).where(Project.id.in_(ids)))} if ids else {}


def invoice_out(db: Session, inv: Invoice, detail: bool = False, names: dict | None = None) -> dict:
    d = {"id": inv.id, "number": inv.number, "kind": inv.kind, "status": inv.status, "currency": inv.currency, "total": inv.total_minor / 100,
         "issued_at": inv.issued_at.isoformat() + "Z", "project_id": inv.project_id, "milestone_id": inv.milestone_id}
    if inv.project_id:
        d["project"] = (names if names is not None else _project_names(db, [inv.project_id])).get(inv.project_id)
    if detail:
        v = db.get(Vendor, inv.vendor_id) if inv.vendor_id else None
        d |= {"subtotal": inv.subtotal_minor / 100, "fee": inv.fee_minor / 100, "bill_to": db.scalar(select(User.name).where(User.id == inv.user_id)),
              "vendor": v.name if v else None, "vendor_kra_pin": v.kra_pin if v else None, "paid_at": inv.paid_at and inv.paid_at.isoformat() + "Z",
              "lines": [{"desc": x["desc"], "amount": x["amount_minor"] / 100} for x in json.loads(inv.lines)],
              "docs": [{"id": x.id, "name": x.name, "kind": x.kind, "url": x.url, "at": x.created_at.isoformat() + "Z"}
                       for x in db.scalars(select(InvoiceDoc).where(InvoiceDoc.invoice_id == inv.id).order_by(InvoiceDoc.id))]}
    return d


@r.get("/invoices")
def list_invoices(project_id: int | None = None, kind: str | None = None, user: User = Depends(current_user), db: Session = Depends(get_db)):
    q = select(Invoice).order_by(Invoice.id.desc()).limit(200)
    if project_id:
        q = q.where(Invoice.project_id == project_id)
    if kind:
        q = q.where(Invoice.kind == kind)
    if user.role != "admin":
        mine = select(ProjectMember.project_id).where(ProjectMember.user_id == user.id)
        vend = select(Vendor.id).where(Vendor.user_id == user.id)
        q = q.where((Invoice.user_id == user.id) | Invoice.project_id.in_(mine) | Invoice.vendor_id.in_(vend))
    rows = db.scalars(q).all()
    names = _project_names(db, [i.project_id for i in rows])
    return [invoice_out(db, i, names=names) for i in rows]


def _invoice(db: Session, user: User, iid: int) -> tuple[Invoice, str]:
    inv = db.get(Invoice, iid)
    who = inv and _can_see(db, user, inv)
    if not who:
        raise HTTPException(404, "Invoice not found")
    return inv, who


@r.get("/invoices/{iid}")
def get_invoice(iid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    inv, _ = _invoice(db, user, iid)
    return invoice_out(db, inv, True)


class DocIn(BaseModel):
    url: str = Field(max_length=500)
    name: str = Field(min_length=2, max_length=120)
    kind: str = Field(default="other", pattern="^(vendor_invoice|receipt|delivery_note|etims|other)$")


@r.post("/invoices/{iid}/docs", status_code=201)
def add_invoice_doc(iid: int, body: DocIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    inv, who = _invoice(db, user, iid)
    if who == "member":
        role = db.scalar(select(ProjectMember.role).where(ProjectMember.project_id == inv.project_id, ProjectMember.user_id == user.id))
        if role == "viewer":
            raise HTTPException(403, "Viewers cannot attach documents")
    try:
        url = safe_url(body.url)
    except ValueError as e:
        raise HTTPException(422, str(e))
    if not url:
        raise HTTPException(422, "Use an https link or an uploaded file")
    d = InvoiceDoc(invoice_id=inv.id, url=url, name=body.name.strip(), kind=body.kind, uploaded_by=user.id)
    db.add(d)
    db.commit()
    return {"id": d.id}


# ============================== multi-currency wallet + exchange ==============================
def _wallet(uid: int, ccy: str) -> str:
    return f"wallet:{uid}:{ccy}"


def _pair(frm: str, to: str) -> tuple[int, int]:
    """(mid_ppm, customer_ppm): units of `to` per 1 `frm` x 1e6. The spread is always against the customer."""
    rates = mid_rates()
    for c in (frm, to):
        if c not in rates:
            _fail(422, f"Unsupported currency {c}. Supported: {', '.join(sorted(rates))}")
    if frm == to:
        _fail(422, "Pick two different currencies")
    mid = int(rates[frm] / rates[to] * 1_000_000)
    return mid, mid * (10_000 - pricing.spread_bps()) // 10_000


def _check_amount(ccy: str, minor: int):
    _pair(ccy, "KES") if ccy != "KES" else None
    if minor < settings.min_send_units * 100:
        _fail(422, f"Minimum is {settings.min_send_units} {ccy}")


def convert(db: Session, user: User, frm: str, to: str, amount_minor: int) -> WalletTxn:
    frm, to = frm.upper(), to.upper()
    mid, rate = _pair(frm, to)
    _check_amount(frm, amount_minor)
    if ledger.balance(db, _wallet(user.id, frm)) < amount_minor:
        _fail(409, f"Not enough {frm} in your wallet")
    got = amount_minor * rate // 1_000_000
    if got <= 0:
        _fail(422, "Amount too small to convert")
    spread = amount_minor * mid // 1_000_000 - got   # our margin, in the currency we sell
    tx = WalletTxn(user_id=user.id, kind="convert", ccy=frm, amount_minor=amount_minor, to_ccy=to, to_minor=got, rate_ppm=rate, mid_ppm=mid)
    db.add(tx)
    db.flush()
    ledger.post(db, "fx_convert", "wallet", tx.id, [(_wallet(user.id, frm), -amount_minor, frm), (f"fx:pos:{frm}", amount_minor, frm),
                                                    (f"fx:pos:{to}", -(got + spread), to), (_wallet(user.id, to), got, to)]
                + ([(f"revenue:fx:{to}", spread, to)] if spread > 0 else []), memo=f"{frm}->{to}")
    _issue(db, kind="exchange", ref_type="wallet", ref_id=tx.id, user_id=user.id, ccy=frm, paid=True, subtotal=amount_minor, total=amount_minor,
           fee=amount_minor - got * 1_000_000 // mid if mid else 0,
           lines=[{"desc": f"Sold {frm} {amount_minor / 100:,.2f}, bought {to} {got / 100:,.2f} at {rate / 1e6:.6f} {to}/{frm} (mid {mid / 1e6:.6f}, spread {pricing.spread_bps() / 100:g}%)",
                   "amount_minor": amount_minor}])
    return tx


def complete_deposit(db: Session, tx: WalletTxn):
    if tx.status != "pending":
        return tx
    tx.status = "completed"
    ledger.post(db, "wallet_in", "wallet", tx.id, [("clearing:wallet_in", -tx.amount_minor, tx.ccy), (_wallet(tx.user_id, tx.ccy), tx.amount_minor, tx.ccy)], memo=tx.reference)
    _issue(db, kind="deposit", ref_type="wallet", ref_id=tx.id, user_id=tx.user_id, ccy=tx.ccy, paid=True,
           lines=[{"desc": f"Deposit to your {tx.ccy} wallet (ref {tx.reference})", "amount_minor": tx.amount_minor}])
    _svc().notify(db, [tx.user_id], "wallet", "Deposit received", f"{tx.ccy} {tx.amount_minor / 100:,.2f} is in your wallet.")
    return tx


def fund_from_wallet(db: Session, user: User, p: Project, ccy: str, amount_minor: int, idem: str) -> Funding:
    svc = _svc()
    ex = db.scalar(select(Funding).where(Funding.user_id == user.id, Funding.idempotency_key == idem))
    if ex:
        return ex
    ccy = ccy.upper()
    if p.status != "active":
        _fail(409, "Project is not active")
    _check_amount(ccy, amount_minor)
    if ledger.balance(db, _wallet(user.id, ccy)) < amount_minor:
        _fail(409, f"Not enough {ccy} in your wallet")
    q = svc._build_quote(db, user, ccy, amount_minor, "wallet")
    if user.kyc_status != "verified" and q.gross_kes > settings.unverified_per_txn_kes * 100:
        _fail(403, "KYC verification required for this amount")
    f = Funding(project_id=p.id, user_id=user.id, quote_id=q.id, idempotency_key=idem, source_ccy=ccy, source_minor=amount_minor, gross_kes=q.gross_kes,
                fee_kes=q.fee_kes, net_kes=q.net_kes, method="wallet", status="succeeded")
    db.add(f)
    db.flush()
    f.provider_ref = f"WAL{f.id}"
    legs = ([(_wallet(user.id, ccy), -amount_minor, ccy), (f"fx:pos:{ccy}", amount_minor, ccy), ("fx:pos:KES", -q.gross_kes)] if ccy != "KES"
            else [(_wallet(user.id, "KES"), -q.gross_kes)])
    ledger.post(db, "funding", "funding", f.id, legs + [(ledger.escrow(p.id), q.net_kes), ("revenue:fees", q.fee_kes)], memo=f"wallet {ccy} {amount_minor / 100:.2f}")
    db.add(WalletTxn(user_id=user.id, kind="fund", ccy=ccy, amount_minor=amount_minor, project_id=p.id, reference=f.provider_ref))
    svc.audit(db, p.id, user.id, "funding_succeeded", funding_id=f.id, net_kes=f.net_kes, method="wallet")
    svc.notify(db, svc.members(db, p.id), "funding", "Funds received", f"{svc.kes(f.net_kes)} is now held in escrow for {p.name}.", p.id)
    issue_funding_invoice(db, f)
    return f


def _balances(db: Session, uid: int) -> dict[str, int]:
    rows = db.execute(select(LedgerEntry.account, func.sum(LedgerEntry.amount_minor)).where(LedgerEntry.account.like(f"wallet:{uid}:%")).group_by(LedgerEntry.account)).all()
    return {a.rsplit(":", 1)[1]: int(v) for a, v in rows}


def _tx_out(t: WalletTxn) -> dict:
    return {"id": t.id, "kind": t.kind, "status": t.status, "currency": t.ccy, "amount": t.amount_minor / 100, "to_currency": t.to_ccy,
            "to_amount": t.to_minor / 100 if t.to_minor is not None else None, "rate": t.rate_ppm / 1e6 if t.rate_ppm else None,
            "reference": t.reference, "project_id": t.project_id, "at": t.created_at.isoformat() + "Z"}


@r.get("/wallet")
def wallet(user: User = Depends(current_user), db: Session = Depends(get_db)):
    bal, rates = _balances(db, user.id), mid_rates()
    txs = db.scalars(select(WalletTxn).where(WalletTxn.user_id == user.id).order_by(WalletTxn.id.desc()).limit(40)).all()
    return {"balances": [{"currency": c, "balance": bal.get(c, 0) / 100} for c in sorted(rates)], "spread_pct": pricing.spread_bps() / 100,
            "rates_to_kes": {c: float(v) for c, v in rates.items()}, "fx": fx.status(), "can_instant_deposit": bool(settings.demo or settings.env == "dev"),
            "bank": {k: v for k, v in settings.bank_instructions.items() if v}, "history": [_tx_out(t) for t in txs]}


@r.get("/wallet/quote")
@_guard
def wallet_quote(frm: str, to: str, amount: float, user: User = Depends(current_user)):
    frm, to = frm.upper(), to.upper()
    mid, rate = _pair(frm, to)
    m = _minor(amount)
    return {"from": frm, "to": to, "amount": m / 100, "rate": rate / 1e6, "mid_rate": mid / 1e6, "you_get": (m * rate // 1_000_000) / 100, "spread_pct": settings.fx_spread_bps / 100}


class DepositIn(BaseModel):
    currency: str = Field(min_length=3, max_length=3)
    amount: float = Field(gt=0, le=10_000_000)
    instant: bool = False   # demo/dev only: pretend the bank transfer arrived


@r.post("/wallet/deposit", status_code=201)
@_guard
def wallet_deposit(body: DepositIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if user.role not in ("diaspora", "admin"):
        _fail(403, "Only senders have wallets")
    ccy, m = body.currency.upper(), _minor(body.amount)
    _check_amount(ccy, m)
    if user.kyc_status != "verified" and int(Decimal(m) * mid_rates()[ccy]) > settings.unverified_per_txn_kes * 100:
        _fail(403, "KYC verification required for this amount")
    tx = WalletTxn(user_id=user.id, kind="deposit", status="pending", ccy=ccy, amount_minor=m)
    db.add(tx)
    db.flush()
    tx.reference = f"JPW{tx.id}"
    if body.instant:
        if not (settings.demo or settings.env == "dev"):
            _fail(403, "Instant deposits exist only in the demo. Pay by bank transfer using the reference.")
        complete_deposit(db, tx)
    db.commit()
    return {**_tx_out(tx), "instructions": {**{k: v for k, v in settings.bank_instructions.items() if v}, "reference": tx.reference, "currency": ccy}}


class ConvertIn(BaseModel):
    from_currency: str = Field(min_length=3, max_length=3)
    to_currency: str = Field(min_length=3, max_length=3)
    amount: float = Field(gt=0, le=10_000_000)


@r.post("/wallet/convert", status_code=201)
@_guard
def wallet_convert(body: ConvertIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    tx = convert(db, user, body.from_currency, body.to_currency, _minor(body.amount))
    db.commit()
    return _tx_out(tx)


class WalletFundIn(BaseModel):
    project_id: int
    currency: str = Field(min_length=3, max_length=3)
    amount: float = Field(gt=0, le=10_000_000)
    idempotency_key: str | None = Field(default=None, min_length=8, max_length=80)


@r.post("/wallet/fund-project", status_code=201)
@_guard
def wallet_fund_project(body: WalletFundIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = _svc().get_project(db, user, body.project_id, ("owner",))
    f = fund_from_wallet(db, user, p, body.currency, _minor(body.amount), body.idempotency_key or f"wal-{secrets.token_hex(8)}")
    db.commit()
    return {"funding_id": f.id, "net_kes": f.net_kes / 100, "fee_kes": f.fee_kes / 100}


@r.get("/admin/wallet/pending")
def pending_deposits(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    return [{**_tx_out(t), "user": db.scalar(select(User.name).where(User.id == t.user_id))}
            for t in db.scalars(select(WalletTxn).where(WalletTxn.kind == "deposit", WalletTxn.status == "pending").order_by(WalletTxn.id))]


@r.post("/admin/wallet/{tid}/{action}")
@_guard
def decide_deposit(tid: int, action: str, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    tx = db.get(WalletTxn, tid)
    if not tx or tx.kind != "deposit" or action not in ("confirm", "reject"):
        _fail(404, "Deposit not found")
    if tx.status != "pending":
        _fail(409, f"Deposit is already {tx.status}")
    if action == "confirm":
        complete_deposit(db, tx)
    else:
        tx.status = "rejected"
    db.commit()
    return _tx_out(tx)


@r.get("/admin/treasury")
def treasury(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    """Ledger positions per currency. The real bank balance in each currency must be reconciled against statements."""
    names = {"wallet": "customer_wallets", "escrow": "escrow", "revenue": "revenue", "fx": "fx_position", "clearing": "clearing", "suspense": "suspense"}
    out: dict[str, dict[str, float]] = {}
    rows = db.execute(select(LedgerEntry.account, LedgerEntry.currency, func.sum(LedgerEntry.amount_minor)).group_by(LedgerEntry.account, LedgerEntry.currency)).all()
    for acct, ccy, v in rows:
        b = names.get(acct.split(":")[0], acct.split(":")[0])
        d = out.setdefault(ccy, {})
        d[b] = d.get(b, 0) + int(v)
    pend = db.execute(select(WalletTxn.ccy, func.coalesce(func.sum(WalletTxn.amount_minor), 0), func.count()).where(WalletTxn.kind == "deposit", WalletTxn.status == "pending")
                      .group_by(WalletTxn.ccy)).all()
    for c, s, n in pend:
        out.setdefault(c, {})["pending_deposits"] = int(s)
    return {"currencies": {c: {k: v / 100 for k, v in d.items()} for c, d in sorted(out.items())},
            "unbalanced": {c: v / 100 for c, v in ledger.unbalanced(db).items()},
            "note": "FX position is our exposure from customer exchanges: hold or hedge the real currency at the bank. Ledger figures are not bank statements."}


# ============================== partner stores ==============================
class SimPartner:
    """Stands in for a store's API until an agreement exists. A real adapter implements the same two ideas:
    (1) issue a voucher/order, (2) push till transactions to our signed webhook."""
    def issue_voucher(self, slug: str, amount_minor: int) -> dict:
        return {"order_ref": f"{slug[:3].upper()}-{secrets.token_hex(4).upper()}", "voucher_code": "-".join(secrets.token_hex(2).upper() for _ in range(3))}


def partner_provider():
    if settings.partner_provider != "sim":
        raise HTTPException(501, "No live partner adapter is configured")
    return SimPartner()


def _partner_key(slug: str) -> bytes:
    return hmac.new(settings.webhook_secret.encode(), b"partner:" + slug.encode(), hashlib.sha256).digest()


def sign_partner(slug: str, body: bytes) -> str:
    return hmac.new(_partner_key(slug), body, hashlib.sha256).hexdigest()


def on_funded(db: Session, project_id: int):
    """Escrow now covers a partner order: activate the voucher and text the recipient."""
    o = db.scalar(select(PartnerOrder).where(PartnerOrder.project_id == project_id))
    if not o or o.activated_at or ledger.balance(db, ledger.escrow(project_id)) < o.amount_minor:
        return
    o.activated_at = utcnow()
    p, v = db.get(Project, project_id), db.get(Vendor, o.vendor_id)
    svc = _svc()
    svc.notify(db, [p.owner_id], "order", "Voucher is active", f"{v.name} voucher for {o.recipient_name} can now be used.", project_id)
    from .messaging import normalize_phone
    to = normalize_phone(o.recipient_phone)
    if to:
        sender = db.scalar(select(User.name).where(User.id == p.owner_id))
        db.add(Message(user_id=p.owner_id, channel="sms", to_phone=to,
                       body=f"{sender} sent you a {v.name} shopping voucher worth KES {o.amount_minor / 100:,.0f}. Code {o.voucher_code}. Show it at the till."[:320]))


def record_txn(db: Session, o: PartnerOrder, txn_ref: str, amount_minor: int, items, branch: str | None) -> PartnerTxn:
    """A store reports a till transaction. Idempotent on txn_ref. Becomes system evidence for the milestone."""
    ex = db.scalar(select(PartnerTxn).where(PartnerTxn.txn_ref == txn_ref))
    if ex:
        if ex.order_id != o.id:
            _fail(409, "Transaction reference belongs to another order")
        return ex
    if not o.activated_at:
        _fail(409, "Voucher is not active yet: the order is not funded")
    if amount_minor <= 0 or o.spent_minor + amount_minor > o.amount_minor:
        _fail(409, "Amount exceeds the voucher balance")
    t = PartnerTxn(order_id=o.id, txn_ref=txn_ref[:60], amount_minor=amount_minor, items=json.dumps(items)[:4000] if items else None, branch=(branch or "")[:80] or None)
    db.add(t)
    o.spent_minor += amount_minor
    o.status = "redeemed" if o.spent_minor >= o.amount_minor else "partial"
    v, m = db.get(Vendor, o.vendor_id), db.get(Milestone, o.milestone_id)
    if m.status in ("PLANNED", "SUBMITTED", "VERIFIED"):
        db.add(Evidence(milestone_id=m.id, submitted_by=v.user_id or db.get(Project, o.project_id).owner_id, url=f"partner:{v.partner_slug}:{txn_ref[:60]}", kind="partner_txn",
                        note=f"{v.name} till receipt {txn_ref}: KES {amount_minor / 100:,.2f}" + (f" at {branch}" if branch else "")))
        if m.status == "PLANNED":
            m.status = "SUBMITTED"
    svc = _svc()
    svc.audit(db, o.project_id, None, "partner_txn", order_id=o.id, txn_ref=txn_ref, amount=amount_minor)
    svc.notify(db, svc.members(db, o.project_id), "order", "Store confirmed a purchase", f"{v.name}: KES {amount_minor / 100:,.0f} spent on the voucher.", o.project_id)
    db.flush()
    return t


def check_release(db: Session, m: Milestone):
    """Partner orders pay out only after the store itself has confirmed the shopping."""
    o = db.scalar(select(PartnerOrder).where(PartnerOrder.milestone_id == m.id))
    if o and o.status != "redeemed":
        _fail(409, "The store has not confirmed the shopping yet")


def order_out(db: Session, o: PartnerOrder, user: User) -> dict:
    v, m = db.get(Vendor, o.vendor_id), db.get(Milestone, o.milestone_id)
    inv = db.scalar(select(Invoice.number).where(Invoice.milestone_id == m.id, Invoice.kind == "payout", Invoice.status != "void").order_by(Invoice.id.desc()))
    txns = db.scalars(select(PartnerTxn).where(PartnerTxn.order_id == o.id).order_by(PartnerTxn.id)).all()
    d = {"id": o.id, "project_id": o.project_id, "milestone_id": m.id, "store": v.name.replace(" (demo)", ""), "slug": v.partner_slug, "amount_kes": o.amount_minor / 100,
         "spent_kes": o.spent_minor / 100, "status": o.status, "active": bool(o.activated_at), "milestone_status": m.status, "recipient": o.recipient_name,
         "voucher_code": o.voucher_code if o.activated_at else None, "receipts": _svc().receipt_count(db, m.id), "invoice": inv, "due_at": m.due_at and m.due_at.isoformat() + "Z",
         "created_at": o.created_at.isoformat() + "Z",
         "txns": [{"ref": t.txn_ref, "amount_kes": t.amount_minor / 100, "branch": t.branch, "items": json.loads(t.items) if t.items else None, "at": t.created_at.isoformat() + "Z"} for t in txns]}
    if user.role == "admin":
        d["commission_kes"] = (o.amount_minor * (v.commission_bps or 0) // 10_000) / 100
    return d


@r.get("/partners")
def partners(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return [{"slug": v.partner_slug, "name": v.name, "county": v.county, "vendor_id": v.id}
            for v in db.scalars(select(Vendor).where(Vendor.partner_slug.is_not(None), Vendor.status == "verified").order_by(Vendor.name))]


class PartnerOrderIn(BaseModel):
    amount_kes: float = Field(gt=0, le=1_000_000)
    recipient_name: str = Field(min_length=2, max_length=100)
    recipient_phone: str | None = Field(default=None, max_length=20)
    recipient_email: str | None = Field(default=None, max_length=255)
    note: str | None = Field(default=None, max_length=300)
    duration_days: int | None = Field(default=None, ge=1, le=365)


@r.post("/partners/{slug}/orders", status_code=201)
@_guard
def create_partner_order(slug: str, body: PartnerOrderIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    from .crud import OrderIn, create_order   # lazy: crud imports services
    v = db.scalar(select(Vendor).where(Vendor.partner_slug == slug, Vendor.status == "verified"))
    if not v:
        _fail(404, "Unknown partner store")
    res = create_order(OrderIn(type="voucher", vendor_id=v.id, amount_kes=body.amount_kes, recipient_name=body.recipient_name,
                               recipient_phone=body.recipient_phone, note=body.note), user, db)
    p, m = db.get(Project, res["project_id"]), db.get(Milestone, res["milestone_id"])
    if body.duration_days:
        set_duration(p, body.duration_days)
        m.due_at = p.due_at
    api = partner_provider().issue_voucher(slug, m.amount_minor)
    o = PartnerOrder(vendor_id=v.id, milestone_id=m.id, project_id=p.id, external_ref=api["order_ref"], voucher_code=api["voucher_code"], amount_minor=m.amount_minor,
                     recipient_name=body.recipient_name.strip(), recipient_phone=body.recipient_phone)
    db.add(o)
    if body.recipient_email:   # an existing receiver account can then upload the receipt
        rc = db.scalar(select(User).where(User.email == body.recipient_email.lower().strip(), User.role == "inspector"))
        if rc:
            db.add(ProjectMember(project_id=p.id, user_id=rc.id, role="inspector"))
    _svc().audit(db, p.id, user.id, "partner_order", store=v.name, external_ref=o.external_ref)
    db.commit()
    return order_out(db, o, user)


@r.get("/partner/orders")
def list_partner_orders(user: User = Depends(current_user), db: Session = Depends(get_db)):
    q = select(PartnerOrder).order_by(PartnerOrder.id.desc()).limit(100)
    if user.role != "admin":
        q = q.where(PartnerOrder.project_id.in_(select(ProjectMember.project_id).where(ProjectMember.user_id == user.id)))
    return [order_out(db, o, user) for o in db.scalars(q)]


class SpendIn(BaseModel):
    amount_kes: float | None = Field(default=None, gt=0)
    items: list[dict] | None = None


@r.post("/sim/partner-orders/{oid}/spend", status_code=201)
@_guard
def sim_spend(oid: int, body: SpendIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    """DEMO ONLY: acts as the store's till reporting a purchase through the same code path as the signed webhook."""
    if not (settings.demo or settings.env == "dev"):
        raise HTTPException(404, "Not found")
    o = db.get(PartnerOrder, oid)
    if not o:
        _fail(404, "Order not found")
    _svc().get_project(db, user, o.project_id)
    amt = _minor(body.amount_kes) if body.amount_kes else o.amount_minor - o.spent_minor
    items = body.items or [{"name": "Groceries (demo basket)", "qty": 1, "price_kes": amt / 100}]
    record_txn(db, o, f"TILL-{secrets.token_hex(4).upper()}", amt, items, "Demo branch")
    db.commit()
    return order_out(db, o, user)


@r.post("/webhooks/partner/{slug}")
async def partner_webhook(slug: str, request: Request, db: Session = Depends(get_db)):
    """Store -> us. Header X-Partner-Signature = hex HMAC-SHA256(key(slug), raw body). Body: {order_ref, txn_ref, amount_kes, items?, branch?, ts}."""
    raw = await request.body()
    if len(raw) > 20_000 or not hmac.compare_digest(sign_partner(slug, raw), request.headers.get("x-partner-signature", "")):
        raise HTTPException(401, "Bad signature")
    try:
        d = json.loads(raw)
        ts, amt = int(d["ts"]), _minor(d["amount_kes"])
        order_ref, txn_ref = str(d["order_ref"]), str(d["txn_ref"])
    except (ValueError, KeyError, TypeError):
        raise HTTPException(422, "Malformed payload")
    if abs(time.time() - ts) > 300:
        raise HTTPException(401, "Stale request")
    o = db.scalar(select(PartnerOrder).join(Vendor, Vendor.id == PartnerOrder.vendor_id).where(PartnerOrder.external_ref == order_ref, Vendor.partner_slug == slug))
    if not o:
        raise HTTPException(404, "Unknown order")
    try:
        record_txn(db, o, txn_ref, amt, d.get("items"), d.get("branch"))
        db.commit()
    except Err as e:
        db.rollback()
        raise HTTPException(e.status, e.msg)
    except IntegrityError:
        db.rollback()   # concurrent retry of the same till receipt
    return {"ok": True}


class PartnerCfg(BaseModel):
    partner_slug: str | None = Field(default=None, pattern="^[a-z0-9-]{2,30}$")
    commission_bps: int | None = Field(default=None, ge=0, le=2500)   # omitted: use the pricing default


@r.patch("/admin/vendors/{vid}/partner")
@_guard
def configure_partner(vid: int, body: PartnerCfg, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    v = db.get(Vendor, vid)
    if not v:
        _fail(404, "Vendor not found")
    v.partner_slug = body.partner_slug
    v.commission_bps = pricing.get()["partner_commission_bps"] if body.commission_bps is None else body.commission_bps
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        _fail(409, "That partner code is already used")
    return {"id": v.id, "partner_slug": v.partner_slug, "commission_bps": v.commission_bps}
