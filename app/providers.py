"""Provider adapters. Real integrations plug in behind these two interfaces.

Funding side (diaspora -> platform): cards, bank/SEPA/ACH, UAE/Saudi bank rails,
or a licensed partner's collection API.  Payout side (platform -> Kenyan vendor):
M-Pesa Daraja B2B (Paybill/Till) and B2C, or bank (PesaLink/RTGS) through a partner.
"""
import base64, re, uuid
from datetime import datetime, timezone
import httpx
from .config import settings


class ProviderError(Exception):
    pass


METHODS = ("card", "mpesa_stk", "mpesa_paybill", "bank")
MPESA = ("mpesa_stk", "mpesa_paybill")


def normalize_msisdn(raw: str) -> str:
    """0712345678 / +254712345678 / 712345678 -> 254712345678. Raises ValueError if not a Kenyan mobile."""
    d = re.sub(r"[\s+\-()]", "", raw or "")
    if d.startswith("0"):
        d = "254" + d[1:]
    elif re.fullmatch(r"[17]\d{8}", d):
        d = "254" + d
    if not re.fullmatch(r"254[17]\d{8}", d):
        raise ValueError("Enter a valid Kenyan mobile number, e.g. 0712 345 678")
    return d


def _daraja_token() -> str:
    r = httpx.get(f"{settings.daraja_base}/oauth/v1/generate", params={"grant_type": "client_credentials"},
                  auth=(settings.daraja_key, settings.daraja_secret), timeout=20)
    r.raise_for_status()
    return r.json()["access_token"]


def callback_base() -> str:
    return f"{settings.public_base_url}/webhooks/pay/{settings.mpesa_callback_token}"


class MockCollections:
    """STK Push stand-in: accepts everything; completion comes from /dev/simulate-funding."""
    def stk_push(self, funding, phone) -> str:
        return f"ws_CO_mock_{uuid.uuid4().hex[:18]}"

    def stk_query(self, checkout_id) -> dict:
        return {"ResultCode": "0"}


class DarajaCollections:
    """M-Pesa Express (STK Push). UNTESTED against Safaricom: written from the public Daraja docs.
    Request shapes are covered by unit tests with a mocked transport only."""

    def _pw(self, ts: str) -> str:
        return base64.b64encode(f"{settings.mpesa_shortcode}{settings.mpesa_passkey}{ts}".encode()).decode()

    def _ts(self) -> str:
        return datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")

    def stk_push(self, funding, phone) -> str:
        ts = self._ts()
        body = {"BusinessShortCode": settings.mpesa_shortcode, "Password": self._pw(ts), "Timestamp": ts,
                "TransactionType": settings.mpesa_txn_type, "Amount": funding.source_minor // 100, "PartyA": phone,
                "PartyB": settings.mpesa_party_b or settings.mpesa_shortcode, "PhoneNumber": phone,
                "CallBackURL": f"{callback_base()}/stk", "AccountReference": f"JP{funding.id}", "TransactionDesc": "JengaPay project funding"}
        r = httpx.post(f"{settings.daraja_base}/mpesa/stkpush/v1/processrequest", json=body,
                       headers={"Authorization": f"Bearer {_daraja_token()}"}, timeout=30)
        data = r.json()
        if r.status_code != 200 or data.get("ResponseCode") != "0":
            raise ProviderError(f"M-Pesa did not accept the request: {data.get('errorMessage') or data.get('ResponseDescription') or r.status_code}")
        return data["CheckoutRequestID"]

    def stk_query(self, checkout_id) -> dict:
        ts = self._ts()
        body = {"BusinessShortCode": settings.mpesa_shortcode, "Password": self._pw(ts), "Timestamp": ts, "CheckoutRequestID": checkout_id}
        r = httpx.post(f"{settings.daraja_base}/mpesa/stkpushquery/v1/query", json=body,
                       headers={"Authorization": f"Bearer {_daraja_token()}"}, timeout=30)
        return r.json()

    def register_c2b(self) -> dict:
        body = {"ShortCode": settings.mpesa_shortcode, "ResponseType": "Completed",
                "ConfirmationURL": f"{callback_base()}/c2b/confirmation", "ValidationURL": f"{callback_base()}/c2b/validation"}
        r = httpx.post(f"{settings.daraja_base}/mpesa/c2b/v2/registerurl", json=body,
                       headers={"Authorization": f"Bearer {_daraja_token()}"}, timeout=30)
        return r.json()


