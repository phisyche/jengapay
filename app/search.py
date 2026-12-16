"""Global search. Scoped to what the caller may see; every word must match somewhere (AND), ranked by field weight,
prefix and exact-match bonuses. Works the same on SQLite and Postgres (LIKE, escaped), no extensions needed."""
import re

from fastapi import APIRouter, Depends, Query
from sqlalchemy import String, cast, func, or_, select
from sqlalchemy.orm import Session

from .db import get_db
from .models import Evidence, Funding, Milestone, Project, ProjectMember, UnmatchedPayment, User, Vendor
from .security import current_user

r = APIRouter()
STOP = {"the", "a", "an", "of", "for", "to", "in", "kes", "ksh", "sh"}


def tokens(q: str) -> list[str]:
    ts = [t for t in re.split(r"[^\w.+@-]+", re.sub(r"(?<=\d),(?=\d{3})", "", q.lower())) if t]
    keep = [t for t in ts if t not in STOP]
    return (keep or ts)[:6]


def _like(tok: str) -> str:
    return "%" + tok.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"


def _match(cols, toks):
    """SQL filter: every token appears in at least one column."""
    return [or_(*[func.lower(cast(c, String)).like(_like(t), escape="\\") for c in cols]) for t in toks]


def _score(fields: list[tuple[str, float]], toks: list[str]) -> float:
    """fields = (text, weight). All tokens must hit; word-start and whole-field matches score higher."""
    total = 0.0
    for t in toks:
        best = 0.0
        for text, w in fields:
            low = (text or "").lower()
            if t not in low:
                continue
            bonus = 1.0
            if low == t:
                bonus = 3.0
            elif low.startswith(t):
                bonus = 2.0
            elif re.search(r"(^|[\s/_-])" + re.escape(t), low):
                bonus = 1.5
            best = max(best, w * bonus)
        if best == 0:
            return 0.0
        total += best
    return total


@r.get("/search")
def search(q: str = Query(min_length=1, max_length=80), limit: int = Query(6, ge=1, le=12), user: User = Depends(current_user), db: Session = Depends(get_db)):
    toks = tokens(q.strip())
    if not toks:
        return {"q": q, "results": []}
    admin = user.role == "admin"
    mine = [pm.project_id for pm in db.scalars(select(ProjectMember).where(ProjectMember.user_id == user.id))]
    scope = None if admin else Project.id.in_(mine or [0])
    out: list[dict] = []

    def add(kind, id_, title, sub, score, **route):
        if score > 0:
            out.append({"type": kind, "id": id_, "title": title, "sub": sub, "score": round(score, 2), **route})

    # projects (+ numeric budget match)
    pq = select(Project).where(*_match([Project.name, Project.description, Project.county, Project.kind], toks))
    if scope is not None:
        pq = pq.where(scope)
    for p in db.scalars(pq.limit(80)):
        add("project", p.id, p.name, f"{p.kind.replace('_', ' ')}{' · ' + p.county if p.county else ''}", _score([(p.name, 5), (p.county or "", 2), (p.kind.replace("_", " "), 2), (p.description or "", 1)], toks), project_id=p.id)
    # milestones
    mq = select(Milestone, Project).join(Project, Project.id == Milestone.project_id).where(*_match([Milestone.title, Milestone.status], toks))
    if scope is not None:
        mq = mq.where(scope)
    for m, p in db.execute(mq.limit(80)):
        add("milestone", m.id, m.title, f"{p.name} · KES {m.amount_minor // 100:,} · {m.status.replace('_', ' ').lower()}", _score([(m.title, 4), (m.status.replace("_", " "), 1)], toks), project_id=p.id)
    # amounts: "50000" finds milestones and fundings of exactly that amount
    for t in toks:
        if t.isdigit() and len(t) >= 4:
            amt = int(t) * 100
            aq = select(Milestone, Project).join(Project, Project.id == Milestone.project_id).where(Milestone.amount_minor == amt)
            if scope is not None:
                aq = aq.where(scope)
            for m, p in db.execute(aq.limit(10)):
                add("milestone", m.id, m.title, f"{p.name} · KES {m.amount_minor // 100:,}", 6, project_id=p.id)
    # vendors (verified ones are public to signed-in users)
    vq = select(Vendor).where(*_match([Vendor.name, Vendor.category, Vendor.county], toks))
    if not admin:
        vq = vq.where(or_(Vendor.status == "verified", Vendor.user_id == user.id))
    for v in db.scalars(vq.limit(60)):
        add("vendor", v.id, v.name, f"{v.category}{' · ' + v.county if v.county else ''}{'' if v.status == 'verified' else ' · ' + v.status}", _score([(v.name, 5), (v.category, 3), (v.county or "", 2)], toks), vendor_id=v.id)
    # fundings: by reference, receipt, phone (own, or any for admin)
    fq = select(Funding).where(*_match([Funding.provider_ref, Funding.receipt, Funding.payer_phone, Funding.proof_ref, Funding.note], toks))
    if scope is not None:
        fq = fq.where(Funding.project_id.in_(mine or [0]))
    for f in db.scalars(fq.order_by(Funding.id.desc()).limit(40)):
        add("payment", f.id, f.receipt or f.provider_ref or f"Payment {f.id}", f"KES {f.gross_kes // 100:,} · {f.method.replace('_', ' ')} · {f.status}", _score([(f.receipt or "", 5), (f.provider_ref or "", 5), (f.proof_ref or "", 4), (f.payer_phone or "", 3), (f.note or "", 1)], toks), project_id=f.project_id)
    # evidence notes
    eq = select(Evidence, Milestone).join(Milestone, Milestone.id == Evidence.milestone_id).where(*_match([Evidence.note], toks))
    if scope is not None:
        eq = eq.where(Milestone.project_id.in_(mine or [0]))
    for e, m in db.execute(eq.limit(30)):
        add("evidence", e.id, (e.note or "")[:70], f"{e.kind} on {m.title}", _score([(e.note or "", 2)], toks), project_id=m.project_id)
    # people: admin sees everyone; others only people on their projects
    uq = select(User).where(*_match([User.name, User.email, User.phone, User.country], toks))
    if not admin:
        peers = [pm.user_id for pm in db.scalars(select(ProjectMember).where(ProjectMember.project_id.in_(mine or [0])))]
        uq = select(User).where(User.id.in_(peers or [0]), *_match([User.name], toks))
    for u in db.scalars(uq.limit(40)):
        add("person", u.id, u.name, (u.email if admin else u.role), _score([(u.name, 5), (u.email if admin else "", 3), (u.phone or "" if admin else "", 3), (u.country or "", 1)], toks), user_id=u.id)
    if admin:
        for x in db.scalars(select(UnmatchedPayment).where(*_match([UnmatchedPayment.receipt, UnmatchedPayment.bill_ref, UnmatchedPayment.msisdn], toks)).limit(20)):
            add("stray", x.id, x.receipt, f"Unmatched · KES {x.amount_minor // 100:,} · {x.status}", _score([(x.receipt, 5), (x.bill_ref or "", 3), (x.msisdn or "", 3)], toks))
    out.sort(key=lambda x: -x["score"])
    seen, per, res = set(), {}, []
    for x in out:
        k = (x["type"], x["id"])
        if k in seen or per.get(x["type"], 0) >= limit:
            continue
        seen.add(k)
        per[x["type"]] = per.get(x["type"], 0) + 1
        res.append(x)
    return {"q": q, "results": res[:40]}
