import time
import pyotp
import pytest
from sqlalchemy import select
from app.config import settings
from app.db import SessionLocal
from app.models import AuditEvent, RecoveryCode, User, utcnow
from .test_flow import uid

PW = "correct-horse-1"


def mk(c):
    email = uid()
    t, i = c.register(email)
    return email, t, i


def enable(c, t):
    s = c.req("POST", "/me/2fa/setup", t).json()
    totp = pyotp.TOTP(s["secret"])
    r = c.req("POST", "/me/2fa/enable", t, json={"code": totp.now()})
    assert r.status_code == 200, r.text
    return totp, r.json()["recovery_codes"], s


def next_code(totp, used):
    """A valid code for the next 30s step (accepted by valid_window=1) that differs from the last one used."""
    return totp.at(int(time.time()) + 30) if totp.at(int(time.time()) + 30) != used else totp.at(int(time.time()) - 30)


def test_setup_enable_and_status(c):
    email, t, i = mk(c)
    assert c.req("GET", "/me/2fa", t).json() == {"enabled": False, "recovery_left": 0}
    s = c.req("POST", "/me/2fa/setup", t).json()
    assert s["otpauth_uri"].startswith("otpauth://totp/") and "issuer=JengaPay" in s["otpauth_uri"] and len(s["secret"]) >= 16
    totp = pyotp.TOTP(s["secret"])
    r = c.req("POST", "/me/2fa/enable", t, json={"code": totp.now()})
    assert r.status_code == 200
    codes = r.json()["recovery_codes"]
    assert len(codes) == 8 and len(set(codes)) == 8
    assert c.req("GET", "/me/2fa", t).json() == {"enabled": True, "recovery_left": 8}
    assert c.req("POST", "/me/2fa/setup", t).status_code == 409
    with SessionLocal() as db:
        u = db.get(User, i)
        assert u.totp_secret and s["secret"] not in u.totp_secret             # encrypted at rest
        assert all(len(x.code_hash) == 64 and x.code_hash not in codes for x in db.scalars(select(RecoveryCode).where(RecoveryCode.user_id == i)))
        assert "2fa_enabled" in {a.action for a in db.scalars(select(AuditEvent).where(AuditEvent.actor_id == i))}
    assert "secret" not in str(c.req("GET", "/me", t).json())


def test_login_two_step_and_mfa_token_is_not_an_access_token(c):
    email, t, i = mk(c)
    totp, codes, _ = enable(c, t)
    r = c.tc.post("/auth/login", json={"email": email, "password": PW})
    assert r.status_code == 200 and r.json()["mfa_required"] is True and "token" not in r.json()
    mt = r.json()["mfa_token"]
    assert c.req("GET", "/me", mt).status_code == 401                          # mfa token can't be used as access token
    bad = c.tc.post("/auth/login/2fa", json={"mfa_token": mt, "code": "000000"})
    assert bad.status_code == 401
    assert c.tc.post("/auth/login/2fa", json={"mfa_token": t, "code": totp.now()}).status_code == 401  # access token isn't an mfa token
    ok = c.tc.post("/auth/login/2fa", json={"mfa_token": mt, "code": next_code(totp, totp.now())})
    assert ok.status_code == 200, ok.text
    assert ok.json()["user"]["id"] == i and c.req("GET", "/me", ok.json()["token"]).status_code == 200


def test_replay_of_totp_code_rejected(c):
    email, t, _ = mk(c)
    totp, _, _ = enable(c, t)
    code = next_code(totp, totp.now())
    mt = lambda: c.tc.post("/auth/login", json={"email": email, "password": PW}).json()["mfa_token"]
    assert c.tc.post("/auth/login/2fa", json={"mfa_token": mt(), "code": code}).status_code == 200
    assert c.tc.post("/auth/login/2fa", json={"mfa_token": mt(), "code": code}).status_code == 401
    # the code used to enable cannot be replayed either
    assert c.tc.post("/auth/login/2fa", json={"mfa_token": mt(), "code": totp.now()}).status_code == 401


def test_recovery_code_works_once(c):
    email, t, i = mk(c)
    totp, codes, _ = enable(c, t)
    mt = lambda: c.tc.post("/auth/login", json={"email": email, "password": PW}).json()["mfa_token"]
    assert c.tc.post("/auth/login/2fa", json={"mfa_token": mt(), "code": codes[0].upper()}).status_code == 200
    assert c.tc.post("/auth/login/2fa", json={"mfa_token": mt(), "code": codes[0]}).status_code == 401
    assert c.tc.post("/auth/login/2fa", json={"mfa_token": mt(), "code": codes[1].replace("-", " ")}).status_code == 200
    assert c.req("GET", "/me/2fa", t).json()["recovery_left"] == 6
    with SessionLocal() as db:
        assert "recovery_code_used" in {a.action for a in db.scalars(select(AuditEvent).where(AuditEvent.actor_id == i))}


