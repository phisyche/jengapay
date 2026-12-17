"""TOTP two-factor authentication, recovery codes and login lockout."""
import base64, hashlib, hmac, re, secrets, time
from datetime import datetime, timedelta, timezone

import jwt
import pyotp
from cryptography.fernet import Fernet, InvalidToken
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from . import services as svc
from .config import settings
from .db import get_db
from .models import RecoveryCode, User, utcnow
from .security import current_user, hash_password, make_token, require_admin, verify_password

r = APIRouter()

MAX_FAILS = 5
LOCK_MINUTES = 15
MFA_TTL_MINUTES = 5
RECOVERY_COUNT = 8
LOCK_MSG = f"Too many failed attempts. Try again in {LOCK_MINUTES} minutes."
_DUMMY_HASH = hash_password("jengapay-dummy-password")  # burns the same time for unknown emails


# ---------- crypto helpers ----------
def _fernet() -> Fernet:
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(settings.jwt_secret.encode()).digest()))


def encrypt_secret(s: str) -> str:
    return _fernet().encrypt(s.encode()).decode()


def decrypt_secret(tok: str) -> str:
    try:
        return _fernet().decrypt(tok.encode()).decode()
    except InvalidToken:
        raise HTTPException(500, "Two-factor secret cannot be read. Contact support.")


def _norm(code: str) -> str:
    return re.sub(r"[\s-]", "", code or "").lower()


def _hash_code(code: str) -> str:
    return hashlib.sha256(_norm(code).encode()).hexdigest()


def _new_recovery_codes() -> list[str]:
    return [f"{(h := secrets.token_hex(5))[:5]}-{h[5:]}" for _ in range(RECOVERY_COUNT)]


# ---------- lockout ----------
_ghosts: dict[str, list] = {}  # unknown emails: [fails, locked_until]; memory only, so no DB write per unknown email


def _locked(u: User) -> bool:
    return bool(u.locked_until and u.locked_until > utcnow())


def _fail(db: Session, u: User) -> None:
    """Record a wrong password/code. Raises 429 when this failure locks the account. Always commits."""
    if u.locked_until and u.locked_until <= utcnow():
        u.locked_until, u.failed_logins = None, 0
    u.failed_logins = (u.failed_logins or 0) + 1
    locked = u.failed_logins >= MAX_FAILS
    if locked:
        u.locked_until, u.failed_logins = utcnow() + timedelta(minutes=LOCK_MINUTES), 0
        svc.audit(db, None, u.id, "account_locked", minutes=LOCK_MINUTES)
    db.commit()
    if locked:
        raise HTTPException(429, LOCK_MSG)


def _ghost_fail(email: str) -> None:
    now = time.time()
    if len(_ghosts) > 5000:
        _ghosts.clear()
    g = _ghosts.setdefault(email, [0, 0.0])
    if g[1] and g[1] <= now:
        g[0], g[1] = 0, 0.0
    g[0] += 1
    if g[0] >= MAX_FAILS:
        g[0], g[1] = 0, now + LOCK_MINUTES * 60
        raise HTTPException(429, LOCK_MSG)


def _success(db: Session, u: User) -> None:
    u.failed_logins, u.locked_until = 0, None
    db.commit()


# ---------- code checking ----------
def _totp_counter(u: User, code: str) -> int | None:
    """Counter of the TOTP step the code matches (window +-1), or None."""
    code = re.sub(r"\s", "", code or "")
    if not re.fullmatch(r"\d{6}", code):
        return None
    t = pyotp.TOTP(decrypt_secret(u.totp_secret))
    now = int(time.time()) // 30
    for c in (now - 1, now, now + 1):
        if hmac.compare_digest(t.at(c * 30), code):
            return c
    return None


def _use_totp(db: Session, u: User, code: str) -> bool:
    c = _totp_counter(u, code)
    if c is None:
        return False
    res = db.execute(update(User).where(User.id == u.id, (User.totp_last_counter.is_(None)) | (User.totp_last_counter < c)).values(totp_last_counter=c))
    return res.rowcount == 1  # 0 -> replay of a code already used


def _use_recovery(db: Session, u: User, code: str) -> bool:
    row = db.scalar(select(RecoveryCode).where(RecoveryCode.user_id == u.id, RecoveryCode.code_hash == _hash_code(code), RecoveryCode.used_at.is_(None)))
    if not row:
        return False
    res = db.execute(update(RecoveryCode).where(RecoveryCode.id == row.id, RecoveryCode.used_at.is_(None)).values(used_at=utcnow()))
    if res.rowcount != 1:
        return False
    svc.audit(db, None, u.id, "recovery_code_used")
    return True


def _check_code(db: Session, u: User, code: str) -> bool:
    """TOTP or one-time recovery code. Does not commit."""
    return _use_totp(db, u, code) or _use_recovery(db, u, code)


def _recovery_left(db: Session, u: User) -> int:
    return len(db.scalars(select(RecoveryCode.id).where(RecoveryCode.user_id == u.id, RecoveryCode.used_at.is_(None))).all())


