"""Tests for queries.top_spending_categories + the dashboard "Top categories" card.

top_spending_categories ranks this month's expense categories largest first and
reports each one's share of the month's total spending, for the dashboard card
and the /api/summary response.
"""
from queries import month_bounds, top_spending_categories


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


# --- queries.top_spending_categories ----------------------------------------

def test_ranks_by_amount_with_percent_of_total(app, client, auth_headers):
    _tx(client, auth_headers, "expense", 300, "Rent")
    _tx(client, auth_headers, "expense", 100, "Food")
    _tx(client, auth_headers, "expense", 100, "Food")   # Food totals 200
    with app.app_context():
        top = top_spending_categories(_uid(app))
    assert [c["category"] for c in top] == ["Rent", "Food"]
    assert top[0] == {"category": "Rent", "amount": 300.0, "percent": 60.0}
    assert top[1] == {"category": "Food", "amount": 200.0, "percent": 40.0}


def test_respects_the_limit(app, client, auth_headers):
    for i, cat in enumerate(["A", "B", "C", "D", "E", "F"]):
        _tx(client, auth_headers, "expense", 10 * (i + 1), cat)
    with app.app_context():
        top = top_spending_categories(_uid(app), limit=3)
    assert len(top) == 3
    # The three largest (F=60, E=50, D=40), largest first.
    assert [c["category"] for c in top] == ["F", "E", "D"]


def test_excludes_income_and_other_months(app, client, auth_headers):
    _tx(client, auth_headers, "expense", 250, "Rent")
    _tx(client, auth_headers, "income", 9999, "Salary")               # not spending
    _tx(client, auth_headers, "expense", 500, "Rent", _prev_month_day())  # last month
    with app.app_context():
        top = top_spending_categories(_uid(app))
    assert top == [{"category": "Rent", "amount": 250.0, "percent": 100.0}]


def test_empty_when_no_spending(app, client, auth_headers):
    with app.app_context():
        assert top_spending_categories(_uid(app)) == []


# --- dashboard card ---------------------------------------------------------

def test_dashboard_shows_top_categories_card(client, auth_headers):
    client.post("/login", data={"username": "tester", "password": "secret1"},
                follow_redirects=True)
    _tx(client, auth_headers, "expense", 300, "Rent")
    page = client.get("/dashboard").data
    assert b"Top categories" in page
    assert b"Rent" in page
