from tests.test_flow import uid


def test_overview_empty_sender(c):
    tok, _ = c.register(uid())
    d = c.req("GET", "/me/overview", tok).json()
    assert d["projects"] == [] and d["actions"] == [] and d["totals"]["funded_kes"] == 0
    assert len(d["months"]["labels"]) == 6 and d["months"]["funded"] == [0] * 6


def test_overview_follows_a_project_and_waiting_payment(c, admin):
    tok, _ = c.register(uid())
    r = c.req("POST", "/projects", tok, json={"name": "Home test", "kind": "house_build", "county": "Kiambu", "budget_kes": 100000})
    assert r.status_code == 201, r.text
    d = c.req("GET", "/me/overview", tok).json()
    assert [p["name"] for p in d["projects"]] == ["Home test"] and d["totals"]["budget_kes"] == 100000 and d["totals"]["unfunded_kes"] == 100000
    assert d["projects"][0]["role"] == "owner" and d["projects"][0]["stages"] == 0
    # someone else sees nothing of it
    other, _ = c.register(uid())
    assert c.req("GET", "/me/overview", other).json()["projects"] == []
    assert c.tc.get("/me/overview").status_code == 401
