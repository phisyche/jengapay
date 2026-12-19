"""Public, no-login surface: landing page data, waitlist, legal drafts, SEO files."""
import csv, io, time
from collections import defaultdict, deque
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, PlainTextResponse, Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .config import mid_rates, settings
from .db import get_db
from .models import User, WaitlistEntry
from .security import require_admin

r = APIRouter(tags=["public"])
WEB = Path(__file__).resolve().parent.parent / "web"
COUNTRIES = ["United Arab Emirates", "Saudi Arabia", "Qatar", "Kuwait", "Oman", "Bahrain", "United Kingdom", "United States", "Canada", "Australia", "Germany", "Other"]
INTERESTS = ("house", "business", "farm", "school", "family", "other")


@r.get("/public/rates")
def public_rates():
    """Indicative numbers for the landing calculator. The real quote is made at payment time."""
    from . import pricing
    return pricing.public_view()


_hits: dict[str, deque] = defaultdict(deque)


def _limited(ip: str, n: int = 6, per: int = 3600) -> bool:
    q, now = _hits[ip], time.time()
    while q and q[0] < now - per:
        q.popleft()
    if len(q) >= n:
        return True
    q.append(now)
    if len(_hits) > 5000:   # keep memory bounded
        for k in [k for k, v in _hits.items() if not v][:1000]:
            _hits.pop(k, None)
    return False


class WaitIn(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    email: str = Field(min_length=5, max_length=255)
    country: str = Field(max_length=40)
    interest: str = Field(max_length=20)
    lang: str = Field(default="en", pattern="^(en|sw)$")
    website: str = ""   # honeypot: real people never fill this

    @field_validator("email")
    @classmethod
    def _email(cls, v: str) -> str:
        v = v.strip().lower()
        if v.count("@") != 1 or "." not in v.split("@")[1] or " " in v or len(v.split("@")[0]) < 1:
            raise ValueError("Enter a valid email address")
        return v


@r.post("/waitlist", status_code=201)
def join_waitlist(body: WaitIn, request: Request, db: Session = Depends(get_db)):
    ip = request.client.host if request.client else "?"
    if body.website:
        return {"ok": True}   # pretend success to bots
    if body.country not in COUNTRIES or body.interest not in INTERESTS:
        raise HTTPException(422, "Choose a country and what you want to pay for")
    if _limited(ip):
        raise HTTPException(429, "Too many sign-ups from this network. Try again later.")
    if db.scalar(select(WaitlistEntry.id).where(WaitlistEntry.email == body.email)):
        return {"ok": True}   # idempotent, and does not reveal who is already on the list
    db.add(WaitlistEntry(email=body.email, name=body.name.strip(), country=body.country, interest=body.interest, lang=body.lang))
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
    return {"ok": True}


def _safe_cell(v: str) -> str:
    """Spreadsheet formula injection guard: a cell that starts with = + - @ or a control char gets a leading quote."""
    return "'" + v if v[:1] in ("=", "+", "-", "@", "\t", "\r") else v


@r.get("/admin/waitlist")
def list_waitlist(format: str = "json", admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    rows = db.scalars(select(WaitlistEntry).order_by(WaitlistEntry.id.desc()).limit(5000)).all()
    if format == "csv":
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["joined", "name", "email", "country", "interest", "language"])
        for x in rows:
            w.writerow([x.created_at.date().isoformat(), _safe_cell(x.name), _safe_cell(x.email), x.country, x.interest, x.lang])
        return Response(buf.getvalue(), media_type="text/csv", headers={"Content-Disposition": "attachment; filename=waitlist.csv"})
    by = {k: n for k, n in db.execute(select(WaitlistEntry.country, func.count()).group_by(WaitlistEntry.country))}
    return {"total": len(rows), "by_country": by, "rows": [{"id": x.id, "name": x.name, "email": x.email, "country": x.country, "interest": x.interest,
                                                              "lang": x.lang, "at": x.created_at.isoformat() + "Z"} for x in rows]}


# ---- static public pages ----
def _page(name: str):
    return FileResponse(WEB / name, headers={"Cache-Control": "public, max-age=300"})


@r.get("/", include_in_schema=False)
def landing():
    return _page("landing.html")


@r.get("/login", include_in_schema=False)
def login_alias():
    return _page("index.html")


@r.get("/privacy", include_in_schema=False)
@r.get("/terms", include_in_schema=False)
def legal():
    return _page("legal.html")


@r.get("/robots.txt", include_in_schema=False)
def robots():
    return PlainTextResponse("User-agent: *\nAllow: /\nDisallow: /app/\nDisallow: /admin\nSitemap: /sitemap.xml\n")


@r.get("/sitemap.xml", include_in_schema=False)
def sitemap(request: Request):
    base = str(request.base_url).rstrip("/")
    urls = "".join(f"<url><loc>{base}{p}</loc></url>" for p in ("/", "/privacy", "/terms"))
    return Response(f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{urls}</urlset>', media_type="application/xml")


@r.get("/manifest.webmanifest", include_in_schema=False)
def manifest():
    return Response('{"name":"JengaPay","short_name":"JengaPay","start_url":"/app/","display":"standalone","background_color":"#eef2ef","theme_color":"#0f7a4d",'
                    '"icons":[{"src":"/app/icon.svg","sizes":"any","type":"image/svg+xml","purpose":"any"}]}', media_type="application/manifest+json")
