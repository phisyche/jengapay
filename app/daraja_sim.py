"""Daraja sandbox simulator for demos and tests. Mimics the Safaricom endpoints JengaPay calls (OAuth, STK Push,
STK Query, C2B register and simulate) and posts callbacks in Daraja's documented shapes. Enabled only when DARAJA_SIM=1.

It validates what our client sends (Basic auth, Bearer token, shortcode, password = base64(shortcode+passkey+timestamp),
whole-shilling amount, 2547XXXXXXXX phone), so running against it exercises the real DarajaCollections code. It is NOT Safaricom:
passing here proves our request shapes, not that Safaricom accepts them.

Magic phone endings: ...0001 insufficient funds, ...0002 customer cancels, ...0003 prompt times out, anything else succeeds."""
import asyncio
import base64
import re
import secrets
import time
from datetime import datetime

import httpx
from fastapi import APIRouter, BackgroundTasks, Header, Request
from fastapi.responses import JSONResponse

from .config import settings

r = APIRouter(prefix="/sim/daraja", tags=["daraja-sim"])
TOKENS: dict[str, float] = {}
CHECKOUTS: dict[str, dict] = {}
C2B_URLS: dict[str, str] = {}
OUTCOMES = {"0001": (1, "The balance is insufficient for the transaction."), "0002": (1032, "Request cancelled by user"), "0003": (1037, "DS timeout user cannot be reached")}
PHONE = re.compile(r"^254[17]\d{8}$")


async def _deliver(url: str, payload: dict):
    async with httpx.AsyncClient(timeout=15) as c:
        await c.post(url, json=payload)


def _err(code: str, msg: str, status: int = 400):
    return JSONResponse({"requestId": secrets.token_hex(8), "errorCode": code, "errorMessage": msg}, status_code=status)


def _auth(authorization: str | None):
    tok = (authorization or "").removeprefix("Bearer ").strip()
    if TOKENS.get(tok, 0) < time.time():
        return _err("404.001.03", "Invalid Access Token", 401)
    return None


def _receipt() -> str:
    return "SIM" + "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(7))


def _stamp() -> str:
    return datetime.utcnow().strftime("%Y%m%d%H%M%S")


@r.get("/oauth/v1/generate")
def oauth(authorization: str | None = Header(None)):
    try:
        user, _, pw = base64.b64decode((authorization or "").removeprefix("Basic ")).decode().partition(":")
    except Exception:  # noqa: BLE001
        return _err("400.008.01", "Invalid Authentication passed", 400)
    if not (settings.daraja_key and user == settings.daraja_key and pw == settings.daraja_secret):
        return _err("400.008.01", "Invalid Authentication passed", 400)
    tok = secrets.token_urlsafe(24)
    TOKENS[tok] = time.time() + 3599
    return {"access_token": tok, "expires_in": "3599"}


async def _finish_stk(cid: str, delay: float):
    await asyncio.sleep(delay)
    c = CHECKOUTS[cid]
    code, desc = OUTCOMES.get(c["phone"][-4:], (0, "The service request is processed successfully."))
    cb = {"MerchantRequestID": c["merchant_id"], "CheckoutRequestID": cid, "ResultCode": code, "ResultDesc": desc}
    if code == 0:
        c["receipt"] = _receipt()
        cb["CallbackMetadata"] = {"Item": [{"Name": "Amount", "Value": c["amount"]}, {"Name": "MpesaReceiptNumber", "Value": c["receipt"]},
                                            {"Name": "TransactionDate", "Value": int(_stamp())}, {"Name": "PhoneNumber", "Value": int(c["phone"])}]}
    c.update(code=code, desc=desc, done=True)
    await _deliver(c["callback"], {"Body": {"stkCallback": cb}})


