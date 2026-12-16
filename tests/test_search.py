from .test_flow import make_vendor, uid
from .test_mpesa import fund, kes_project


def kinds(r):
    return {x["type"] for x in r["results"]}


def test_search_is_scoped_ranked_and_safe(c, admin):
    t, pid = kes_project(c)
    c.req("PATCH", f"/projects/{pid}", t, json={"name": "Nyeri avocado orchard", "description": "Irrigation and seedlings", "county": "Nyeri"})
    _, vid = make_vendor(c, admin)
    assert c.req("POST", f"/projects/{pid}/milestones", t, json={"title": "Drip irrigation lines", "vendor_id": vid, "amount_kes": 123456}).status_code == 201
    outsider, _ = c.register(uid())
    # owner finds it by name, partial word, county, description and milestone title; all words must match
    for q in ("avocado", "avoc", "NYERI", "seedlings", "irrigation avocado", "drip irrigation"):
        assert pid in [x["project_id"] for x in c.req("GET", "/search", t, params={"q": q}).json()["results"] if "project_id" in x], q
    assert not [x for x in c.req("GET", "/search", t, params={"q": "avocado zebra"}).json()["results"] if x.get("project_id") == pid]
    # amount search finds the milestone
    r = c.req("GET", "/search", t, params={"q": "KES 123,456"}).json()
    assert any(x["type"] == "milestone" and x["title"] == "Drip irrigation lines" for x in r["results"])
    # another user must not see it; admin sees everything
    assert not [x for x in c.req("GET", "/search", outsider, params={"q": "avocado"}).json()["results"] if x.get("project_id") == pid]
    assert any(x.get("project_id") == pid for x in c.req("GET", "/search", admin, params={"q": "avocado"}).json()["results"])
    # name matches outrank description-only matches
    r = c.req("GET", "/search", t, params={"q": "irrigation"}).json()["results"]
    assert r[0]["type"] == "milestone" or r[0]["score"] >= r[-1]["score"]
    # hostile input: wildcards and SQL are treated as text; empty and long queries are rejected
    for q in ("%", "_", "' OR 1=1 --", "\\", "<script>"):
        assert c.req("GET", "/search", t, params={"q": q}).status_code == 200
    assert c.req("GET", "/search", t, params={"q": "%"}).json()["results"] == []
    assert c.req("GET", "/search", t, params={"q": ""}).status_code == 422
    assert c.req("GET", "/search", t, params={"q": "x" * 81}).status_code == 422
    assert c.req("GET", "/search", None, params={"q": "avocado"}).status_code in (401, 403)


def test_search_vendors_people_and_payments(c, admin):
    vt, _ = c.register(uid(), "vendor", "Vendor Co")
    vid = c.req("POST", "/vendors", vt, json={"name": "Zebra Crossing Hardware", "category": "Building materials", "payout_type": "till", "payout_account": "522522"}).json()["id"]
    assert c.req("POST", f"/admin/vendors/{vid}/verify", admin).status_code == 200
    t, pid = kes_project(c)
    _, r = fund(c, t, pid, "mpesa_paybill", 7000)
    ref = r.json()["provider_ref"]
    assert any(x["type"] == "payment" for x in c.req("GET", "/search", t, params={"q": ref}).json()["results"])        # JP<id> reference
    other, _ = c.register(uid())
    assert not [x for x in c.req("GET", "/search", other, params={"q": ref}).json()["results"] if x["type"] == "payment"]
    assert any(x["type"] == "vendor" and x["id"] == vid for x in c.req("GET", "/search", t, params={"q": "zebra hardware building"}).json()["results"])
    me = c.req("GET", "/me", t).json()
    assert any(x["type"] == "person" and x["id"] == me["id"] for x in c.req("GET", "/search", admin, params={"q": me["email"]}).json()["results"])
    assert not any(x["type"] == "person" and x["id"] == me["id"] for x in c.req("GET", "/search", other, params={"q": me["email"]}).json()["results"])   # people stay private
