"""Tests for queries.upcoming_recurring + the dashboard "Upcoming recurring" card.

upcoming_recurring lists active recurring rules whose next occurrence falls within
the next N days, so the dashboard warns a user what is about to hit their account.
"""
from datetime import date, timedelta

from queries import upcoming_recurring


def _uid(app, username="tester"):
    from models import User
    with app.app_context():
        return User.query.filter_by(username=username).first().id


def _rule(app, uid, type_, amount, category, next_date,
          active=True, freq="monthly", note=""):
    from extensions import db
    from models import RecurringTransaction
    with app.app_context():
        db.session.add(RecurringTransaction(
            user_id=uid, type=type_, amount=amount, category=category,
            frequency=freq, next_date=next_date, active=active, note=note))
        db.session.commit()


def test_lists_due_rules_sorted_with_totals(app, client, auth_headers):
    uid = _uid(app)
    today = date(2026, 6, 10)
    _rule(app, uid, "expense", 50, "Phone", today + timedelta(days=5))
    _rule(app, uid, "expense", 1200, "Rent", today + timedelta(days=1))
    _rule(app, uid, "income", 3000, "Salary", today + timedelta(days=3))
    with app.app_context():
        res = upcoming_recurring(uid, days=14, today=today)
    cats = [i["category"] for i in res["due"]]
    assert cats == ["Rent", "Salary", "Phone"]            # soonest first
    assert res["due"][0]["days_until"] == 1
    assert res["total_expense"] == 1250.0 and res["total_income"] == 3000.0
    assert res["net"] == 1750.0


def test_excludes_out_of_window_past_and_inactive(app, client, auth_headers):
    uid = _uid(app)
    today = date(2026, 6, 10)
    _rule(app, uid, "expense", 10, "Soon", today + timedelta(days=2))
    _rule(app, uid, "expense", 20, "Later", today + timedelta(days=40))   # too far
    _rule(app, uid, "expense", 30, "Past", today - timedelta(days=1))     # already due
    _rule(app, uid, "expense", 40, "Off", today + timedelta(days=2),
          active=False)                                                   # inactive
    with app.app_context():
        res = upcoming_recurring(uid, days=14, today=today)
    assert [i["category"] for i in res["due"]] == ["Soon"]


def test_includes_boundaries_today_and_horizon(app, client, auth_headers):
    uid = _uid(app)
    today = date(2026, 6, 10)
    _rule(app, uid, "income", 5, "DueToday", today)
    _rule(app, uid, "expense", 7, "DueLast", today + timedelta(days=14))
    with app.app_context():
        res = upcoming_recurring(uid, days=14, today=today)
    days = {i["category"]: i["days_until"] for i in res["due"]}
    assert days == {"DueToday": 0, "DueLast": 14}


def test_no_rules_is_empty(app, client, auth_headers):
    with app.app_context():
        res = upcoming_recurring(_uid(app))
    assert res["due"] == [] and res["net"] == 0.0


def test_dashboard_shows_upcoming_card(app, client, auth_headers):
    uid = _uid(app)
    _rule(app, uid, "expense", 99, "Internet", date.today() + timedelta(days=2))
    client.post("/login", data={"username": "tester", "password": "secret1"},
                follow_redirects=True)
    page = client.get("/dashboard").data
    assert b"Upcoming recurring" in page
    assert b"Internet" in page
