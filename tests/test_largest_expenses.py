"""Tests for queries.largest_expenses + the dashboard "Biggest expenses" card.

largest_expenses lists this month's biggest individual expense transactions,
the companion to the by-category "Top categories" card: it surfaces the one-off
big charges that a category sum hides.
"""
from queries import largest_expenses, month_bounds


def _this_month_day():
    return month_bounds()[0]


def _prev_month_day():
    from queries import _prev_month_bounds
    return _prev_month_bounds(month_bounds()[0])[0]


def _tx(client, auth_headers, type_, amount, category, note=None, when=None):
    when = when or _this_month_day()
    body = {"type": type_, "amount": amount, "category": category,
            "date": when.isoformat()}
    if note is not None:
        body["note"] = note
    return client.post("/api/transactions", headers=auth_headers, json=body)


def _uid(app, username="tester"):
    from models import User
    with app.app_context():
        return User.query.filter_by(username=username).first().id


# --- queries.largest_expenses -----------------------------------------------

def test_ranks_individual_expenses_largest_first(app, client, auth_headers):
    _tx(client, auth_headers, "expense", 50, "Food")
    _tx(client, auth_headers, "expense", 900, "Rent", note="deposit")
    _tx(client, auth_headers, "expense", 120, "Transport")
    with app.app_context():
        big = largest_expenses(_uid(app))
    assert [e["amount"] for e in big] == [900.0, 120.0, 50.0]
    assert big[0] == {"date": _this_month_day().isoformat(), "category": "Rent",
                      "amount": 900.0, "note": "deposit"}
    # A transaction without a note comes back with an empty string, not None.
    assert big[2]["note"] == ""


def test_respects_the_limit(app, client, auth_headers):
    for i in range(6):
        _tx(client, auth_headers, "expense", 10 * (i + 1), "Food")
    with app.app_context():
        big = largest_expenses(_uid(app), limit=3)
    assert [e["amount"] for e in big] == [60.0, 50.0, 40.0]


def test_excludes_income_and_other_months(app, client, auth_headers):
    _tx(client, auth_headers, "expense", 250, "Rent")
    _tx(client, auth_headers, "income", 9999, "Salary")                 # not spending
    _tx(client, auth_headers, "expense", 500, "Rent", when=_prev_month_day())
    with app.app_context():
        big = largest_expenses(_uid(app))
    assert [e["amount"] for e in big] == [250.0]


def test_empty_when_no_spending(app, client, auth_headers):
    with app.app_context():
        assert largest_expenses(_uid(app)) == []


# --- dashboard card ---------------------------------------------------------

def test_dashboard_shows_biggest_expenses_card(client, auth_headers):
    client.post("/login", data={"username": "tester", "password": "secret1"},
                follow_redirects=True)
    _tx(client, auth_headers, "expense", 900, "Rent", note="deposit")
    page = client.get("/dashboard").data
    assert b"Biggest expenses" in page
    assert b"deposit" in page
