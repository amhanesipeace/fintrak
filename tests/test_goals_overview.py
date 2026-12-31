"""Tests for queries.goals_overview + the dashboard "Savings goals" card.

goals_overview surfaces savings-goal progress on the dashboard: the goals needing
attention first, plus portfolio-wide totals for one at-a-glance progress figure.
"""
from datetime import date

from queries import goals_overview


def _uid(app, username="tester"):
    from models import User
    with app.app_context():
        return User.query.filter_by(username=username).first().id


def _goal(app, uid, name, target, saved, target_date=None):
    from extensions import db
    from models import SavingsGoal
    with app.app_context():
        db.session.add(SavingsGoal(user_id=uid, name=name, target_amount=target,
                                   current_amount=saved, target_date=target_date))
        db.session.commit()


def test_aggregates_totals_and_overall_percent(app, client, auth_headers):
    uid = _uid(app)
    _goal(app, uid, "Emergency", 1000, 250)
    _goal(app, uid, "Laptop", 1000, 750)
    with app.app_context():
        res = goals_overview(uid)
    assert res["total_target"] == 2000.0 and res["total_saved"] == 1000.0
    assert res["total_remaining"] == 1000.0
    assert res["overall_percent"] == 50.0
    assert res["count"] == 2 and res["reached_count"] == 0


def test_unreached_first_then_nearest_to_done(app, client, auth_headers):
    uid = _uid(app)
    _goal(app, uid, "Done", 100, 100)        # reached
    _goal(app, uid, "Far", 100, 10)          # 10%
    _goal(app, uid, "Close", 100, 90)        # 90%
    with app.app_context():
        res = goals_overview(uid)
    names = [g["name"] for g in res["goals"]]
    assert names == ["Close", "Far", "Done"]   # unreached (nearest first), then reached
    assert res["reached_count"] == 1


def test_overall_percent_capped_and_limit(app, client, auth_headers):
    uid = _uid(app)
    for i in range(7):
        _goal(app, uid, f"G{i}", 100, 120)   # each over-saved (reached, >100%)
    with app.app_context():
        res = goals_overview(uid, limit=5)
    assert len(res["goals"]) == 5            # capped by limit
    assert res["overall_percent"] == 100.0   # capped at 100
    assert res["count"] == 7 and res["reached_count"] == 7


def test_no_goals_is_empty_and_safe(app, client, auth_headers):
    with app.app_context():
        res = goals_overview(_uid(app))
    assert res["goals"] == [] and res["overall_percent"] == 0.0
    assert res["total_target"] == 0.0


def test_dashboard_shows_goals_card(app, client, auth_headers):
    uid = _uid(app)
    _goal(app, uid, "Vacation", 2000, 500)
    client.post("/login", data={"username": "tester", "password": "secret1"},
                follow_redirects=True)
    page = client.get("/dashboard").data
    assert b"Savings goals" in page
    assert b"Vacation" in page
