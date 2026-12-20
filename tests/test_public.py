import csv, io
from app import public


def join(c, **kw):
    body = {"name": "Amina Yusuf", "email": "amina@example.com", "country": "United Arab Emirates", "interest": "house", "lang": "en", **kw}
    return c.tc.post("/waitlist", json=body)


def test_landing_and_seo_files_are_public(c):
    r = c.tc.get("/")
    assert r.status_code == 200 and "gets things done" in r.text
    assert "Sitemap" in c.tc.get("/robots.txt").text and "<loc>" in c.tc.get("/sitemap.xml").text
    assert c.tc.get("/manifest.webmanifest").json()["start_url"] == "/app/"
    assert c.tc.get("/privacy").status_code == 200 and c.tc.get("/terms").status_code == 200
    d = c.tc.get("/public/rates").json()
    assert d["rates_to_kes"]["USD"] > 0 and d["spread_bps"] > 0 and d["indicative"] is True


def test_waitlist_validation_idempotence_honeypot_and_limit(c, admin):
    public._hits.clear()
    assert join(c, email="x" + "a@b.co").status_code == 201
    assert join(c, email="amina@example.com").status_code == 201
    assert join(c, email="AMINA@example.com").status_code == 201            # same address, idempotent, no error that leaks membership
    assert join(c, email="not-an-email").status_code == 422
    assert join(c, country="Atlantis").status_code == 422
    assert join(c, email="bot@example.com", website="http://spam").status_code == 201   # looks successful to the bot
    rows = c.req("GET", "/admin/waitlist", admin).json()
    emails = [x["email"] for x in rows["rows"]]
    assert emails.count("amina@example.com") == 1 and "bot@example.com" not in emails
    assert c.tc.get("/admin/waitlist").status_code in (401, 403)
    public._hits.clear()
    codes = [join(c, email=f"n{i}@example.com").status_code for i in range(8)]
    assert 429 in codes
    public._hits.clear()


def test_waitlist_csv_blocks_formula_injection(c, admin):
    public._hits.clear()
    assert join(c, name="=HYPERLINK(\"http://evil\")", email="csv@example.com").status_code == 201
    r = c.req("GET", "/admin/waitlist?format=csv", admin)
    assert r.headers["content-type"].startswith("text/csv")
    cell = next(row for row in csv.reader(io.StringIO(r.text)) if row[2] == "csv@example.com")[1]
    assert cell.startswith("'=")
    public._hits.clear()
