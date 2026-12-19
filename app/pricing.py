"""What we charge, in one place. The landing calculator and real quotes read the same numbers."""
from .config import mid_rates, settings

METHODS = ("bank", "mpesa_paybill", "card")


def fee_bps(method: str) -> int:
    return settings.method_fee_bps.get(method, settings.fee_bps)


def public_view() -> dict:
    rates = {c: float(v) for c, v in mid_rates().items() if c != "KES"}
    return {"rates_to_kes": rates, "spread_bps": settings.fx_spread_bps, "fee_bps": {m: fee_bps(m) for m in METHODS},
            "source": "static", "as_of": None, "indicative": True}
