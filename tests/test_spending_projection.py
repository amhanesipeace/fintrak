"""Tests for queries.spending_projection + the dashboard "Spending pace" card.

spending_projection extrapolates this month's spending from the pace so far
(a linear run-rate) and compares the projection to last month's total, so the
dashboard can answer "where will I land by month-end?".
"""
from datetime import date

from queries import month_bounds, spending_projection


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


def test_projects_from_run_rate(app, client, auth_headers):
    # 100 spent by the 10th of a 30-day month -> run-rate 10/day -> 300 projected.
    _tx(client, auth_headers, "expense", 100, "Food", when=date(2026, 6, 1))
    with app.app_context():
        p = spending_projection(_uid(app), today=date(2026, 6, 10))
    assert p["spent"] == 100.0
    assert p["days_elapsed"] == 10 and p["days_in_month"] == 30
    assert p["daily_rate"] == 10.0 and p["projected"] == 300.0
    assert p["month_label"] == "June 2026"


def test_projection_uses_committed_data(app, client, auth_headers):
    start = _this_month_day()
    _tx(client, auth_headers, "expense", 60, "Food", when=start)
    with app.app_context():
        p = spending_projection(_uid(app), today=date.today())
    assert p["spent"] == 60.0
    assert p["days_in_month"] == month_bounds()[1].toordinal() - start.toordinal()
    # projected = (spent / days_elapsed) * days_in_month, from the UNrounded rate.
    assert p["daily_rate"] == round(60.0 / p["days_elapsed"], 2)
    assert p["projected"] == round(60.0 / p["days_elapsed"] * p["days_in_month"], 2)
    assert p["days_left"] == p["days_in_month"] - p["days_elapsed"]


def test_compares_to_previous_month(app, client, auth_headers):
    _tx(client, auth_headers, "expense", 50, "Food")
    _tx(client, auth_headers, "expense", 200, "Rent", when=_prev_month_day())
    with app.app_context():
        p = spending_projection(_uid(app))
    assert p["prev_total"] == 200.0
    assert p["projected_vs_prev"] == round(p["projected"] - 200.0, 2)


def test_no_spending_is_safe(app, client, auth_headers):
    with app.app_context():
        p = spending_projection(_uid(app))
    assert p["spent"] == 0.0 and p["projected"] == 0.0 and p["daily_rate"] == 0.0


def test_dashboard_shows_spending_pace_card(client, auth_headers):
    client.post("/login", data={"username": "tester", "password": "secret1"},
                follow_redirects=True)
    _tx(client, auth_headers, "expense", 120, "Food")
    page = client.get("/dashboard").data
    assert b"Spending pace" in page
    assert b"Projected month-end" in page
