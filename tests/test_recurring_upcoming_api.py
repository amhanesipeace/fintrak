"""Tests for GET /api/recurring/upcoming (forward-looking recurring rules)."""
from datetime import date, timedelta


def _headers(client, username="upc"):
    r = client.post("/api/auth/register",
                    json={"username": username, "password": "secret1"})
    return {"Authorization": f"Bearer {r.get_json()['access_token']}"}


def _rule(client, headers, type_, amount, category, start_date, freq="monthly"):
    return client.post("/api/recurring", headers=headers,
                       json={"type": type_, "amount": amount, "category": category,
                             "frequency": freq, "start_date": start_date.isoformat()})


def test_lists_only_rules_due_within_window(client):
    h = _headers(client)
    _rule(client, h, "expense", 1200, "Rent", date.today() + timedelta(days=3))
    _rule(client, h, "expense", 20, "Later", date.today() + timedelta(days=40))
    r = client.get("/api/recurring/upcoming?days=14", headers=h)
    assert r.status_code == 200
    body = r.get_json()
    cats = [i["category"] for i in body["due"]]
    assert cats == ["Rent"]
    assert body["total_expense"] == 1200.0 and body["net"] == -1200.0
    assert body["days"] == 14


def test_sorted_soonest_first_with_days_until(client):
    h = _headers(client, "upc2")
    _rule(client, h, "income", 3000, "Salary", date.today() + timedelta(days=10))
    _rule(client, h, "expense", 50, "Phone", date.today() + timedelta(days=2))
    body = client.get("/api/recurring/upcoming", headers=h).get_json()
    assert [i["category"] for i in body["due"]] == ["Phone", "Salary"]
    assert body["due"][0]["days_until"] == 2


def test_days_param_is_validated_and_clamped(client):
    h = _headers(client, "upc3")
    _rule(client, h, "expense", 15, "Soon", date.today() + timedelta(days=200))
    # bad value -> 400
    assert client.get("/api/recurring/upcoming?days=abc", headers=h).status_code == 400
    # clamped to 365: a rule 200 days out is included
    body = client.get("/api/recurring/upcoming?days=100000", headers=h).get_json()
    assert body["days"] == 365
    assert [i["category"] for i in body["due"]] == ["Soon"]


def test_requires_authentication(client):
    assert client.get("/api/recurring/upcoming").status_code == 401


def test_documented_in_openapi(client):
    paths = client.get("/api/openapi.json").get_json()["paths"]
    assert "/recurring/upcoming" in paths
    assert paths["/recurring/upcoming"]["get"]["security"] == [{"Bearer": []}]
