import asyncio, json, uuid
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, EmailStr, Field, field_validator
from sqlalchemy import case, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from datetime import timedelta
from .util import check_password, minor
from . import commerce, fx, pricing, public, services as svc
from .extra import r as extra_router
from .mpesa import r as mpesa_router
from .realtime import hub
from .config import mid_rates, settings
from . import migrate
from .db import SessionLocal, get_db
from .models import utcnow, AuditEvent, Evidence, Funding, Milestone, Payout, Project, ProjectMember, User, Vendor
from .security import current_user, hash_password, make_token, require_admin, verify_webhook


@asynccontextmanager
async def lifespan(app: FastAPI):
    if settings.env == "prod" and (settings.jwt_secret.startswith("dev-") or settings.webhook_secret.startswith("dev-")
                                   or settings.admin_password == "change-me-now"
                                   or settings.mpesa_callback_token.startswith("dev-")):
        raise RuntimeError("Refusing to start in prod with default secrets")
    hub.attach(asyncio.get_running_loop())
    migrate.run()  # fresh DB: Alembic; pre-Alembic DB: add missing parts, stamp; else upgrade
    with SessionLocal() as db:
        commerce.backfill_invoices(db)
        db.commit()
    with SessionLocal() as db:
        if not db.scalar(select(User).where(User.email == settings.admin_email)):
            db.add(User(email=settings.admin_email, name="Admin", role="admin", kyc_status="verified",
                        password_hash=hash_password(settings.admin_password)))
            db.commit()
    if settings.demo_seed:
        from .seed import seed_demo
        with SessionLocal() as db:
            seed_demo(db)
            from .seed import seed_partners
            seed_partners(db)
    from .messaging import loop as _msg_loop
    task = asyncio.create_task(_msg_loop()) if settings.messenger_loop else None
    fx.install()
    fx_task = asyncio.create_task(fx.loop()) if settings.fx_provider == "live" else None
    yield
    for t in (task, fx_task):
        if t:
            t.cancel()


