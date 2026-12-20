from datetime import timedelta
from decimal import Decimal

import pytest
from sqlalchemy import select

from app import config, fx, pricing
from app.db import SessionLocal
from app.models import FxRate, utcnow
from app.util import Err
from .test_flow import uid

GOOD = {"result": "success", "time_last_update_unix": 1766000000, "rates": {"KES": 129.0, "USD": 1, "AED": 3.6725, "SAR": 3.75, "QAR": 3.64, "GBP": 0.75, "EUR": 0.86}}


@pytest.fixture()
def live(c, monkeypatch):
    """Switch the app to the live-rate path for one test, with a clean rate table and nothing real fetched."""
    with SessionLocal() as db:
        db.query(FxRate).delete()
        db.commit()
    monkeypatch.setattr(fx.settings, "fx_provider", "live")
    monkeypatch.setattr(config, "rate_source", fx._source)
    fx._cache.update(at=0.0, rates=None, as_of=None, source=None)
    yield
    with SessionLocal() as db:
        db.query(FxRate).delete()
        db.commit()
    fx._cache.update(at=0.0, rates=None, as_of=None, source=None)


def test_parse_converts_to_kes_per_unit_and_rejects_bad_data():
    out = fx.parse(GOOD, {})
    assert out["USD"] == Decimal("129.000000") and abs(out["AED"] - Decimal(129) / Decimal("3.6725")) < Decimal("0.000001")
    assert abs(out["GBP"] - Decimal(129) / Decimal("0.75")) < Decimal("0.000001")
    for bad in ({"result": "error"}, {**GOOD, "rates": {"USD": 1}}, {**GOOD, "rates": {**GOOD["rates"], "KES": 5}}, {**GOOD, "rates": {**GOOD["rates"], "AED": 0}}):
        with pytest.raises((ValueError, ZeroDivisionError, ArithmeticError)):
            fx.parse(bad, {})
    with pytest.raises(ValueError):   # a 25% jump from the last good rate is not believed
        fx.parse({**GOOD, "rates": {**GOOD["rates"], "KES": 161.0}}, out)


def test_static_rates_until_first_fetch_then_live_then_stale_stops(live):
    assert fx.status()["source"] == "static" and config.mid_rates()["USD"] == Decimal("129.80")
    with SessionLocal() as db:
        fx.refresh(db, fetch=lambda: GOOD)
    assert config.mid_rates()["USD"] == Decimal("129.000000") and "GBP" in config.mid_rates()
    st = fx.status()
    assert st["source"] == "er-api" and st["fresh"] and st["attribution"]["url"].startswith("https://www.exchangerate-api.com")
    with SessionLocal() as db:   # a feed that died 4 days ago must not be used silently
        for x in db.scalars(select(FxRate)):
            x.fetched_at = utcnow() - timedelta(days=4)
        db.commit()
    fx._cache["at"] = 0.0
    with pytest.raises(Err) as e:
        config.mid_rates()
    assert e.value.status == 503


def test_failed_refresh_keeps_last_good_rates(live):
    with SessionLocal() as db:
        fx.refresh(db, fetch=lambda: GOOD)
        with pytest.raises(ValueError):
            fx.refresh(db, fetch=lambda: {"result": "error"})
        db.rollback()
    assert config.mid_rates()["USD"] == Decimal("129.000000")


def test_admin_fx_and_manual_override(c, admin, live):
    assert c.req("GET", "/admin/fx", c.register(uid())[0]).status_code == 403
    with SessionLocal() as db:
        fx.refresh(db, fetch=lambda: GOOD)
    d = c.req("GET", "/admin/fx", admin).json()
    assert d["source"] == "er-api" and d["current"]["USD"] == 129.0
    assert c.req("POST", "/admin/fx/manual", admin, json={"currency": "USD", "kes_per_unit": 131}).status_code == 200
    assert config.mid_rates()["USD"] == Decimal("131.000000")
    assert c.req("POST", "/admin/fx/manual", admin, json={"currency": "USD", "kes_per_unit": 200}).status_code == 422     # more than 10% away
    assert c.req("POST", "/admin/fx/manual", admin, json={"currency": "JPY", "kes_per_unit": 1}).status_code == 422
    r = c.tc.get("/public/rates").json()
    assert r["source"] == "manual" or r["source"] == "er-api"
    assert r["rates_to_kes"]["USD"] == 131.0


def test_pricing_edit_changes_new_quotes_and_is_validated(c, admin):
    t, _ = c.register(uid())
    before = c.req("POST", "/fx/quote", t, json={"currency": "USD", "amount": 1000, "method": "bank"}).json()
    new = {"fx_spread_bps": 100, "default_fee_bps": 100, "method_fee_bps": {"bank": 125, "card": 400}, "partner_commission_bps": 300}
    try:
        assert c.req("PUT", "/admin/pricing", t, json=new).status_code == 403
        assert c.req("PUT", "/admin/pricing", admin, json={**new, "fx_spread_bps": 900}).status_code == 422
        assert c.req("PUT", "/admin/pricing", admin, json={**new, "method_fee_bps": {"bitcoin": 5}}).status_code == 422
        assert c.req("PUT", "/admin/pricing", admin, json=new).status_code == 200
        after = c.req("POST", "/fx/quote", t, json={"currency": "USD", "amount": 1000, "method": "bank"}).json()
        assert after["fee"] == 12.5 and after["fee"] > before["fee"] and abs(after["customer_rate"] - 129.80 * 0.99) < 1e-6
        assert pricing.get()["partner_commission_bps"] == 300
        assert c.tc.get("/public/rates").json()["fee_bps"]["bank"] == 125
    finally:   # leave defaults for the other tests
        from app.models import AppSetting
        with SessionLocal() as db:
            db.query(AppSetting).delete()
            db.commit()
        pricing._cache["at"] = 0.0
