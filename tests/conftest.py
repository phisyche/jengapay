import os, tempfile
_tmp = tempfile.mkdtemp()
os.environ.setdefault("DATABASE_URL", f"sqlite:///{_tmp}/t.db")
os.environ["APP_ENV"] = "dev"
os.environ["DEMO_MODE"] = "1"
os.environ["MESSENGER_LOOP"] = "0"
os.environ["DARAJA_SIM"] = "1"
os.environ["SIM_DELAY_S"] = "0"
os.environ["RATE_LIMIT_AUTH"] = "0"
os.environ["RATE_LIMIT_HOOKS"] = "0"
os.environ["ADMIN_EMAIL"] = "admin@example.com"
os.environ["ADMIN_PASSWORD"] = "admin-pass-12345"

import json
import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.security import sign_webhook


class Client:
    def __init__(self, tc):
        self.tc = tc

    def req(self, method, url, token=None, **kw):
        h = kw.pop("headers", {})
        if token:
            h["Authorization"] = f"Bearer {token}"
        return self.tc.request(method, url, headers=h, **kw)

    def register(self, email, role="diaspora", name="Test User"):
        r = self.tc.post("/auth/register", json={"email": email, "name": name, "password": "correct-horse-1", "role": role, "country": "AE"})
        assert r.status_code == 201, r.text
        return r.json()["token"], r.json()["user"]["id"]

    def login(self, email, pw):
        r = self.tc.post("/auth/login", json={"email": email, "password": pw})
        assert r.status_code == 200, r.text
        return r.json()["token"]

    def webhook(self, path, payload):
        body = json.dumps(payload).encode()
        return self.tc.post(path, content=body, headers={"x-signature": sign_webhook(body), "content-type": "application/json"})


@pytest.fixture(scope="session")
def c():
    with TestClient(app) as tc:
        yield Client(tc)


@pytest.fixture(scope="session")
def admin(c):
    return c.login("admin@example.com", "admin-pass-12345")