@r.post("/mpesa/stkpush/v1/processrequest")
async def stk_push(request: Request, bg: BackgroundTasks, authorization: str | None = Header(None)):
    if (e := _auth(authorization)):
        return e
    b = await request.json()
    exp = base64.b64encode(f"{settings.mpesa_shortcode}{settings.mpesa_passkey}{b.get('Timestamp', '')}".encode()).decode()
    if str(b.get("BusinessShortCode")) != settings.mpesa_shortcode:
        return _err("400.002.02", "Bad Request - Invalid BusinessShortCode")
    if b.get("Password") != exp:
        return _err("400.002.02", "Bad Request - Invalid Password")
    if not isinstance(b.get("Amount"), int) or b["Amount"] < 1:
        return _err("400.002.02", "Bad Request - Invalid Amount")
    if not PHONE.match(str(b.get("PhoneNumber", ""))) or str(b.get("PartyA")) != str(b.get("PhoneNumber")):
        return _err("400.002.02", "Bad Request - Invalid PhoneNumber")
    if not str(b.get("CallBackURL", "")).startswith(("https://", "http://localhost", "http://127.0.0.1")):
        return _err("400.002.02", "Bad Request - Invalid CallBackURL")
    cid, mid = f"ws_CO_{_stamp()}{secrets.randbelow(10**9):09d}", f"{secrets.randbelow(10**5)}-{secrets.randbelow(10**8)}-1"
    CHECKOUTS[cid] = {"merchant_id": mid, "amount": b["Amount"], "phone": str(b["PhoneNumber"]), "callback": b["CallBackURL"], "ref": b.get("AccountReference"), "done": False, "at": time.time()}
    bg.add_task(_finish_stk, cid, settings.sim_delay_s)
    return {"MerchantRequestID": mid, "CheckoutRequestID": cid, "ResponseCode": "0", "ResponseDescription": "Success. Request accepted for processing", "CustomerMessage": "Success. Request accepted for processing"}


@r.post("/mpesa/stkpushquery/v1/query")
async def stk_query(request: Request, authorization: str | None = Header(None)):
    if (e := _auth(authorization)):
        return e
    cid = (await request.json()).get("CheckoutRequestID")
    c = CHECKOUTS.get(cid)
    if not c:
        return _err("500.001.1001", "Invalid CheckoutRequestID", 500)
    if not c["done"]:
        return _err("500.001.1001", "The transaction is being processed", 500)
    return {"ResponseCode": "0", "ResponseDescription": "The service request has been accepted successfully", "MerchantRequestID": c["merchant_id"], "CheckoutRequestID": cid, "ResultCode": str(c["code"]), "ResultDesc": c["desc"]}


@r.post("/mpesa/c2b/v2/registerurl")
async def c2b_register(request: Request, authorization: str | None = Header(None)):
    if (e := _auth(authorization)):
        return e
    b = await request.json()
    if str(b.get("ShortCode")) != settings.mpesa_shortcode or b.get("ResponseType") not in ("Completed", "Cancelled"):
        return _err("400.003.01", "Bad Request - Invalid ShortCode or ResponseType")
    C2B_URLS.update(validation=b.get("ValidationURL", ""), confirmation=b.get("ConfirmationURL", ""))
    return {"OriginatorCoversationID": secrets.token_hex(8), "ResponseCode": "0", "ResponseDescription": "Success"}


@r.post("/mpesa/c2b/v1/simulate")
async def c2b_simulate(request: Request, authorization: str | None = Header(None)):
    """Like Safaricom's sandbox-only simulate call: a customer pays the paybill; validation then confirmation go to our URLs."""
    if (e := _auth(authorization)):
        return e
    b = await request.json()
    if not C2B_URLS.get("confirmation"):
        return _err("400.003.01", "Register your C2B URLs first")
    if not isinstance(b.get("Amount"), int) or b["Amount"] < 1 or not PHONE.match(str(b.get("Msisdn", ""))):
        return _err("400.002.02", "Bad Request - Invalid Amount or Msisdn")
    ref = str(b.get("BillRefNumber", ""))
    body = {"TransactionType": "Pay Bill", "TransID": _receipt(), "TransTime": _stamp(), "TransAmount": f"{b['Amount']}.00", "BusinessShortCode": settings.mpesa_shortcode,
            "BillRefNumber": ref, "InvoiceNumber": "", "OrgAccountBalance": "0.00", "ThirdPartyTransID": "", "MSISDN": str(b["Msisdn"]), "FirstName": "SIM", "MiddleName": "", "LastName": "CUSTOMER"}
    async with httpx.AsyncClient(timeout=15) as c:
        v = (await c.post(C2B_URLS["validation"], json=body)).json()
        if str(v.get("ResultCode")) != "0":
            return {"OriginatorCoversationID": secrets.token_hex(8), "ResponseCode": "0", "ResponseDescription": "Accept the service request successfully.", "validation": "rejected"}
        await c.post(C2B_URLS["confirmation"], json=body)
    return {"OriginatorCoversationID": secrets.token_hex(8), "ResponseCode": "0", "ResponseDescription": "Accept the service request successfully.", "receipt": body["TransID"]}
