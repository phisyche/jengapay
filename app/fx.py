"""Live exchange rates.

Source: the Exchange Rate API open endpoint (https://www.exchangerate-api.com/docs/free). It updates once a day, needs no key, allows
commercial use and caching, forbids redistribution, and requires a visible credit where rates are shown. Rates are reference mid-market
rates, not a bank's executable rate: the spread in app/pricing.py is what protects us from the gap.

Safety rules: a refresh that moves any rate by more than 10% is rejected (bad data); rates older than 72 hours stop FX quotes
(503) instead of quietly using a wrong number; before the first successful fetch the static placeholders are used and flagged.
"""
import asyncio, logging, time
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import config
from .config import settings
from .db import SessionLocal, get_db
from .models import FxRate, User, utcnow
from .security import require_admin
from .util import Err

log = logging.getLogger("jengapay.fx")
URL = "https://open.er-api.com/v6/latest/USD"
MAX_JUMP = Decimal("0.10")
STALE_AFTER = timedelta(hours=72)
ATTRIBUTION = {"text": "Rates by Exchange Rate API", "url": "https://www.exchangerate-api.com"}
r = APIRouter(tags=["fx"])
_cache: dict = {"at": 0.0, "rates": None, "as_of": None, "source": None}


def tracked() -> list[str]:
    return [c for c in settings.fx_currencies if c != "KES"]


def _fetch() -> dict:
    resp = httpx.get(URL, timeout=10, headers={"User-Agent": "JengaPay/1.0"})
    resp.raise_for_status()
    return resp.json()


def parse(data: dict, previous: dict[str, Decimal]) -> dict[str, Decimal]:
    """Provider JSON (units per 1 USD) -> KES per 1 unit, with sanity checks. Raises ValueError on anything odd."""
    if data.get("result") != "success" or not isinstance(data.get("rates"), dict):
        raise ValueError("provider did not return rates")
    rates = data["rates"]
    try:
        kes = Decimal(str(rates["KES"]))
        out = {c: (kes / Decimal(str(rates[c]))).quantize(Decimal("0.000001")) for c in tracked()}
    except (KeyError, ArithmeticError, ValueError) as e:
        raise ValueError(f"missing or bad rate: {e}")
    if not Decimal(20) < kes < Decimal(1000):
        raise ValueError(f"implausible KES per USD: {kes}")
    for c, v in out.items():
        old = previous.get(c)
        if v <= 0 or (old and abs(v - old) / old > MAX_JUMP):
            raise ValueError(f"{c} moved from {old} to {v}: more than {MAX_JUMP:.0%}, not accepted")
    return out


def latest(db: Session) -> tuple[dict[str, Decimal], datetime | None, str | None]:
    ids = select(func.max(FxRate.id)).group_by(FxRate.ccy)
    rows = db.scalars(select(FxRate).where(FxRate.id.in_(ids))).all()
    if not rows:
        return {}, None, None
    newest = max(rows, key=lambda x: x.id)
    return ({x.ccy: Decimal(x.rate_ppm) / 1_000_000 for x in rows}, min(x.fetched_at for x in rows), newest.source)


def refresh(db: Session, fetch=None) -> dict:
    prev, _, _ = latest(db)
    data = (fetch or _fetch)()
    new = parse(data, prev)
    pts = data.get("time_last_update_unix")
    pts = datetime.fromtimestamp(pts, timezone.utc).replace(tzinfo=None) if isinstance(pts, (int, float)) else None
    now = utcnow()
    for c, v in new.items():
        db.add(FxRate(ccy=c, rate_ppm=int(v * 1_000_000), source="er-api", provider_ts=pts, fetched_at=now))
    db.commit()
    _cache["at"] = 0.0
    return {c: float(v) for c, v in new.items()}


def _source():
    if time.time() - _cache["at"] > 60:
        with SessionLocal() as db:
            rates, as_of, src = latest(db)
        _cache.update(at=time.time(), rates=rates or None, as_of=as_of, source=src)
    rates, as_of = _cache["rates"], _cache["as_of"]
    if not rates:
        return None   # nothing fetched yet: static placeholders, flagged by status()
    if utcnow() - as_of > STALE_AFTER:
        raise Err(503, "Exchange rates are being refreshed. Try again in a few minutes.")
    return {**rates, "KES": Decimal(1)}