def collections():
    return DarajaCollections() if settings.funding_provider == "daraja" else MockCollections()


class MockFunding:
    def create_checkout(self, funding) -> dict:
        ref = f"mockfund_{uuid.uuid4().hex[:16]}"
        return {"provider_ref": ref, "checkout_url": f"{settings.public_base_url}/mock/checkout/{ref}"}


class MockPayout:
    """Accepts any payout. Result arrives later via /webhooks/payout (or autosettle in demos)."""
    def send(self, payout, vendor) -> str:
        return f"mockpay_{uuid.uuid4().hex[:16]}"


class DarajaPayout:
    """M-Pesa Daraja B2B/B2C. UNTESTED against Safaricom: written from the public
    Daraja docs; needs a live shortcode, initiator credentials and the Safaricom
    public cert. Run it in the Safaricom sandbox before trusting it."""

    def _token(self) -> str:
        return _daraja_token()

    def _security_credential(self) -> str:
        from cryptography import x509
        from cryptography.hazmat.primitives.asymmetric import padding
        cert = x509.load_pem_x509_certificate(open(settings.daraja_cert_path, "rb").read())
        enc = cert.public_key().encrypt(settings.daraja_initiator_password.encode(), padding.PKCS1v15())
        return base64.b64encode(enc).decode()

    def send(self, payout, vendor) -> str:
        amount = max(1, payout.amount_minor // 100)  # M-Pesa takes whole shillings
        cb = f"{settings.public_base_url}/webhooks/daraja/{settings.mpesa_callback_token}"
        common = {"Initiator": settings.daraja_initiator, "SecurityCredential": self._security_credential(),
                  "Amount": amount, "PartyA": settings.daraja_shortcode,
                  "Remarks": f"JengaPay m{payout.milestone_id}"[:100],
                  "QueueTimeOutURL": f"{cb}/timeout", "ResultURL": f"{cb}/result"}
        if vendor.payout_type in ("paybill", "till"):
            body = {**common, "CommandID": "BusinessPayBill" if vendor.payout_type == "paybill" else "BusinessBuyGoods",
                    "SenderIdentifierType": "4", "RecieverIdentifierType": "4",  # Safaricom's own spelling
                    "PartyB": vendor.payout_account, "AccountReference": getattr(payout, "account_ref", None) or vendor.payout_reference or f"M{payout.milestone_id}",
                    "Requester": ""}
            path = "/mpesa/b2b/v1/paymentrequest"
        elif vendor.payout_type == "phone":
            body = {**common, "InitiatorName": settings.daraja_initiator, "CommandID": "BusinessPayment",
                    "PartyB": vendor.payout_account, "Occasion": f"m{payout.milestone_id}"}
            body.pop("Initiator")
            path = "/mpesa/b2c/v1/paymentrequest"
        else:
            raise ProviderError("Bank payouts need a bank/PesaLink partner adapter")
        r = httpx.post(f"{settings.daraja_base}{path}", json=body, headers={"Authorization": f"Bearer {self._token()}"}, timeout=30)
        data = r.json()
        if r.status_code != 200 or data.get("ResponseCode") != "0":
            raise ProviderError(f"Daraja rejected request: {data}")
        return data["ConversationID"]


def funding_provider():
    return MockFunding()


def payout_provider():
    return DarajaPayout() if settings.payout_provider == "daraja" else MockPayout()
