"""Tests for queries.category_shifts + the dashboard "Spending shifts" card.

category_shifts reports which expense categories changed the most versus last
month (this month minus last), so the dashboard can answer "what did I start or
stop spending on?" rather than only this month's totals.
"""
from datetime import date

from queries import category_shifts, month_bounds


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


def test_computes_change_and_percent(app, client, auth_headers):
    # Food: 150 this month vs 100 last month -> +50 (+50%).
    _tx(client, auth_headers, "expense", 150, "Food", when=date(2026, 6, 5))
    _tx(client, auth_headers, "expense", 100, "Food", when=date(2026, 5, 5))
    with app.app_context():
        shifts = category_shifts(_uid(app), today=date(2026, 6, 15))
    food = next(s for s in shifts if s["category"] == "Food")
    assert food["this_month"] == 150.0 and food["last_month"] == 100.0
    assert food["change"] == 50.0 and food["percent_change"] == 50.0
    assert food["direction"] == "up"


def test_new_category_has_no_percent(app, client, auth_headers):
    # Travel spent only this month -> percent_change undefined (None), marked "new".
    _tx(client, auth_headers, "expense", 80, "Travel", when=date(2026, 6, 3))
    with app.app_context():
        shifts = category_shifts(_uid(app), today=date(2026, 6, 15))
    travel = next(s for s in shifts if s["category"] == "Travel")
    assert travel["last_month"] == 0.0 and travel["percent_change"] is None
    assert travel["direction"] == "up"


def test_dropped_category_counts_as_down(app, client, auth_headers):
    # Rent spent last month, not this month -> change is negative, direction down.
    _tx(client, auth_headers, "expense", 200, "Rent", when=date(2026, 5, 2))
    with app.app_context():
        shifts = category_shifts(_uid(app), today=date(2026, 6, 15))
    rent = next(s for s in shifts if s["category"] == "Rent")
    assert rent["this_month"] == 0.0 and rent["change"] == -200.0
    assert rent["direction"] == "down"


def test_unchanged_category_is_omitted_and_sorted_by_magnitude(app, client, auth_headers):
    # Food unchanged (50/50) -> omitted; Fun +120 and Gear -30 -> Fun ranks first.
    _tx(client, auth_headers, "expense", 50, "Food", when=date(2026, 6, 1))
    _tx(client, auth_headers, "expense", 50, "Food", when=date(2026, 5, 1))
    _tx(client, auth_headers, "expense", 120, "Fun", when=date(2026, 6, 2))
    _tx(client, auth_headers, "expense", 30, "Gear", when=date(2026, 5, 2))
    with app.app_context():
        shifts = category_shifts(_uid(app), today=date(2026, 6, 15))
    cats = [s["category"] for s in shifts]
    assert "Food" not in cats
    assert cats[0] == "Fun"
    assert abs(shifts[0]["change"]) >= abs(shifts[1]["change"])


def test_no_activity_is_empty(app, client, auth_headers):
    with app.app_context():
        assert category_shifts(_uid(app)) == []


def test_dashboard_shows_spending_shifts_card(client, auth_headers):
    client.post("/login", data={"username": "tester", "password": "secret1"},
                follow_redirects=True)
    _tx(client, auth_headers, "expense", 120, "Food", when=_this_month_day())
    _tx(client, auth_headers, "expense", 40, "Food", when=_prev_month_day())
    page = client.get("/dashboard").data
    assert b"Spending shifts" in page