def test_lockout_after_five_wrong_passwords_and_admin_unlock(c, admin):
    email, t, i = mk(c)
    for _ in range(4):
        assert c.tc.post("/auth/login", json={"email": email, "password": "wrong-wrong-1"}).status_code == 401
    r = c.tc.post("/auth/login", json={"email": email, "password": "wrong-wrong-1"})
    assert r.status_code == 429
    r = c.tc.post("/auth/login", json={"email": email, "password": PW})      # even the right password is refused while locked
    assert r.status_code == 429 and "Invalid" not in r.text
    assert any(u["id"] == i and u["locked"] for u in c.req("GET", "/admin/users", admin).json())
    assert c.req("POST", f"/admin/users/{i}/unlock", t).status_code == 403
    assert c.req("POST", f"/admin/users/{i}/unlock", admin).status_code == 200
    assert c.tc.post("/auth/login", json={"email": email, "password": PW}).status_code == 200
    with SessionLocal() as db:
        acts = [a.action for a in db.scalars(select(AuditEvent).where(AuditEvent.actor_id.in_([i, 1])))]
        assert "account_locked" in acts
    assert c.req("POST", "/admin/users/999999/unlock", admin).status_code == 404


def test_lock_expires_and_success_resets_counter(c):
    email, t, i = mk(c)
    for _ in range(3):
        c.tc.post("/auth/login", json={"email": email, "password": "wrong-wrong-1"})
    assert c.tc.post("/auth/login", json={"email": email, "password": PW}).status_code == 200   # reset
    for _ in range(4):
        c.tc.post("/auth/login", json={"email": email, "password": "wrong-wrong-1"})            # 4 again: not locked, so counter was reset
    assert c.tc.post("/auth/login", json={"email": email, "password": PW}).status_code == 200
    for _ in range(5):
        c.tc.post("/auth/login", json={"email": email, "password": "wrong-wrong-1"})
    with SessionLocal() as db:
        u = db.get(User, i)
        u.locked_until = utcnow().replace(microsecond=0) - __import__("datetime").timedelta(seconds=1)
        db.commit()
    assert c.tc.post("/auth/login", json={"email": email, "password": PW}).status_code == 200


def test_unknown_email_looks_the_same_and_locks_in_memory(c):
    email = "nobody-" + uid()
    codes = [c.tc.post("/auth/login", json={"email": email, "password": "x-wrong-pass-1"}).status_code for _ in range(6)]
    assert codes == [401, 401, 401, 401, 429, 429]


def test_wrong_2fa_codes_lock_the_account(c):
    email, t, i = mk(c)
    totp, _, _ = enable(c, t)
    mt = c.tc.post("/auth/login", json={"email": email, "password": PW}).json()["mfa_token"]
    st = [c.tc.post("/auth/login/2fa", json={"mfa_token": mt, "code": "000000"}).status_code for _ in range(5)]
    assert st == [401, 401, 401, 401, 429]
    assert c.tc.post("/auth/login/2fa", json={"mfa_token": mt, "code": next_code(totp, totp.now())}).status_code == 429
    assert c.tc.post("/auth/login", json={"email": email, "password": PW}).status_code == 429


def test_disable_requires_password_and_code(c):
    email, t, i = mk(c)
    totp, codes, _ = enable(c, t)
    assert c.req("POST", "/me/2fa/disable", t, json={"password": "nope-nope-12", "code": next_code(totp, totp.now())}).status_code == 403
    assert c.req("POST", "/me/2fa/disable", t, json={"password": PW, "code": "000000"}).status_code == 403
    assert c.req("GET", "/me/2fa", t).json()["enabled"] is True
    assert c.req("POST", "/me/2fa/disable", t, json={"password": PW, "code": codes[0]}).status_code == 200     # recovery code accepted
    assert c.req("GET", "/me/2fa", t).json() == {"enabled": False, "recovery_left": 0}
    assert "token" in c.tc.post("/auth/login", json={"email": email, "password": PW}).json()
    with SessionLocal() as db:
        assert "2fa_disabled" in {a.action for a in db.scalars(select(AuditEvent).where(AuditEvent.actor_id == i))}
        assert db.get(User, i).totp_secret is None


def test_require_admin_2fa_blocks_admin_routes_until_enabled(c, admin):
    settings.require_admin_2fa = True
    try:
        assert c.req("GET", "/admin/users", admin).status_code == 403
        assert "Two-factor" in c.req("GET", "/admin/users", admin).json()["detail"]
        assert c.req("GET", "/me", admin).status_code == 200                       # still signed in
        totp, _, _ = enable(c, admin)                                              # can enable from the profile
        assert c.req("GET", "/admin/users", admin).status_code == 200
        assert c.req("POST", "/me/2fa/disable", admin, json={"password": "admin-pass-12345", "code": next_code(totp, totp.now())}).status_code == 200
        assert c.req("GET", "/admin/users", admin).status_code == 403
    finally:
        settings.require_admin_2fa = False
    assert c.req("GET", "/admin/users", admin).status_code == 200
