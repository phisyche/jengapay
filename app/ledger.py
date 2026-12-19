"""Double-entry ledger in KES minor units (cents). Every transaction nets to zero.

Account conventions (signed amounts; positive = credit-side balance):
  clearing:funding          -gross  money received from senders (negative = inflow)
  escrow:<project_id>       +net    funds held for a project
  revenue:fees              +fee    platform fee earned
  clearing:payout_pending   +amt    approved payouts awaiting provider confirmation
  clearing:payout_settled   +amt    payouts confirmed by provider
"""
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from .models import LedgerEntry, LedgerTxn


class LedgerError(Exception):
    pass


def post(db: Session, kind: str, ref_type: str, ref_id: int, entries: list[tuple], memo: str | None = None) -> LedgerTxn:
    """Entries are (account, amount) in KES or (account, amount, ccy). A transaction must net to zero in EACH currency."""
    norm = [(e[0], e[1], e[2] if len(e) > 2 else "KES") for e in entries]
    sums: dict[str, int] = {}
    for _, a, c in norm:
        sums[c] = sums.get(c, 0) + a
    if any(v != 0 for v in sums.values()):
        raise LedgerError(f"Unbalanced transaction: {entries}")
    if any(a == 0 for _, a, _ in norm):
        raise LedgerError("Zero-amount entry")
    txn = LedgerTxn(kind=kind, ref_type=ref_type, ref_id=ref_id, memo=memo)
    db.add(txn)
    db.flush()
    for account, amount, ccy in norm:
        db.add(LedgerEntry(txn_id=txn.id, account=account, amount_minor=amount, currency=ccy))
    db.flush()
    return txn


def balance(db: Session, account: str) -> int:
    return db.scalar(select(func.coalesce(func.sum(LedgerEntry.amount_minor), 0)).where(LedgerEntry.account == account)) or 0


def total(db: Session) -> int:
    """KES sum; must be 0. Other currencies are checked by unbalanced()."""
    return db.scalar(select(func.coalesce(func.sum(LedgerEntry.amount_minor), 0)).where(LedgerEntry.currency == "KES")) or 0


def unbalanced(db: Session) -> dict[str, int]:
    rows = db.execute(select(LedgerEntry.currency, func.sum(LedgerEntry.amount_minor)).group_by(LedgerEntry.currency)).all()
    return {c: int(v) for c, v in rows if v}


def escrow(project_id: int) -> str:
    return f"escrow:{project_id}"