app = FastAPI(title="JengaPay API", version="0.2.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_methods=["*"], allow_headers=["*"])
app.include_router(extra_router)
app.include_router(mpesa_router)
from .crud import r as crud_router
app.include_router(crud_router)
app.include_router(commerce.r)
app.include_router(public.r)
app.include_router(fx.r)
app.include_router(pricing.r)
from .files import r as files_router, safe_url
app.include_router(files_router)
from .kyc import r as kyc_router
app.include_router(kyc_router)
from .messaging import r as messaging_router
app.include_router(messaging_router)
from .search import r as search_router
from .home import r as home_router
app.include_router(search_router)
app.include_router(home_router)
from .twofa import r as twofa_router
app.include_router(twofa_router)
if settings.daraja_sim:
    from .daraja_sim import r as sim_router
    app.include_router(sim_router)
from . import ops
ops.setup(app)


@app.exception_handler(svc.Err)
async def err_handler(request: Request, e: svc.Err):
    return JSONResponse({"detail": e.msg}, status_code=e.status)


# ---------- schemas ----------
class RegisterIn(BaseModel):
    email: EmailStr
    name: str = Field(min_length=2, max_length=120)
    password: str = Field(min_length=10, max_length=128)
    role: str = Field(default="diaspora", pattern="^(diaspora|vendor|inspector|family)$")
    country: str | None = Field(default=None, min_length=2, max_length=2)

    _pw = field_validator("password")(check_password)


class LoginIn(BaseModel):
    email: EmailStr
    password: str


class QuoteIn(BaseModel):
    currency: str = Field(min_length=3, max_length=3)
    amount: float = Field(gt=0)
    method: str = Field(default="card", max_length=16)


class ProjectIn(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    kind: str = Field(pattern="^(house_build|business_startup|farming|service|land|school_fees|medical|voucher|goods|other)$")
    description: str | None = None
    county: str | None = None
    budget_kes: float = Field(gt=0)
    require_inspector: bool = False
    require_receipt: bool = False
    staged: bool = False
    duration_days: int | None = Field(default=None, ge=1, le=1825)


class VendorIn(BaseModel):
    name: str = Field(min_length=2, max_length=160)
    category: str
    payout_type: str = Field(pattern="^(paybill|till|phone|bank)$")
    payout_account: str = Field(min_length=3, max_length=40)
    payout_reference: str | None = None
    kra_pin: str | None = None
    county: str | None = None


class MilestoneIn(BaseModel):
    title: str = Field(min_length=2, max_length=200)
    vendor_id: int
    amount_kes: float = Field(gt=0)
    due_in_days: int | None = Field(default=None, ge=1, le=1825)


class EvidenceIn(BaseModel):
    url: str = Field(min_length=8, max_length=500)

    @field_validator("url")
    @classmethod
    def _url(cls, v):
        return safe_url(v)

    note: str | None = None
    kind: str = Field(default="photo", pattern="^(photo|receipt|delivery_note|voucher)$")
    lat: float | None = Field(default=None, ge=-90, le=90)
    lon: float | None = Field(default=None, ge=-180, le=180)


class ReasonIn(BaseModel):
    reason: str = Field(min_length=3, max_length=300)


class InspectorIn(BaseModel):
    email: EmailStr


class FundingWebhook(BaseModel):
    provider_ref: str
    status: str = Field(pattern="^(succeeded|failed)$")
    amount_minor: int | None = None
    currency: str | None = None


class PayoutWebhook(BaseModel):
    provider_ref: str
    status: str = Field(pattern="^(succeeded|failed)$")
    reason: str | None = None


def user_out(u: User):
    return {"id": u.id, "email": u.email, "name": u.name, "role": u.role, "kyc_status": u.kyc_status, "phone": u.phone, "country": u.country}


def ms_outs(db, ms: list[Milestone]) -> list[dict]:
    """Milestone views with evidence/receipt counts and vendors fetched in 3 queries for the whole list."""
    ids = [m.id for m in ms]
    ev = {i: (n, rc) for i, n, rc in db.execute(select(Evidence.milestone_id, func.count(), func.sum(case((Evidence.kind.in_(("receipt", "delivery_note", "voucher")), 1), else_=0)))
                                               .where(Evidence.milestone_id.in_(ids)).group_by(Evidence.milestone_id))} if ids else {}
    vs = {v.id: v for v in db.scalars(select(Vendor).where(Vendor.id.in_({m.vendor_id for m in ms})))} if ms else {}
    now = utcnow()
    return [{"id": m.id, "title": m.title, "vendor_id": m.vendor_id, "vendor": vs[m.vendor_id].name if m.vendor_id in vs else None,
             "vendor_category": vs[m.vendor_id].category if m.vendor_id in vs else None, "amount_kes": m.amount_minor / 100, "status": m.status,
             "evidence_count": ev.get(m.id, (0, 0))[0], "attempt": m.attempt, "receipts": int(ev.get(m.id, (0, 0))[1] or 0),
             "due_at": m.due_at and m.due_at.isoformat() + "Z", "paid_at": m.paid_at and m.paid_at.isoformat() + "Z",
             "overdue": bool(m.due_at and m.due_at < now and m.status not in ("PAID", "PAYOUT_PENDING"))} for m in ms]


def ms_out(db, m: Milestone):
    return ms_outs(db, [m])[0]


def quote_out(q):
    return {"quote_id": q.id, "method": q.method, "currency": q.source_ccy, "send_amount": q.source_minor / 100, "fee": q.fee_source_minor / 100,
            "mid_rate": q.mid_rate_ppm / 1e6, "customer_rate": q.rate_ppm / 1e6, "recipient_gets_kes": q.net_kes / 100,
            "fee_kes": q.fee_kes / 100, "expires_at": q.expires_at.isoformat() + "Z"}


def funding_out(f: Funding):
    ins = None
    if f.method == "mpesa_paybill":
        ins = {"paybill": settings.mpesa_shortcode or "000000", "account": f.provider_ref, "amount": f.source_minor / 100}
    elif f.method == "bank":
        ins = {**{k: v for k, v in settings.bank_instructions.items() if v}, "reference": f.provider_ref, "amount": f.source_minor / 100, "currency": f.source_ccy}
    return {"id": f.id, "project_id": f.project_id, "status": f.status, "checkout_url": f.checkout_url, "provider_ref": f.provider_ref,
            "send_amount": f.source_minor / 100, "currency": f.source_ccy, "net_kes": f.net_kes / 100, "method": f.method,
            "receipt": f.receipt, "phone": f.payer_phone, "note": f.note, "instructions": ins}


# ---------- auth ----------
@app.post("/auth/register", status_code=201)
def register(body: RegisterIn, db: Session = Depends(get_db)):
    u = User(email=body.email.lower(), name=body.name, role=body.role, country=body.country and body.country.upper(),
             password_hash=hash_password(body.password))
    db.add(u)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Email already registered")
    return {"user": user_out(u), "token": make_token(u)}


@app.post("/auth/login")
def login(body: LoginIn, db: Session = Depends(get_db)):
    from . import twofa
    return twofa.login(body.email, body.password, db)


@app.get("/me")
def me(user: User = Depends(current_user)):
    return user_out(user)


# ---------- FX ----------
@app.get("/fx/currencies")
def currencies():
    return {"currencies": sorted(mid_rates())}


@app.post("/fx/quote")
def fx_quote(body: QuoteIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    q = svc.make_quote(db, user, body.currency, minor(body.amount), body.method)
    db.commit()
    return quote_out(q)


# ---------- vendors ----------
@app.post("/vendors", status_code=201)
def create_vendor(body: VendorIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    v = Vendor(**body.model_dump(), user_id=user.id if user.role == "vendor" else None)
    db.add(v)
    db.commit()
    return {"id": v.id, "status": v.status}


@app.get("/vendors")
def list_vendors(category: str | None = None, db: Session = Depends(get_db), user: User = Depends(current_user)):
    q = select(Vendor).where(Vendor.status == "verified")
    if category:
        q = q.where(Vendor.category == category)
    return [{"id": v.id, "name": v.name, "category": v.category, "county": v.county, "payout_type": v.payout_type} for v in db.scalars(q)]


@app.post("/admin/vendors/{vendor_id}/verify")
def verify_vendor(vendor_id: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    v = db.get(Vendor, vendor_id)
    if not v:
        raise HTTPException(404, "Vendor not found")
    v.status = "verified"
    svc.audit(db, None, admin.id, "vendor_verified", vendor_id=v.id)
    svc.notify(db, [v.user_id], "vendor", "Your business was verified", "You can now be chosen for milestones and receive payments.")
    db.commit()
    return {"id": v.id, "status": v.status}


@app.post("/admin/users/{user_id}/kyc")
def verify_kyc(user_id: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    u = db.get(User, user_id)
    if not u:
        raise HTTPException(404, "User not found")
    u.kyc_status = "verified"
    svc.audit(db, None, admin.id, "kyc_verified", user_id=u.id)
    svc.notify(db, [u.id], "kyc", "Identity verified", "Your sending limits have been raised.")
    db.commit()
    return user_out(u)


@app.get("/admin/reconcile")
def reconcile(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    return svc.reconcile(db)


# ---------- projects ----------
@app.post("/projects", status_code=201)
def create_project(body: ProjectIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if user.role not in ("diaspora", "admin"):
        raise HTTPException(403, "Only senders can create projects")
    p = Project(owner_id=user.id, name=body.name, kind=body.kind, description=body.description, county=body.county,
                budget_minor=minor(body.budget_kes), require_inspector=body.require_inspector,
                require_receipt=body.require_receipt, staged=body.staged)
    db.add(p)
    db.flush()
    commerce.set_duration(p, body.duration_days)
    db.add(ProjectMember(project_id=p.id, user_id=user.id, role="owner"))
    svc.audit(db, p.id, user.id, "project_created", name=p.name)
    db.commit()
    return {"id": p.id, **svc.summary(db, p)}


@app.get("/projects")
def list_projects(user: User = Depends(current_user), db: Session = Depends(get_db)):
    q = select(Project) if user.role == "admin" else select(Project).join(ProjectMember, ProjectMember.project_id == Project.id).where(ProjectMember.user_id == user.id)
    ps = db.scalars(q).all()
    sums = svc.summaries(db, ps)
    return [{"id": p.id, "name": p.name, "kind": p.kind, "county": p.county, **sums[p.id]} for p in ps]


@app.get("/projects/{pid}")
def get_project(pid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = svc.get_project(db, user, pid)
    ms = db.scalars(select(Milestone).where(Milestone.project_id == pid).order_by(Milestone.id)).all()
    return {"id": p.id, "name": p.name, "kind": p.kind, "county": p.county, "require_inspector": p.require_inspector, "require_receipt": p.require_receipt, "staged": p.staged,
            "description": p.description, "owner": db.get(User, p.owner_id).name, "summary": svc.summary(db, p),
            "timeline": commerce.timeline_info(p, bool(ms) and all(m.status == "PAID" for m in ms)), "milestones": ms_outs(db, ms), "my_role": svc.member_role(db, user, pid)}


@app.post("/projects/{pid}/inspectors", status_code=201)
def add_inspector(pid: int, body: InspectorIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = svc.get_project(db, user, pid, ("owner",))
    insp = db.scalar(select(User).where(User.email == body.email.lower(), User.role == "inspector"))
    if not insp:
        raise HTTPException(404, "No inspector account with that email")
    db.add(ProjectMember(project_id=p.id, user_id=insp.id, role="inspector"))
    svc.audit(db, p.id, user.id, "inspector_added", inspector_id=insp.id)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Already a member")
    return {"ok": True}


@app.get("/projects/{pid}/timeline")
def timeline(pid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    svc.get_project(db, user, pid)
    ev = db.scalars(select(AuditEvent).where(AuditEvent.project_id == pid).order_by(AuditEvent.id.desc()).limit(200))
    return [{"at": e.created_at.isoformat() + "Z", "action": e.action, "detail": json.loads(e.detail or "{}")} for e in ev]


@app.post("/projects/{pid}/fund", status_code=201)
def fund(pid: int, body: dict, idempotency_key: str = Header(..., min_length=8, max_length=80),
         user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = svc.get_project(db, user, pid, ("owner",))
    if "quote_id" not in body:
        raise HTTPException(422, "quote_id required")
    f = svc.start_funding(db, user, p, body["quote_id"], idempotency_key, str(body.get("method") or "card"), body.get("phone"))
    db.commit()
    if f.method == "mpesa_stk":
        f = svc.dispatch_stk(db, f.id)
        if f.status == "failed":
            raise HTTPException(502, "We could not reach M-Pesa. Check the number and try again.")
    return funding_out(f)


@app.post("/projects/{pid}/milestones", status_code=201)
def add_milestone(pid: int, body: MilestoneIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p = svc.get_project(db, user, pid, ("owner",))
    m = svc.create_milestone(db, user, p, body.title, body.vendor_id, minor(body.amount_kes))
    if body.due_in_days:
        m.due_at = utcnow() + timedelta(days=body.due_in_days)
    db.commit()
    return ms_out(db, m)


# ---------- milestone actions ----------
def _ms(db, user, mid, roles, lock=False):
    m = db.get(Milestone, mid)
    if not m:
        raise svc.Err(404, "Milestone not found")
    p = svc.get_project(db, user, m.project_id, roles, lock=lock)
    return p, m


@app.post("/milestones/{mid}/evidence", status_code=201)
def add_evidence(mid: int, body: EvidenceIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    m = db.get(Milestone, mid)
    if not m:
        raise HTTPException(404, "Milestone not found")
    e = svc.add_evidence(db, user, m, body.url, body.note, body.lat, body.lon, body.kind)
    db.commit()
    return {"id": e.id, "milestone_status": m.status}


@app.post("/milestones/{mid}/verify")
def verify(mid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p, m = _ms(db, user, mid, ("inspector",))
    svc.verify_milestone(db, user, m)
    db.commit()
    return ms_out(db, m)


@app.post("/milestones/{mid}/reject")
def reject(mid: int, body: ReasonIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    p, m = _ms(db, user, mid, ("owner", "inspector"))
    svc.reject_milestone(db, user, m, body.reason)
    db.commit()
    return ms_out(db, m)


@app.post("/milestones/{mid}/approve")
def approve(mid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    m0 = db.get(Milestone, mid)
    if not m0:
        raise HTTPException(404, "Milestone not found")
    p = svc.get_project(db, user, m0.project_id, ("owner",), lock=True)
    m = db.get(Milestone, mid)
    po = svc.approve_milestone(db, user, p, m)
    db.commit()
    svc.dispatch_payout(db, po.id)
    db.refresh(m)
    return ms_out(db, m)


@app.post("/milestones/{mid}/retry-payout")
def retry(mid: int, user: User = Depends(current_user), db: Session = Depends(get_db)):
    m0 = db.get(Milestone, mid)
    if not m0:
        raise HTTPException(404, "Milestone not found")
    p = svc.get_project(db, user, m0.project_id, ("owner",), lock=True)
    m = db.get(Milestone, mid)
    po = svc.retry_payout(db, user, p, m)
    db.commit()
    svc.dispatch_payout(db, po.id)
    db.refresh(m)
    return ms_out(db, m)


# ---------- webhooks (HMAC-signed) ----------
async def _signed(request: Request) -> bytes:
    raw = await request.body()
    if not verify_webhook(raw, request.headers.get("x-signature")):
        raise HTTPException(401, "Bad signature")
    return raw


@app.post("/webhooks/funding")
async def funding_webhook(request: Request, db: Session = Depends(get_db)):
    body = FundingWebhook.model_validate_json(await _signed(request))
    f = svc.confirm_funding(db, body.provider_ref, body.status == "succeeded", body.amount_minor, body.currency)
    db.commit()
    return {"status": f.status}


@app.post("/webhooks/payout")
async def payout_webhook(request: Request, db: Session = Depends(get_db)):
    body = PayoutWebhook.model_validate_json(await _signed(request))
    po = db.scalar(select(Payout).where(Payout.provider_ref == body.provider_ref))
    if not po:
        raise HTTPException(404, "Unknown payout reference")
    svc.settle_payout(db, po, body.status == "succeeded", body.provider_ref, body.reason)
    db.commit()
    return {"status": po.status}


# ---------- dev helpers (disabled outside dev) ----------
@app.post("/dev/simulate-funding/{provider_ref}")
def simulate_funding(provider_ref: str, ok: bool = Query(True), user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not (settings.demo or settings.env == "dev"):
        raise HTTPException(404)
    f = db.scalar(select(Funding).where(Funding.provider_ref == provider_ref))
    if not f or (f.user_id != user.id and user.role != "admin"):
        raise HTTPException(404, "Unknown reference")
    rc = "S" + uuid.uuid4().hex[:9].upper() if f.method.startswith("mpesa") else None
    svc.confirm_funding(db, provider_ref, ok, f.source_minor, f.source_ccy, receipt=rc, note=None if ok or f.method != "mpesa_stk" else "Request cancelled by user")
    db.commit()
    return {"status": f.status}


@app.post("/dev/simulate-payout/{provider_ref}")
def simulate_payout(provider_ref: str, ok: bool = Query(True), admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    if not (settings.demo or settings.env == "dev"):
        raise HTTPException(404)
    po = db.scalar(select(Payout).where(Payout.provider_ref == provider_ref))
    if not po:
        raise HTTPException(404, "Unknown reference")
    svc.settle_payout(db, po, ok, provider_ref, None if ok else "simulated failure")
    db.commit()
    return {"status": po.status}


@app.get("/health")
def health(db: Session = Depends(get_db)):
    db.execute(select(1))
    return {"ok": True, "demo": settings.demo}


WEB = Path(__file__).resolve().parent.parent / "web"
if WEB.exists():
    app.mount("/app", StaticFiles(directory=WEB, html=True), name="web")

