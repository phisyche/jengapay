"""Operational plumbing: security headers, request logs, rate limits, /ready and /metrics, optional Sentry."""
import json, logging, os, time
from collections import defaultdict, deque
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from sqlalchemy import text
from .config import settings

log = logging.getLogger("jengapay")
logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"), format="%(message)s")
_hits: dict[tuple, deque] = defaultdict(deque)
_stats = {"requests": defaultdict(int), "seconds": 0.0, "limited": 0}
LIMITED = (("/auth/", "auth", "rate_limit_auth"), ("/webhooks/", "hook", "rate_limit_hooks"))


def _ip(request: Request) -> str:
    return request.client.host if request.client else "?"


def setup(app: FastAPI):
    if os.getenv("SENTRY_DSN"):
        try:
            import sentry_sdk
            sentry_sdk.init(dsn=os.environ["SENTRY_DSN"], environment=settings.env, traces_sample_rate=float(os.getenv("SENTRY_TRACES", "0")))
        except ImportError:
            log.warning("SENTRY_DSN set but sentry-sdk is not installed")

    @app.middleware("http")
    async def ops_mw(request: Request, call_next):
        path, t0 = request.url.path, time.perf_counter()
        for prefix, bucket, attr in LIMITED:
            limit = getattr(settings, attr)
            if limit and path.startswith(prefix) and request.method == "POST":
                q, now = _hits[(bucket, _ip(request))], time.monotonic()
                while q and now - q[0] > 60:
                    q.popleft()
                if len(q) >= limit:
                    _stats["limited"] += 1
                    return JSONResponse({"detail": "Too many requests. Try again in a minute."}, status_code=429, headers={"Retry-After": "60"})
                q.append(now)
        resp = await call_next(request)
        dt = time.perf_counter() - t0
        resp.headers.update({"X-Content-Type-Options": "nosniff", "Referrer-Policy": "same-origin", "X-Frame-Options": "DENY",
                             "Permissions-Policy": "geolocation=(self), camera=(), microphone=()"})
        resp.headers.setdefault("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src https://fonts.gstatic.com; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'; object-src 'none'")
        if settings.env == "prod":
            resp.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        if path not in ("/health", "/ready", "/metrics") and not path.startswith("/app/"):
            _stats["requests"][f"{resp.status_code // 100}xx"] += 1
            _stats["seconds"] += dt
            log.info(json.dumps({"m": request.method, "p": path, "s": resp.status_code, "ms": round(dt * 1000, 1), "ip": _ip(request)}))
        return resp

    @app.get("/ready", include_in_schema=False)
    def ready():
        from .db import engine
        try:
            with engine.connect() as c:
                c.execute(text("select 1"))
        except Exception:
            raise HTTPException(503, "database unavailable")
        return {"ready": True}

    @app.get("/metrics", include_in_schema=False)
    def metrics(request: Request):
        tok = os.getenv("METRICS_TOKEN")
        if tok and request.headers.get("authorization") != f"Bearer {tok}":
            raise HTTPException(401)
        lines = [f'jengapay_http_requests_total{{class="{k}"}} {v}' for k, v in sorted(_stats["requests"].items())]
        lines += [f"jengapay_http_seconds_total {_stats['seconds']:.3f}", f"jengapay_rate_limited_total {_stats['limited']}"]
        try:
            from .realtime import hub
            lines.append(f"jengapay_sse_connections {len(hub._subs)}")
        except Exception:
            pass
        return PlainTextResponse("\n".join(lines) + "\n")
