import hashlib, hmac, os, secrets
from datetime import datetime, timedelta, timezone
import jwt
from fastapi import Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session
from .config import settings
from .db import get_db
from .models import User

_bearer = HTTPBearer(auto_error=False)


def hash_password(pw: str) -> str:
    salt = os.urandom(16)
    h = hashlib.scrypt(pw.encode(), salt=salt, n=2**14, r=8, p=1, dklen=32)
    return f"scrypt${salt.hex()}${h.hex()}"


def verify_password(pw: str, stored: str) -> bool:
    try:
        _, salt, h = stored.split("$")
        calc = hashlib.scrypt(pw.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1, dklen=32)
        return hmac.compare_digest(calc.hex(), h)
    except Exception:
        return False


def make_token(user: User) -> str:
    exp = datetime.now(timezone.utc) + timedelta(minutes=settings.token_ttl_minutes)
    return jwt.encode({"sub": str(user.id), "role": user.role, "exp": exp}, settings.jwt_secret, algorithm="HS256")


def current_user(creds: HTTPAuthorizationCredentials | None = Depends(_bearer), db: Session = Depends(get_db)) -> User:
    if not creds:
        raise HTTPException(401, "Not authenticated")
    try:
        data = jwt.decode(creds.credentials, settings.jwt_secret, algorithms=["HS256"])
    except jwt.PyJWTError:
        raise HTTPException(401, "Invalid or expired token")
    if data.get("purpose") or data.get("typ"):  # mfa / sse tokens are single-purpose, never an access token
        raise HTTPException(401, "Invalid or expired token")
    user = db.get(User, int(data["sub"]))
    if not user or user.disabled:
        raise HTTPException(401, "Unknown or disabled user")
    return user


def require_admin(user: User = Depends(current_user)) -> User:
    if user.role != "admin":
        raise HTTPException(403, "Admin only")
    if settings.require_admin_2fa and not user.totp_enabled:
        raise HTTPException(403, "Two-factor authentication is required for admins. Enable it on your Profile page.")
    return user


def sign_webhook(body: bytes) -> str:
    return hmac.new(settings.webhook_secret.encode(), body, hashlib.sha256).hexdigest()


def verify_webhook(body: bytes, sig: str | None) -> bool:
    return bool(sig) and hmac.compare_digest(sign_webhook(body), sig)


def make_sse_ticket(user: User) -> str:
    """Short-lived, single-purpose token: EventSource cannot send an Authorization header."""
    exp = datetime.now(timezone.utc) + timedelta(seconds=90)
    return jwt.encode({"sub": str(user.id), "typ": "sse", "exp": exp}, settings.jwt_secret, algorithm="HS256")


def read_sse_ticket(ticket: str) -> int:
    try:
        data = jwt.decode(ticket, settings.jwt_secret, algorithms=["HS256"])
    except jwt.PyJWTError:
        raise HTTPException(401, "Invalid or expired ticket")
    if data.get("typ") != "sse":
        raise HTTPException(401, "Wrong token type")
    return int(data["sub"])
