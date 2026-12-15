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


def post(db: Session, kind: str, ref_type: str, ref_id: int, entries: list[tuple[str, int]], memo: str | None = None) -> LedgerTxn:
    if sum(a for _, a in entries) != 0:
        raise LedgerError(f"Unbalanced transaction: {entries}")
    if any(a == 0 for _, a in entries):
        raise LedgerError("Zero-amount entry")
    txn = LedgerTxn(kind=kind, ref_type=ref_type, ref_id=ref_id, memo=memo)
    db.add(txn)
    db.flush()
    for account, amount in entries:
        db.add(LedgerEntry(txn_id=txn.id, account=account, amount_minor=amount))
    db.flush()
    return txn


def balance(db: Session, account: str) -> int:
    return db.scalar(select(func.coalesce(func.sum(LedgerEntry.amount_minor), 0)).where(LedgerEntry.account == account)) or 0


def total(db: Session) -> int:
    return db.scalar(select(func.coalesce(func.sum(LedgerEntry.amount_minor), 0))) or 0


def escrow(project_id: int) -> str:
    return f"escrow:{project_id}"
