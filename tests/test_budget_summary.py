"""Tests for queries.budget_summary + the budgets-page "Budget summary" card.

budget_summary is the portfolio-wide aggregate the budgets page lacked: total
budgeted, total spent against those budgets this month, what is left, the overall
share used, and how many categories are over.
"""
from queries import budget_summary, month_bounds


def _this_month_day():
    return month_bounds()[0]


def _uid(app, username="tester"):
    from models import User
    with app.app_context():
        return User.query.filter_by(username=username).first().id


def _budget(app, uid, category, amount):
    from extensions import db
    from models import Budget
    with app.app_context():
        db.session.add(Budget(user_id=uid, category=category, amount=amount))
        db.session.commit()


def _spend(client, auth_headers, amount, category, when=None):
    when = when or _this_month_day()
    return client.post("/api/transactions", headers=auth_headers,
                       json={"type": "expense", "amount": amount,
                             "category": category, "date": when.isoformat()})


def test_aggregates_limits_and_spending(app, client, auth_headers):
    uid = _uid(app)
    _budget(app, uid, "Food", 300)
    _budget(app, uid, "Fun", 100)
    _spend(client, auth_headers, 120, "Food")
    _spend(client, auth_headers, 40, "Fun")
    with app.app_context():
        s = budget_summary(uid)
    assert s["total_limit"] == 400.0 and s["total_spent"] == 160.0
    assert s["total_remaining"] == 240.0 and s["percent_used"] == 40.0
    assert s["count"] == 2 and s["over_count"] == 0


def test_counts_over_budget_categories(app, client, auth_headers):
    uid = _uid(app)
    _budget(app, uid, "Food", 100)
    _spend(client, auth_headers, 150, "Food")     # over
    with app.app_context():
        s = budget_summary(uid)
    assert s["over_count"] == 1
    assert s["total_remaining"] == -50.0


def test_only_budgeted_categories_count(app, client, auth_headers):
    uid = _uid(app)
    _budget(app, uid, "Food", 200)
    _spend(client, auth_headers, 50, "Food")
    _spend(client, auth_headers, 999, "Travel")    # unbudgeted -> ignored
    with app.app_context():
        s = budget_summary(uid)
    assert s["total_spent"] == 50.0


def test_percent_used_capped_at_100(app, client, auth_headers):
    uid = _uid(app)
    _budget(app, uid, "Food", 100)
    _spend(client, auth_headers, 500, "Food")
    with app.app_context():
        s = budget_summary(uid)
    assert s["percent_used"] == 100.0


def test_no_budgets_is_safe(app, client, auth_headers):
    with app.app_context():
        s = budget_summary(_uid(app))
    assert s["count"] == 0 and s["percent_used"] == 0.0 and s["total_limit"] == 0.0


def test_budgets_page_shows_summary_card(client, auth_headers):
    # auth_headers and the web login are the same user ("tester").
    client.post("/login", data={"username": "tester", "password": "secret1"},
                follow_redirects=True)
    client.post("/budgets/add", data={"category": "Food", "amount": "300"},
                follow_redirects=True)
    _spend(client, auth_headers, 120, "Food")
    page = client.get("/budgets").data
    assert b"Budget summary" in page
