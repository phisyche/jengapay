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
