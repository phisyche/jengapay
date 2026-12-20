"""SMS outbox. Messages are queued inside the business transaction and sent afterwards, so a failed send never rolls back money."""
import asyncio
import logging
import re
from datetime import datetime

import httpx
from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import services as svc
from .config import settings
from .db import SessionLocal, get_db
from .models import Message, User
from .security import require_admin

log = logging.getLogger("jengapay.messaging")
r = APIRouter()


def normalize_phone(p: str | None) -> str | None:
    if not p:
        return None
    d = re.sub(r"[\s\-()]", "", p)
    if re.fullmatch(r"0[17]\d{8}", d):
        return "+254" + d[1:]
    if re.fullmatch(r"254[17]\d{8}", d):
        return "+" + d
    return d if re.fullmatch(r"\+\d{8,15}", d) else None


def enqueue(db: Session, user_id: int, body: str, channel: str = "sms"):
    u = db.get(User, user_id)
    to = normalize_phone(u.phone) if u and not u.disabled else None
    if to:
        db.add(Message(user_id=user_id, channel=channel, to_phone=to, body=body[:320]))


class MockProvider:
    def send(self, m: Message):
        return None   # accepted


class AfricasTalking:
    """UNTESTED against the live API: request shape follows the public SMS docs."""
    def send(self, m: Message):
        if not (settings.at_username and settings.at_api_key):
            raise RuntimeError("AT_USERNAME / AT_API_KEY not set")
        data = {"username": settings.at_username, "to": m.to_phone, "message": m.body}
        if settings.at_sender:
            data["from"] = settings.at_sender
        resp = httpx.post("https://api.africastalking.com/version1/messaging", data=data, timeout=15,
                          headers={"apiKey": settings.at_api_key, "Accept": "application/json"})
        resp.raise_for_status()


def provider():
    return AfricasTalking() if settings.sms_provider == "africastalking" else MockProvider()


def send_pending(limit: int = 50) -> int:
    sent = 0
    with SessionLocal() as db:
        for m in db.scalars(select(Message).where(Message.status == "queued", Message.attempts < 2).order_by(Message.id).limit(limit)):
            m.attempts += 1
            try:
                provider().send(m)
                m.status, m.sent_at, m.error = "sent", datetime.utcnow(), None
                sent += 1
            except Exception as e:  # noqa: BLE001
                m.error = str(e)[:200]
                m.status = "failed" if m.attempts >= 2 else "queued"
                log.warning("sms %s failed (attempt %s)", m.id, m.attempts)   # never log the number
        db.commit()
    return sent


async def loop():
    while True:
        await asyncio.sleep(5)
        try:
            await asyncio.to_thread(send_pending)
        except Exception:  # noqa: BLE001
            log.exception("messenger loop")


@r.get("/admin/messages")
def admin_messages(admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    out = []
    for m in db.scalars(select(Message).order_by(Message.id.desc()).limit(100)):
        out.append({"id": m.id, "user": db.get(User, m.user_id).name, "channel": m.channel, "to": m.to_phone[:-3] + "***", "body": m.body, "status": m.status,
                    "attempts": m.attempts, "error": m.error, "at": m.created_at.isoformat() + "Z"})
    return out


@r.post("/admin/messages/{mid}/retry")
def retry_message(mid: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    m = db.get(Message, mid)
    if not m:
        raise svc.Err(404, "Message not found")
    m.status, m.attempts, m.error = "queued", 0, None
    db.commit()
    return {"queued": True}


@r.get("/admin/readiness")
def readiness(admin: User = Depends(require_admin)):
    """What still stands between this deployment and handling real money. Booleans only, never secret values."""
    import os
    s = settings
    checks = [
        ("Production mode", s.env == "prod", "Set APP_ENV=prod"),
        ("Real secrets (JWT, webhook, callback token)", not (s.jwt_secret.startswith("dev-") or s.webhook_secret.startswith("dev-") or s.mpesa_callback_token.startswith("dev-")), "Set JWT_SECRET, WEBHOOK_SECRET, MPESA_CALLBACK_TOKEN"),
        ("Postgres database", not s.database_url.startswith("sqlite"), "Use a Postgres DATABASE_URL"),
        ("Demo mode off", not (s.demo or s.demo_seed), "Set DEMO_MODE=0 and DEMO_SEED=0 before real users"),
        ("Real funding provider", s.funding_provider != "mock", "FUNDING_PROVIDER=daraja after sandbox tests"),
        ("Real payout provider", s.payout_provider != "mock", "PAYOUT_PROVIDER=daraja after sandbox tests"),
        ("M-Pesa credentials present", bool(s.daraja_key and s.daraja_secret and s.mpesa_shortcode and s.mpesa_passkey), "Set the DARAJA_* and MPESA_* variables in Render"),
        ("Daraja simulator off", not s.daraja_sim, "Remove DARAJA_SIM and point DARAJA_BASE at Safaricom"),
        ("Live exchange rates, fresh", __import__("app.fx", fromlist=["status"]).status()["fresh"], "Set FX_PROVIDER=live; the feed refreshes every 6 hours"),
        ("Live partner-store APIs", s.partner_provider != "sim", "Sign store agreements, then add a partner adapter (PARTNER_PROVIDER)"),
        ("Real SMS provider", s.sms_provider != "mock", "SMS_PROVIDER=africastalking with AT_USERNAME and AT_API_KEY"),
        ("Error monitoring", bool(os.getenv("SENTRY_DSN")), "Set SENTRY_DSN"),
        ("Metrics protected", bool(os.getenv("METRICS_TOKEN")), "Set METRICS_TOKEN"),
    ]
    return {"ready": all(c[1] for c in checks), "checks": [{"name": n, "ok": ok, "fix": None if ok else fix} for n, ok, fix in checks]}
