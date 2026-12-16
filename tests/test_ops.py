from app.config import settings


def test_security_headers_ready_and_metrics(c):
    r = c.tc.get("/health")
    assert r.headers["x-content-type-options"] == "nosniff" and r.headers["x-frame-options"] == "DENY"
    assert c.tc.get("/ready").json() == {"ready": True}
    c.tc.get("/health")
    m = c.tc.get("/metrics").text
    assert "jengapay_http_requests_total" in m and "jengapay_sse_connections" in m


def test_auth_rate_limit_returns_429_with_retry_after(c):
    settings.rate_limit_auth = 3
    try:
        codes = [c.tc.post("/auth/login", json={"email": "nobody@example.com", "password": "wrong-password-1"}).status_code for _ in range(6)]
    finally:
        settings.rate_limit_auth = 0
    assert codes[:3] == [401] * 3 and codes[3:] == [429] * 3


def test_migrations_fresh_stamped_and_idempotent(tmp_path, monkeypatch):
    import sqlalchemy as sa
    from app import migrate, db
    eng = sa.create_engine(f"sqlite:///{tmp_path}/m.db")
    monkeypatch.setattr(migrate, "engine", eng)
    monkeypatch.setattr(db, "engine", eng)
    assert migrate.run() == "migrated"
    assert migrate.run() == "upgraded"
    names = set(sa.inspect(eng).get_table_names())
    assert {"users", "projects", "uploads", "alembic_version"} <= names
    # a database built the old way (no alembic_version) is stamped, never recreated
    with eng.begin() as c:
        c.exec_driver_sql("DROP TABLE alembic_version")
    assert migrate.run() == "stamped"


def test_readiness_lists_gaps_for_admin_only(c, admin):
    t, _ = c.register("rd@example.com")
    assert c.req("GET", "/admin/readiness", t).status_code == 403
    r = c.req("GET", "/admin/readiness", admin).json()
    assert r["ready"] is False and any(not x["ok"] for x in r["checks"]) and all("fix" in x for x in r["checks"])
    from app.config import settings
    assert settings.jwt_secret not in str(r) and settings.webhook_secret not in str(r)