def install():
    if settings.fx_provider == "live":
        config.rate_source = _source


def status() -> dict:
    if settings.fx_provider != "live":
        return {"source": "static", "as_of": None, "age_hours": None, "fresh": False, "attribution": None}
    _source_safe()
    as_of = _cache["as_of"]
    age = (utcnow() - as_of).total_seconds() / 3600 if as_of else None
    live = bool(_cache["rates"])
    return {"source": (_cache["source"] if live else "static"), "as_of": as_of and as_of.isoformat() + "Z", "age_hours": age and round(age, 1),
            "fresh": bool(live and age is not None and age <= 30), "attribution": ATTRIBUTION if live and _cache["source"] == "er-api" else None}


def _source_safe():
    try:
        _source()
    except Err:
        pass


async def loop():
    """Refresh on a schedule. The provider updates daily, so every 6 hours is plenty and far inside its rate limit."""
    await asyncio.sleep(2)
    while True:
        try:
            def once():
                with SessionLocal() as db:
                    _, as_of, _ = latest(db)
                    if as_of and utcnow() - as_of < timedelta(minutes=settings.fx_refresh_minutes):
                        return False   # a recent deploy already fetched: do not hammer the provider
                    refresh(db)
                    return True
            if await asyncio.to_thread(once):
                log.info("fx rates refreshed")
        except Exception as e:   # never let a bad feed kill the loop
            log.warning("fx refresh failed: %s", e)
        await asyncio.sleep(max(settings.fx_refresh_minutes, 15) * 60)


# ---------------- admin ----------------
@r.get("/admin/fx")
def admin_fx(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    rates, as_of, src = latest(db)
    hist = db.scalars(select(FxRate).order_by(FxRate.id.desc()).limit(24)).all()
    return {"provider": settings.fx_provider, **status(), "current": {c: float(v) for c, v in sorted(rates.items())} or {c: float(v) for c, v in config.mid_rates().items() if c != "KES"},
            "history": [{"ccy": h.ccy, "rate": h.rate_ppm / 1e6, "source": h.source, "at": h.fetched_at.isoformat() + "Z"} for h in hist]}


@r.post("/admin/fx/refresh")
def admin_refresh(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    if settings.fx_provider != "live":
        raise HTTPException(409, "The live feed is off (FX_PROVIDER is not 'live')")
    _, as_of, _ = latest(db)
    if as_of and utcnow() - as_of < timedelta(minutes=2):
        raise HTTPException(429, "Rates were just refreshed")
    try:
        return refresh(db)
    except (ValueError, httpx.HTTPError) as e:
        db.rollback()
        raise HTTPException(502, f"Could not refresh rates: {e}")


class ManualRate(BaseModel):
    currency: str = Field(min_length=3, max_length=3)
    kes_per_unit: float = Field(gt=0)


@r.post("/admin/fx/manual")
def admin_manual(body: ManualRate, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    """Escape hatch for a provider outage. Same 10% guard; the next successful refresh replaces it."""
    from . import services as svc
    c = body.currency.upper()
    prev, _, _ = latest(db)
    if c not in tracked() or c not in prev:
        raise HTTPException(422, f"Only live-tracked currencies can be set: {', '.join(tracked())}")
    new = Decimal(str(body.kes_per_unit)).quantize(Decimal("0.000001"))
    if abs(new - prev[c]) / prev[c] > MAX_JUMP:
        raise HTTPException(422, "That is more than 10% away from the current rate")
    db.add(FxRate(ccy=c, rate_ppm=int(new * 1_000_000), source="manual", fetched_at=utcnow()))
    svc.audit(db, None, admin.id, "fx_manual", currency=c, rate=str(new), previous=str(prev[c]))
    db.commit()
    _cache["at"] = 0.0
    return {"currency": c, "kes_per_unit": float(new)}
