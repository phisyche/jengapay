"""Password rules on every path that sets one: sign-up, change, admin create and admin edit."""
import pytest
from tests.test_flow import uid

PW = "correct-horse-1"


def reg(c, pw, email=None):
    return c.tc.post("/auth/register", json={"email": email or uid(), "name": "Pw Tester", "password": pw, "role": "diaspora", "country": "AE"})


@pytest.mark.parametrize("pw", ["a" * 9, "", "short1!", " " * 10, "\t" * 12])
def test_register_rejects_short_or_blank(c, pw):
    assert reg(c, pw).status_code == 422


@pytest.mark.parametrize("pw", ["Password123", "1234567890", "QWERTYUIOP", "change-me-now"])
def test_register_rejects_common_passwords(c, pw):
    r = reg(c, pw)
    assert r.status_code == 422 and "common" in r.text


def test_register_accepts_boundaries_and_unicode(c):
    assert reg(c, "a1b2c3d4e5").status_code == 201            # exactly 10
    assert reg(c, "x" * 128).status_code == 201               # exactly the maximum
    assert reg(c, "x" * 129).status_code == 422
    assert reg(c, "pass phrase with spaces ok").status_code == 201
    assert reg(c, "mchungwa-ya-Nairobi-é-ü").status_code == 201


def test_missing_password_is_rejected(c):
    r = c.tc.post("/auth/register", json={"email": uid(), "name": "No Pw", "role": "diaspora"})
    assert r.status_code == 422


def test_change_password_rules(c):
    email = uid()
    tok, _ = c.register(email)
    h = dict(token=tok)
    assert c.req("POST", "/me/password", json={"current": "wrong-password-1", "new": "brand-new-pass-9"}, **h).status_code == 403
    assert c.req("POST", "/me/password", json={"current": PW, "new": "short"}, **h).status_code == 422
    assert c.req("POST", "/me/password", json={"current": PW, "new": " " * 12}, **h).status_code == 422
    assert c.req("POST", "/me/password", json={"current": PW, "new": "1234567890"}, **h).status_code == 422
    assert c.req("POST", "/me/password", json={"current": PW, "new": "y" * 129}, **h).status_code == 422
    assert c.tc.post("/auth/login", json={"email": email, "password": PW}).status_code == 200      # nothing changed yet
    assert c.req("POST", "/me/password", json={"current": PW, "new": "brand-new-pass-9"}, **h).status_code == 200
    assert c.tc.post("/auth/login", json={"email": email, "password": PW}).status_code == 401      # old one is dead
    assert c.tc.post("/auth/login", json={"email": email, "password": "brand-new-pass-9"}).status_code == 200


def test_login_is_case_exact_on_password(c):
    email = uid()
    c.register(email)
    assert c.tc.post("/auth/login", json={"email": email, "password": PW.upper()}).status_code == 401


def test_admin_create_and_edit_user_passwords(c, admin):
    body = {"name": "Made By Admin", "email": uid(), "role": "family", "country": "KE", "password": "temp-pass-1234"}
    assert c.req("POST", "/admin/users", admin, json={**body, "password": "short"}).status_code == 422
    assert c.req("POST", "/admin/users", admin, json={**body, "password": " " * 11}).status_code == 422
    r = c.req("POST", "/admin/users", admin, json=body)
    assert r.status_code == 201, r.text
    assert c.tc.post("/auth/login", json={"email": body["email"], "password": "temp-pass-1234"}).status_code == 200
    uid_ = r.json()["id"]
    assert c.req("PATCH", f"/admin/users/{uid_}", admin, json={"password": "tiny"}).status_code == 422
    assert c.req("PATCH", f"/admin/users/{uid_}", admin, json={"password": "qwertyuiop"}).status_code == 422
    assert c.req("PATCH", f"/admin/users/{uid_}", admin, json={"name": "Renamed User"}).status_code == 200       # no password: unchanged
    assert c.tc.post("/auth/login", json={"email": body["email"], "password": "temp-pass-1234"}).status_code == 200
    assert c.req("PATCH", f"/admin/users/{uid_}", admin, json={"password": "fresh-pass-5678"}).status_code == 200
    assert c.tc.post("/auth/login", json={"email": body["email"], "password": "fresh-pass-5678"}).status_code == 200
    assert c.tc.post("/auth/login", json={"email": body["email"], "password": "temp-pass-1234"}).status_code == 401
