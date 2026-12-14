"""Tests for queries.top_income_sources + the dashboard "Top income sources" card.

top_income_sources is the income-side mirror of top_spending_categories: it ranks
this month's income categories largest-first with each one's share of the month's
total income, so the dashboard shows where the money comes from, not only where it
goes.
"""
from queries import month_bounds, top_income_sources


def _this_month_day():
    return month_bounds()[0]


def _prev_month_day():
    from queries import _prev_month_bounds
    return _prev_month_bounds(month_bounds()[0])[0]


def _tx(client, auth_headers, type_, amount, category, when=None):
    when = when or _this_month_day()
    return client.post("/api/transactions", headers=auth_headers,
                       json={"type": type_, "amount": amount, "category": category,
                             "date": when.isoformat()})


def _uid(app, username="tester"):
    from models import User
    with app.app_context():
        return User.query.filter_by(username=username).first().id


# --- queries.top_income_sources ---------------------------------------------

def test_ranks_income_categories_with_shares(app, client, auth_headers):
    _tx(client, auth_headers, "income", 3000, "Salary")
    _tx(client, auth_headers, "income", 1000, "Freelance")
    with app.app_context():
        top = top_income_sources(_uid(app))
    assert [c["category"] for c in top] == ["Salary", "Freelance"]
    assert top[0] == {"category": "Salary", "amount": 3000.0, "percent": 75.0}
    assert top[1]["percent"] == 25.0


def test_respects_the_limit(app, client, auth_headers):
    for i in range(6):
        _tx(client, auth_headers, "income", 10 * (i + 1), f"Src{i}")
    with app.app_context():
        top = top_income_sources(_uid(app), limit=3)
    assert [c["amount"] for c in top] == [60.0, 50.0, 40.0]


def test_excludes_expenses_and_other_months(app, client, auth_headers):
    _tx(client, auth_headers, "income", 2000, "Salary")
    _tx(client, auth_headers, "expense", 9999, "Rent")                  # not income
    _tx(client, auth_headers, "income", 500, "Salary", when=_prev_month_day())
    with app.app_context():
        top = top_income_sources(_uid(app))
    assert top == [{"category": "Salary", "amount": 2000.0, "percent": 100.0}]


def test_empty_when_no_income(app, client, auth_headers):
    with app.app_context():
        assert top_income_sources(_uid(app)) == []


# --- dashboard card ---------------------------------------------------------

def test_dashboard_shows_top_income_card(client, auth_headers):
    client.post("/login", data={"username": "tester", "password": "secret1"},
                follow_redirects=True)
    _tx(client, auth_headers, "income", 3000, "Salary")
    page = client.get("/dashboard").data
    assert b"Top income sources" in page
    assert b"Salary" in page
