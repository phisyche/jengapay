"""What we charge, in one place. Quotes, the wallet, partner commission defaults and the landing calculator all read from here.

Defaults come from config (env). An admin edit (Treasury > Pricing) is stored in app_settings and wins. Existing quotes keep the
numbers they were made with.

WHY THESE DEFAULTS (a starting point, not a final answer: check each against your real contracts before launch)
- FX spread 0.70% off mid-market, always against the customer. Reference mid-market rates are daily, so this also absorbs the gap
  to what a bank will actually give us.
- Payment fee by method, on top of the spread. Each must cover what the rail costs us plus a margin:
    bank transfer 0.75%   cheapest rail for us, so the cheapest for the customer
    M-Pesa        0.90%   Safaricom charges merchants on collections (I assumed about 0.5%, confirm against your tariff)
    card          3.50%   card acquiring in Kenya typically costs 2.5% to 3.5% (ASSUMED): below that we lose money on every card payment
    wallet        0.50%   money is already with us; this covers the exchange and handling only
  All-in for the customer: about 1.5% by bank, 4.2% by card, versus a global average of about 6.4% (World Bank).
- Partner store commission 2.5% of each payout, paid by the store out of the sale. A signed agreement decides the real number per store.
"""
import json
import time

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from . import fx
from .config import mid_rates, settings
from .db import SessionLocal, get_db
from .models import AppSetting, User, utcnow
from .security import require_admin

r = APIRouter(tags=["pricing"])
METHODS = ("bank", "mpesa_paybill", "mpesa_stk", "card", "wallet")
_cache: dict = {"at": 0.0, "v": None}


def defaults() -> dict:
    return {"fx_spread_bps": settings.fx_spread_bps, "default_fee_bps": settings.fee_bps, "method_fee_bps": {m: settings.method_fee_bps.get(m, settings.fee_bps) for m in METHODS},
            "partner_commission_bps": settings.partner_commission_bps}


def get() -> dict:
    if time.time() - _cache["at"] > 30:
        v = defaults()
        with SessionLocal() as db:
            row = db.get(AppSetting, "pricing")
            if row:
                o = json.loads(row.value)
                v["method_fee_bps"] = {**v["method_fee_bps"], **o.pop("method_fee_bps", {})}
                v.update(o)
        _cache.update(at=time.time(), v=v)
    return _cache["v"]


def spread_bps() -> int:
    return get()["fx_spread_bps"]


def fee_bps(method: str) -> int:
    p = get()
    return p["method_fee_bps"].get(method, p["default_fee_bps"])


def public_view() -> dict:
    st = fx.status()
    return {"rates_to_kes": {c: float(v) for c, v in mid_rates().items() if c != "KES"}, "spread_bps": spread_bps(),
            "fee_bps": {m: fee_bps(m) for m in ("bank", "mpesa_paybill", "card")}, "source": st["source"], "as_of": st["as_of"],
            "attribution": st["attribution"], "indicative": True}


class PricingIn(BaseModel):
    fx_spread_bps: int = Field(ge=0, le=500)
    default_fee_bps: int = Field(ge=0, le=1000)
    method_fee_bps: dict[str, int]
    partner_commission_bps: int = Field(ge=0, le=2500)


@r.get("/admin/pricing")
def admin_get(admin: User = Depends(require_admin)):
    return {"current": get(), "defaults": defaults(), "global_average_cost_pct": 6.4}


@r.put("/admin/pricing")
def admin_put(body: PricingIn, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    from fastapi import HTTPException
    from . import services as svc
    bad = [m for m, v in body.method_fee_bps.items() if m not in METHODS or not 0 <= v <= 1000]
    if bad:
        raise HTTPException(422, f"Unknown method or fee out of range (0 to 1000 bps): {', '.join(bad)}")
    before = get()
    row = db.get(AppSetting, "pricing") or AppSetting(key="pricing", value="{}")
    row.value, row.updated_by, row.updated_at = json.dumps(body.model_dump()), admin.id, utcnow()
    db.add(row)
    svc.audit(db, None, admin.id, "pricing_changed", before=before, after=body.model_dump())
    db.commit()
    _cache["at"] = 0.0
    return get()