# ---------- login ----------
def _mfa_token(u: User) -> str:
    exp = datetime.now(timezone.utc) + timedelta(minutes=MFA_TTL_MINUTES)
    return jwt.encode({"sub": str(u.id), "purpose": "mfa", "exp": exp}, settings.jwt_secret, algorithm="HS256")


def login(email: str, password: str, db: Session) -> dict:
    from .main import user_out
    email = email.lower()
    u = db.scalar(select(User).where(User.email == email))
    if not u:
        verify_password(password, _DUMMY_HASH)
        g = _ghosts.get(email)
        if g and g[1] > time.time():
            raise HTTPException(429, LOCK_MSG)
        _ghost_fail(email)
        raise HTTPException(401, "Invalid credentials")
    if _locked(u):
        verify_password(password, _DUMMY_HASH)
        raise HTTPException(429, LOCK_MSG)
    if u.disabled or not verify_password(password, u.password_hash):
        _fail(db, u)
        raise HTTPException(401, "Invalid credentials")
    if u.totp_enabled:
        return {"mfa_required": True, "mfa_token": _mfa_token(u)}
    _success(db, u)
    return {"user": user_out(u), "token": make_token(u)}


class Login2faIn(BaseModel):
    mfa_token: str
    code: str = Field(min_length=6, max_length=32)


@r.post("/auth/login/2fa")
def login_2fa(body: Login2faIn, db: Session = Depends(get_db)):
    from .main import user_out
    try:
        data = jwt.decode(body.mfa_token, settings.jwt_secret, algorithms=["HS256"])
    except jwt.PyJWTError:
        raise HTTPException(401, "Sign-in expired. Start again.")
    if data.get("purpose") != "mfa":
        raise HTTPException(401, "Sign-in expired. Start again.")
    u = db.get(User, int(data["sub"]))
    if not u or u.disabled or not u.totp_enabled:
        raise HTTPException(401, "Sign-in expired. Start again.")
    if _locked(u):
        raise HTTPException(429, LOCK_MSG)
    if not _check_code(db, u, body.code):
        db.rollback()
        _fail(db, u)
        raise HTTPException(401, "That code is not right")
    _success(db, u)
    return {"user": user_out(u), "token": make_token(u)}


# ---------- manage 2FA ----------
class CodeIn(BaseModel):
    code: str = Field(min_length=6, max_length=32)


class DisableIn(CodeIn):
    password: str


@r.get("/me/2fa")
def status(user: User = Depends(current_user), db: Session = Depends(get_db)):
    return {"enabled": bool(user.totp_enabled), "recovery_left": _recovery_left(db, user) if user.totp_enabled else 0}


@r.post("/me/2fa/setup")
def setup(user: User = Depends(current_user), db: Session = Depends(get_db)):
    if user.totp_enabled:
        raise HTTPException(409, "Two-factor authentication is already on")
    secret = pyotp.random_base32()
    user.totp_secret = encrypt_secret(secret)
    user.totp_last_counter = None
    db.commit()
    return {"secret": secret, "otpauth_uri": pyotp.TOTP(secret).provisioning_uri(name=user.email, issuer_name="JengaPay")}


@r.post("/me/2fa/enable")
def enable(body: CodeIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if user.totp_enabled:
        raise HTTPException(409, "Two-factor authentication is already on")
    if not user.totp_secret:
        raise HTTPException(409, "Start setup first")
    c = _totp_counter(user, body.code)
    if c is None:
        _fail(db, user)
        raise HTTPException(400, "That code is not right. Check the time on your phone and try again.")
    user.totp_enabled, user.totp_last_counter = True, c
    for old in db.scalars(select(RecoveryCode).where(RecoveryCode.user_id == user.id)):
        db.delete(old)
    codes = _new_recovery_codes()
    db.add_all(RecoveryCode(user_id=user.id, code_hash=_hash_code(x)) for x in codes)
    svc.audit(db, None, user.id, "2fa_enabled")
    _success(db, user)
    return {"enabled": True, "recovery_codes": codes}


@r.post("/me/2fa/disable")
def disable(body: DisableIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    if not user.totp_enabled:
        raise HTTPException(409, "Two-factor authentication is not on")
    if _locked(user):
        raise HTTPException(429, LOCK_MSG)
    if not verify_password(body.password, user.password_hash) or not _check_code(db, user, body.code):
        db.rollback()
        _fail(db, user)
        raise HTTPException(403, "Password or code is not right")
    user.totp_enabled, user.totp_secret, user.totp_last_counter = False, None, None
    for old in db.scalars(select(RecoveryCode).where(RecoveryCode.user_id == user.id)):
        db.delete(old)
    svc.audit(db, None, user.id, "2fa_disabled")
    _success(db, user)
    return {"enabled": False}


@r.post("/admin/users/{user_id}/unlock")
def unlock(user_id: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    u = db.get(User, user_id)
    if not u:
        raise HTTPException(404, "User not found")
    u.failed_logins, u.locked_until = 0, None
    svc.audit(db, None, admin.id, "account_unlocked", user_id=u.id)
    db.commit()
    return {"id": u.id, "locked": False}
