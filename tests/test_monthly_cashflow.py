"""Tests for queries.monthly_cashflow + the dashboard "This month" card.

monthly_cashflow summarises the current calendar month's income/expense/net and
the change versus the previous month, so the dashboard can answer "how am I doing
this month, better or worse than last" alongside the all-time balance.
"""
from queries import _prev_month_bounds, month_bounds


def _this_month_day():
    """A date safely inside the current month (the 1st)."""
    return month_bounds()[0]


def _last_month_day():
    """A date safely inside the previous month (its 1st)."""
    return _prev_month_bounds(month_bounds()[0])[0]


def _tx(client, auth_headers, type_, amount, when, category="Food"):
    return client.post("/api/transactions", headers=auth_headers,
                       json={"type": type_, "amount": amount, "category": category,
                             "date": when.isoformat()})


def _uid(app, username="tester"):
    from models import User
    with app.app_context():
        return User.query.filter_by(username=username).first().id


# --- queries.monthly_cashflow ----------------------------------------------

def test_cashflow_sums_only_current_month(app, client, auth_headers):
    from queries import monthly_cashflow
    _tx(client, auth_headers, "income", 1000, _this_month_day())
    _tx(client, auth_headers, "expense", 300, _this_month_day())
    _tx(client, auth_headers, "expense", 999, _last_month_day())   # excluded
    with app.app_context():
        cf = monthly_cashflow(_uid(app))
    assert cf["income"] == 1000.0
    assert cf["expense"] == 300.0
    assert cf["net"] == 700.0


def test_cashflow_deltas_versus_last_month(app, client, auth_headers):
    from queries import monthly_cashflow
    # Last month: net 400 (income 500, expense 100).
    _tx(client, auth_headers, "income", 500, _last_month_day())
    _tx(client, auth_headers, "expense", 100, _last_month_day())
    # This month: net 700 (income 1000, expense 300).
    _tx(client, auth_headers, "income", 1000, _this_month_day())
    _tx(client, auth_headers, "expense", 300, _this_month_day())
    with app.app_context():
        cf = monthly_cashflow(_uid(app))
    assert cf["prev_net"] == 400.0
    assert cf["net_delta"] == 300.0            # 700 - 400, a healthier month
    assert cf["income_delta"] == 500.0
    assert cf["expense_delta"] == 200.0        # spending up vs last month


def test_cashflow_zero_when_no_activity(app, client, auth_headers):
    from queries import monthly_cashflow
    with app.app_context():
        cf = monthly_cashflow(_uid(app))
    assert cf["income"] == 0.0 and cf["expense"] == 0.0 and cf["net"] == 0.0
    assert cf["net_delta"] == 0.0
    assert cf["month_label"] and cf["prev_label"]   # labels always present
    assert cf["savings_rate"] == 0.0                # no income -> defined as 0
    assert cf["savings_rate_delta"] == 0.0


def test_cashflow_savings_rate(app, client, auth_headers):
    from queries import monthly_cashflow
    # This month: kept 700 of 1000 income -> 70.0%.
    _tx(client, auth_headers, "income", 1000, _this_month_day())
    _tx(client, auth_headers, "expense", 300, _this_month_day())
    with app.app_context():
        cf = monthly_cashflow(_uid(app))
    assert cf["savings_rate"] == 70.0


def test_cashflow_savings_rate_delta_versus_last_month(app, client, auth_headers):
    from queries import monthly_cashflow
    # Last month saved 80% (net 400 of 500 income); this month 70% -> down 10 pts.
    _tx(client, auth_headers, "income", 500, _last_month_day())
    _tx(client, auth_headers, "expense", 100, _last_month_day())
    _tx(client, auth_headers, "income", 1000, _this_month_day())
    _tx(client, auth_headers, "expense", 300, _this_month_day())
    with app.app_context():
        cf = monthly_cashflow(_uid(app))
    assert cf["prev_savings_rate"] == 80.0
    assert cf["savings_rate"] == 70.0
    assert cf["savings_rate_delta"] == -10.0


# --- dashboard card ---------------------------------------------------------

def test_dashboard_shows_this_month_card(client, auth_headers):
    client.post("/login", data={"username": "tester", "password": "secret1"},
                follow_redirects=True)
    _tx(client, auth_headers, "income", 1000, _this_month_day())
    _tx(client, auth_headers, "expense", 300, _this_month_day())
    page = client.get("/dashboard").data
    assert b"This month" in page
    assert b"Net this month" in page
    assert b"Saved" in page              # savings-rate stat is rendered
