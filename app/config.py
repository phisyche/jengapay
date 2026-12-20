import json, os
from decimal import Decimal


class Settings:
    """Read once at import; tests may mutate attributes directly."""
    env = os.getenv("APP_ENV", "dev")
    database_url = os.getenv("DATABASE_URL", "sqlite:///./jengapay.db").replace("postgres://", "postgresql+psycopg://", 1).replace("postgresql://", "postgresql+psycopg://", 1)
    rate_limit_auth = int(os.getenv("RATE_LIMIT_AUTH", "20"))    # POSTs per IP per minute on /auth/*; 0 disables
    rate_limit_hooks = int(os.getenv("RATE_LIMIT_HOOKS", "300"))  # on /webhooks/*
    jwt_secret = os.getenv("JWT_SECRET", "dev-secret-change-me-dev-secret-change-me")
    webhook_secret = os.getenv("WEBHOOK_SECRET", "dev-webhook-secret-dev-webhook-secret")
    admin_email = os.getenv("ADMIN_EMAIL", "admin@example.com")
    admin_password = os.getenv("ADMIN_PASSWORD", "change-me-now")
    require_admin_2fa = os.getenv("REQUIRE_ADMIN_2FA", "0") == "1"   # admins without 2FA can sign in but every other admin route refuses
    token_ttl_minutes = int(os.getenv("TOKEN_TTL_MINUTES", "720"))

    # Pricing. 100 bps = 1.00%. FX spread is taken on the mid rate.
    # These are DEFAULTS. Admin edits (Treasury > Pricing) override them at runtime; see app/pricing.py for the reasoning behind the numbers.
    fee_bps = int(os.getenv("FEE_BPS", "100"))
    fx_spread_bps = int(os.getenv("FX_SPREAD_BPS", "70"))
    method_fee_bps = {"mpesa_stk": 90, "mpesa_paybill": 90, "bank": 75, "card": 350, "wallet": 50, **{k: int(v) for k, v in json.loads(os.getenv("METHOD_FEE_BPS", "{}")).items()}}
    partner_commission_bps = int(os.getenv("PARTNER_COMMISSION_BPS", "250"))   # suggested default when linking a store; the signed agreement decides
    fx_provider = os.getenv("FX_PROVIDER", "static")        # static (tests/dev) | live (Exchange Rate API open endpoint, refreshed in the background)
    fx_refresh_minutes = int(os.getenv("FX_REFRESH_MINUTES", "360"))
    fx_currencies = [c for c in os.getenv("FX_CURRENCIES", "USD,AED,SAR,QAR,GBP,EUR").upper().split(",") if c]
    daraja_sim = os.getenv("DARAJA_SIM", "0") == "1"   # serve a Daraja sandbox simulator at /sim/daraja (demos only)
    sim_delay_s = float(os.getenv("SIM_DELAY_S", "3"))
    sms_provider = os.getenv("SMS_PROVIDER", "mock")  # mock | africastalking (UNTESTED against the real API)
    at_username = os.getenv("AT_USERNAME", "")
    at_api_key = os.getenv("AT_API_KEY", "")
    at_sender = os.getenv("AT_SENDER", "")
    partner_provider = os.getenv("PARTNER_PROVIDER", "sim")  # sim | (real adapters are added per signed agreement)
    messenger_loop = os.getenv("MESSENGER_LOOP", "1") == "1"
    quote_ttl_seconds = int(os.getenv("QUOTE_TTL_SECONDS", "900"))

    # Risk limits, in KES whole shillings (converted to minor units below).
    unverified_per_txn_kes = int(os.getenv("UNVERIFIED_PER_TXN_KES", "150000"))
    daily_limit_kes = int(os.getenv("DAILY_LIMIT_KES", "2000000"))
    min_send_units = int(os.getenv("MIN_SEND_UNITS", "10"))

    funding_provider = os.getenv("FUNDING_PROVIDER", "mock")
    payout_provider = os.getenv("PAYOUT_PROVIDER", "mock")
    mock_autosettle = os.getenv("MOCK_AUTOSETTLE", "0") == "1"

    # Daraja (only used when PAYOUT_PROVIDER=daraja)
    daraja_base = os.getenv("DARAJA_BASE", "https://sandbox.safaricom.co.ke")
    daraja_key = os.getenv("DARAJA_CONSUMER_KEY", "")
    daraja_secret = os.getenv("DARAJA_CONSUMER_SECRET", "")
    daraja_shortcode = os.getenv("DARAJA_SHORTCODE", "")
    daraja_initiator = os.getenv("DARAJA_INITIATOR", "")
    daraja_initiator_password = os.getenv("DARAJA_INITIATOR_PASSWORD", "")
    daraja_cert_path = os.getenv("DARAJA_CERT_PATH", "")
    # M-Pesa collections (STK Push / Paybill C2B). Daraja callbacks are NOT signed, so they live under a secret path token.
    mpesa_shortcode = os.getenv("MPESA_SHORTCODE", "") or os.getenv("DARAJA_SHORTCODE", "")
    mpesa_party_b = os.getenv("MPESA_PARTY_B", "")  # Till number when using BuyGoods; else the shortcode
    mpesa_passkey = os.getenv("MPESA_PASSKEY", "")
    mpesa_txn_type = os.getenv("MPESA_TXN_TYPE", "CustomerPayBillOnline")  # or CustomerBuyGoodsOnline (Till)
    mpesa_callback_token = os.getenv("MPESA_CALLBACK_TOKEN", "dev-callback-token-dev-callback-token")
    mpesa_allowed_ips = [i.strip() for i in os.getenv("MPESA_ALLOWED_IPS", "").split(",") if i.strip()]
    bank_instructions = {"bank": os.getenv("BANK_NAME", "Demo Bank Kenya"), "account_name": os.getenv("BANK_ACCOUNT_NAME", "JengaPay Escrow Ltd"),
                         "account_no": os.getenv("BANK_ACCOUNT_NO", "0000000000"), "swift": os.getenv("BANK_SWIFT", "")}
    public_base_url = (os.getenv("PUBLIC_BASE_URL") or os.getenv("RENDER_EXTERNAL_URL") or "http://localhost:8000").rstrip("/")

    # Demo: exposes simulate endpoints, seeds sample data, settles mock payouts after a delay.
    demo = os.getenv("DEMO_MODE", "0") == "1"
    demo_seed = os.getenv("DEMO_SEED", "0") == "1"
    mock_settle_delay_s = float(os.getenv("MOCK_SETTLE_DELAY_S", "0"))
    demo_password = os.getenv("DEMO_PASSWORD", "Demo-Pass-2026")
    cors_origins = [o for o in os.getenv("CORS_ORIGINS", "*").split(",") if o]


settings = Settings()

# KES per 1 unit. Only currencies pegged to USD are hard-coded (rate derived
# from the peg); KES/USD is a PLACEHOLDER. Production must use a live FX feed.
_DEFAULT_RATES = {
    "USD": "129.80",
    "AED": str(round(Decimal("129.80") / Decimal("3.6725"), 6)),
    "SAR": str(round(Decimal("129.80") / Decimal("3.75"), 6)),
    "QAR": str(round(Decimal("129.80") / Decimal("3.64"), 6)),
    "KES": "1",
}


rate_source = None   # installed by fx.install() when FX_PROVIDER=live: returns live rates, None if none fetched yet, raises Err(503) if stale


def mid_rates() -> dict[str, Decimal]:
    if rate_source is not None:
        live = rate_source()
        if live:
            return live
    raw = json.loads(os.getenv("FX_RATES_JSON", "null")) or _DEFAULT_RATES
    out = {k.upper(): Decimal(str(v)) for k, v in raw.items()}
    out.setdefault("KES", Decimal(1))
    return out
