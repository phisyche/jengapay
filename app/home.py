"""One call that powers the sender's Home screen: totals, projects, things waiting on them, trends."""
from collections import defaultdict
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import commerce, services as svc
from .config import mid_rates
from .db import get_db
from .models import AuditEvent, Funding, Milestone, Project, ProjectMember, User
from .security import current_user

r = APIRouter()
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def _last_months(n: int = 6, now: datetime | None = None) -> list[tuple[int, int]]:
    now = now or datetime.utcnow()
    y, m, out = now.year, now.month, []
    for _ in range(n):
        out.append((y, m))
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    return out[::-1]


@r.get("/me/overview")
def overview(user: User = Depends(current_user), db: Session = Depends(get_db)):
    mem = {pm.project_id: pm.role for pm in db.scalars(select(ProjectMember).where(ProjectMember.user_id == user.id))}
    ps = db.scalars(select(Project).where(Project.id.in_(mem or [0])).order_by(Project.id.desc())).all()
    sm = svc.summaries(db, ps)
    ids = [p.id for p in ps]
    ms = db.scalars(select(Milestone).where(Milestone.project_id.in_(ids or [0]))).all()
    by_p: dict[int, list[Milestone]] = defaultdict(list)
    for m in ms:
        by_p[m.project_id].append(m)
    names = {p.id: p.name for p in ps}
    now = datetime.utcnow()

    projects = []
    for p in ps:
        s, mine = sm[p.id], by_p.get(p.id, [])
        t = commerce.timeline_info(p, done=bool(mine) and all(m.status == "PAID" for m in mine))
        nxt = next((m for m in sorted(mine, key=lambda m: m.id) if m.status != "PAID"), None)
        projects.append({"id": p.id, "name": p.name, "kind": p.kind, "county": p.county, **s,
                         "stages": len(mine), "stages_paid": sum(m.status == "PAID" for m in mine),
                         "next": {"title": nxt.title, "status": nxt.status} if nxt else None,
                         "days_left": t["days_left"] if t else None, "overdue": bool(t and t.get("overdue")), "role": mem[p.id]})

    owner = {i for i, role in mem.items() if role == "owner"}
    actions = []
    for m in ms:
        if m.project_id in owner and m.status in ("SUBMITTED", "VERIFIED"):
            actions.append({"type": "approve", "title": m.title, "project": names[m.project_id], "project_id": m.project_id, "amount_kes": m.amount_minor / 100,
                            "ready": m.status == "VERIFIED"})
        elif m.status == "PAYOUT_FAILED" and m.project_id in owner:
            actions.append({"type": "failed", "title": m.title, "project": names[m.project_id], "project_id": m.project_id, "amount_kes": m.amount_minor / 100})
        elif m.due_at and m.due_at < now and m.status != "PAID" and m.project_id in owner:
            actions.append({"type": "overdue", "title": m.title, "project": names[m.project_id], "project_id": m.project_id, "amount_kes": m.amount_minor / 100})
    fs = db.scalars(select(Funding).where(Funding.project_id.in_(ids or [0]), Funding.user_id == user.id)).all()
    for f in fs:
        if f.status == "pending":
            actions.append({"type": "payment", "title": "Payment waiting", "project": names[f.project_id], "project_id": f.project_id, "amount_kes": f.net_kes / 100, "method": f.method})
    order = {"approve": 0, "failed": 1, "payment": 2, "overdue": 3}
    actions.sort(key=lambda a: (order[a["type"]], -a["amount_kes"]))

    months = _last_months()
    idx = {k: i for i, k in enumerate(months)}
    funded, released = [0.0] * len(months), [0.0] * len(months)
    for f in fs:
        if f.status == "succeeded" and (f.created_at.year, f.created_at.month) in idx:
            funded[idx[(f.created_at.year, f.created_at.month)]] += f.net_kes / 100
    for m in ms:
        if m.status == "PAID" and m.paid_at and (m.paid_at.year, m.paid_at.month) in idx:
            released[idx[(m.paid_at.year, m.paid_at.month)]] += m.amount_minor / 100

    spent = defaultdict(float)
    kinds = {p.id: p.kind for p in ps}
    for m in ms:
        if m.status == "PAID":
            spent[kinds[m.project_id]] += m.amount_minor / 100

    recent = [{"action": e.action, "project": names.get(e.project_id, ""), "project_id": e.project_id, "at": e.created_at.isoformat()}
              for e in db.scalars(select(AuditEvent).where(AuditEvent.project_id.in_(ids or [0])).order_by(AuditEvent.id.desc()).limit(8))]

    bal, rates = commerce._balances(db, user.id), mid_rates()
    wallet = [{"currency": c, "balance": b / 100} for c, b in sorted(bal.items()) if b]
    kes_total = sum(float(rates.get(c, 0)) * b / 100 for c, b in bal.items())
    tot = {k: round(sum(s[k] for s in sm.values()), 2) for k in ("budget_kes", "funded_kes", "escrow_kes", "released_kes", "in_flight_kes")}
    tot["unfunded_kes"] = round(max(0.0, tot["budget_kes"] - tot["funded_kes"]), 2)
    return {"name": user.name, "role": user.role, "totals": tot, "wallet": {"balances": wallet, "kes_total": round(kes_total, 2)}, "projects": projects,
            "actions": actions[:8], "action_count": len(actions),
            "months": {"labels": [_MONTHS[m - 1] for _, m in months], "funded": [round(v, 2) for v in funded], "released": [round(v, 2) for v in released]},
            "by_kind": sorted(({"kind": k, "kes": round(v, 2)} for k, v in spent.items()), key=lambda x: -x["kes"]), "recent": recent}
