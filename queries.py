"""Reusable query helpers shared by the API and web views."""
from datetime import date, timedelta

from sqlalchemy import func

from extensions import db
from models import Budget, RecurringTransaction, SavingsGoal, Transaction

# A category this close to its limit (as a fraction) is flagged as a warning.
WARNING_THRESHOLD = 0.8


def month_bounds(today=None):
    """Return (first_of_this_month, first_of_next_month) as date objects."""
    today = today or date.today()
    start = today.replace(day=1)
    if start.month == 12:
        nxt = start.replace(year=start.year + 1, month=1)
    else:
        nxt = start.replace(month=start.month + 1)
    return start, nxt


def current_month_spending(user_id):
    """Return {category: total_expense} for the current calendar month."""
    start, nxt = month_bounds()
    rows = (db.session.query(Transaction.category,
                             func.coalesce(func.sum(Transaction.amount), 0.0))
            .filter(Transaction.user_id == user_id,
                    Transaction.type == "expense",
                    Transaction.date >= start, Transaction.date < nxt)
            .group_by(Transaction.category)
            .all())
    return {category: float(total) for category, total in rows}


def top_spending_categories(user_id, limit=5):
    """This month's biggest expense categories, largest first.

    Reuses :func:`current_month_spending` and returns a ranked list of
    ``{category, amount, percent}`` where ``percent`` is the share of this
    month's total spending (so a reader sees not just *how much* but *how much of
    the whole* each category is). At most ``limit`` categories are returned;
    an empty list when there has been no spending this month.
    """
    spending = current_month_spending(user_id)
    total = sum(spending.values())
    ranked = sorted(spending.items(), key=lambda kv: kv[1], reverse=True)
    out = []
    for category, amount in ranked[:limit]:
        percent = round(100 * amount / total, 1) if total else 0.0
        out.append({"category": category, "amount": round(amount, 2),
                    "percent": percent})
    return out


def current_month_income(user_id):
    """Return {category: total_income} for the current calendar month."""
    start, nxt = month_bounds()
    rows = (db.session.query(Transaction.category,
                             func.coalesce(func.sum(Transaction.amount), 0.0))
            .filter(Transaction.user_id == user_id,
                    Transaction.type == "income",
                    Transaction.date >= start, Transaction.date < nxt)
            .group_by(Transaction.category)
            .all())
    return {category: float(total) for category, total in rows}


def top_income_sources(user_id, limit=5):
    """This month's biggest income categories, largest first.

    The income-side mirror of :func:`top_spending_categories`: the dashboard shows
    where the money *goes* but not where it *comes from*, which matters for anyone
    with more than one income stream (salary, freelance, dividends). Returns a
    ranked list of ``{category, amount, percent}`` where ``percent`` is the share
    of this month's total income; at most ``limit`` entries, and an empty list
    when there has been no income this month.
    """
    income = current_month_income(user_id)
    total = sum(income.values())
    ranked = sorted(income.items(), key=lambda kv: kv[1], reverse=True)
    out = []
    for category, amount in ranked[:limit]:
        percent = round(100 * amount / total, 1) if total else 0.0
        out.append({"category": category, "amount": round(amount, 2),
                    "percent": percent})
    return out


def largest_expenses(user_id, limit=5, today=None):
    """This month's biggest individual expense transactions, largest first.

    The companion to :func:`top_spending_categories`: that aggregates spending by
    category, this surfaces the individual charges behind the total, so a reader
    can see the one-off big hits (a flight, a deposit) that a category sum hides.
    Ties are broken by most-recent date. Returns at most ``limit`` dicts
    ``{date, category, amount, note}``; an empty list when there has been no
    spending this month.
    """
    start, nxt = month_bounds(today)
    rows = (Transaction.query
            .filter(Transaction.user_id == user_id,
                    Transaction.type == "expense",
                    Transaction.date >= start, Transaction.date < nxt)
            .order_by(Transaction.amount.desc(), Transaction.date.desc())
            .limit(limit)
            .all())
    return [{"date": t.date.isoformat(), "category": t.category,
             "amount": round(t.amount, 2), "note": t.note or ""}
            for t in rows]


def _prev_month_bounds(start):
    """Given the first day of a month, return (first_of_previous, that_first)."""
    if start.month == 1:
        prev = start.replace(year=start.year - 1, month=12)
    else:
        prev = start.replace(month=start.month - 1)
    return prev, start


def _income_expense(user_id, start, nxt):
    """Summed income and expense for [start, nxt) as a (income, expense) tuple."""
    rows = (db.session.query(Transaction.type,
                             func.coalesce(func.sum(Transaction.amount), 0.0))
            .filter(Transaction.user_id == user_id,
                    Transaction.date >= start, Transaction.date < nxt)
            .group_by(Transaction.type)
            .all())
    totals = {t: float(v) for t, v in rows}
    return totals.get("income", 0.0), totals.get("expense", 0.0)


def monthly_cashflow(user_id, today=None):
    """This month's income/expense/net, with the change versus last month.

    The all-time balance on the dashboard answers "how much do I have"; this
    answers "how am I doing *this month*, and is it better or worse than last".
    Deltas are current minus previous, so a positive ``net_delta`` means a
    healthier month and a positive ``expense_delta`` means you are spending more.
    """
    start, nxt = month_bounds(today)
    income, expense = _income_expense(user_id, start, nxt)
    prev_start, prev_nxt = _prev_month_bounds(start)
    prev_income, prev_expense = _income_expense(user_id, prev_start, prev_nxt)
    net, prev_net = income - expense, prev_income - prev_expense
    # Savings rate = share of income kept (net / income). Undefined with no
    # income, reported as 0.0 then; the delta is in percentage points.
    rate = 100 * net / income if income else 0.0
    prev_rate = 100 * prev_net / prev_income if prev_income else 0.0
    return {
        "month_label": start.strftime("%B %Y"),
        "prev_label": prev_start.strftime("%B %Y"),
        "income": round(income, 2),
        "expense": round(expense, 2),
        "net": round(net, 2),
        "prev_income": round(prev_income, 2),
        "prev_expense": round(prev_expense, 2),
        "prev_net": round(prev_net, 2),
        "income_delta": round(income - prev_income, 2),
        "expense_delta": round(expense - prev_expense, 2),
        "net_delta": round(net - prev_net, 2),
        "savings_rate": round(rate, 1),
        "prev_savings_rate": round(prev_rate, 1),
        "savings_rate_delta": round(rate - prev_rate, 1),
    }


def spending_projection(user_id, today=None):
    """Project this month's total spending from the pace so far.

    The "This month" card shows what has been spent *to date*; this answers the
    forward-looking question "if I keep spending at this pace, where will I land by
    month-end, and how does that compare to last month?". The estimate is a simple
    linear run-rate: ``daily_rate = spent_so_far / days_elapsed`` and ``projected =
    daily_rate * days_in_month``. Returns a dict with the pieces the card needs
    (``spent``, ``days_elapsed``, ``days_in_month``, ``days_left``, ``daily_rate``,
    ``projected``, ``prev_total``, ``projected_vs_prev``, ``month_label``). With no
    spending yet the projection is 0.0 (never a division error).
    """
    today = today or date.today()
    start, nxt = month_bounds(today)
    days_in_month = (nxt - start).days
    days_elapsed = today.day                       # 1..days_in_month
    _, spent = _income_expense(user_id, start, nxt)
    daily_rate = spent / days_elapsed if days_elapsed else 0.0
    projected = daily_rate * days_in_month
    prev_start, _ = _prev_month_bounds(start)
    _, prev_spent = _income_expense(user_id, prev_start, start)
    return {
        "spent": round(spent, 2),
        "days_elapsed": days_elapsed,
        "days_in_month": days_in_month,
        "days_left": days_in_month - days_elapsed,
        "daily_rate": round(daily_rate, 2),
        "projected": round(projected, 2),
        "prev_total": round(prev_spent, 2),
        "projected_vs_prev": round(projected - prev_spent, 2),
        "month_label": start.strftime("%B %Y"),
    }


def _category_expense(user_id, start, nxt):
    """Return {category: total_expense} for [start, nxt)."""
    rows = (db.session.query(Transaction.category,
                             func.coalesce(func.sum(Transaction.amount), 0.0))
            .filter(Transaction.user_id == user_id,
                    Transaction.type == "expense",
                    Transaction.date >= start, Transaction.date < nxt)
            .group_by(Transaction.category)
            .all())
    return {category: float(total) for category, total in rows}


def category_shifts(user_id, limit=5, today=None):
    """Which categories changed the most in spending versus last month.

    ``top_spending_categories`` shows this month's biggest categories and
    ``monthly_cashflow`` shows the overall month-over-month totals; neither shows
    *which categories* drove the change. This fills that gap: for every category
    spent on in either month it computes the change (this month minus last) and
    returns the biggest movers, largest absolute change first, so the dashboard can
    answer "what did I start (or stop) spending on?".

    Each entry is ``{category, this_month, last_month, change, percent_change,
    direction}``. ``percent_change`` is ``None`` for a brand-new category (nothing
    last month, so the percentage is undefined); ``direction`` is ``"up"``,
    ``"down"`` or ``"flat"``. Categories with no change are omitted, and at most
    ``limit`` are returned; an empty list when nothing moved.
    """
    start, nxt = month_bounds(today)
    prev_start, _ = _prev_month_bounds(start)
    this_month = _category_expense(user_id, start, nxt)
    last_month = _category_expense(user_id, prev_start, start)
    out = []
    for category in set(this_month) | set(last_month):
        now = this_month.get(category, 0.0)
        prev = last_month.get(category, 0.0)
        change = now - prev
        if round(change, 2) == 0.0:
            continue
        percent = round(100 * change / prev, 1) if prev else None
        out.append({
            "category": category,
            "this_month": round(now, 2),
            "last_month": round(prev, 2),
            "change": round(change, 2),
            "percent_change": percent,
            "direction": "up" if change > 0 else "down",
        })
    out.sort(key=lambda m: abs(m["change"]), reverse=True)
    return out[:limit]


def upcoming_recurring(user_id, days=14, today=None):
    """Active recurring rules due in the next ``days`` days, soonest first.

    Recurring rules are materialised into real transactions by a Celery task when
    their ``next_date`` arrives (see ``recurring.py``), but nothing on the dashboard
    tells a user what is *about to* hit their account. This surfaces that: every
    active rule whose ``next_date`` falls in ``[today, today + days]``, soonest
    first, with how many days away each is and the net effect of the window.

    Returns ``{due, total_expense, total_income, net, days, horizon}`` where each
    item is ``{type, amount, category, note, frequency, next_date, days_until}``.
    ``net`` is income minus expense over the window (negative = more going out).
    An empty ``due`` list when nothing is due soon.
    """
    today = today or date.today()
    horizon = today + timedelta(days=days)
    rules = (RecurringTransaction.query
             .filter(RecurringTransaction.user_id == user_id,
                     RecurringTransaction.active.is_(True),
                     RecurringTransaction.next_date >= today,
                     RecurringTransaction.next_date <= horizon)
             .order_by(RecurringTransaction.next_date.asc())
             .all())
    due, total_expense, total_income = [], 0.0, 0.0
    for r in rules:
        if r.type == "expense":
            total_expense += r.amount
        else:
            total_income += r.amount
        due.append({
            "type": r.type,
            "amount": round(r.amount, 2),
            "category": r.category,
            "note": r.note or "",
            "frequency": r.frequency,
            "next_date": r.next_date.isoformat(),
            "days_until": (r.next_date - today).days,
        })
    return {
        "due": due,
        "total_expense": round(total_expense, 2),
        "total_income": round(total_income, 2),
        "net": round(total_income - total_expense, 2),
        "days": days,
        "horizon": horizon.isoformat(),
    }


def goals_overview(user_id, limit=5):
    """Savings-goal progress for the dashboard: the goals plus aggregate totals.

    The goals *page* lists every goal, but the dashboard has no at-a-glance read of
    how saving is going. This returns the goals that still need attention first
    (unreached before reached, then nearest to done), capped at ``limit``, together
    with portfolio-wide totals so the card can show one overall progress figure.

    Returns ``{goals, total_target, total_saved, total_remaining, overall_percent,
    count, reached_count}``; ``goals`` are ``SavingsGoal.to_dict()`` entries.
    ``overall_percent`` is capped at 100 and is 0.0 when there is no target yet.
    An empty ``goals`` list when the user has set none.
    """
    rows = SavingsGoal.query.filter_by(user_id=user_id).all()
    goals = [g.to_dict() for g in rows]
    total_target = sum(g["target_amount"] for g in goals)
    total_saved = sum(g["current_amount"] for g in goals)
    reached = sum(1 for g in goals if g["reached"])
    # Unreached first, then nearest to completion (highest progress) first.
    goals.sort(key=lambda g: (g["reached"], -g["progress_percent"]))
    overall = round(min(100 * total_saved / total_target, 100), 1) if total_target else 0.0
    return {
        "goals": goals[:limit],
        "total_target": round(total_target, 2),
        "total_saved": round(total_saved, 2),
        "total_remaining": round(max(total_target - total_saved, 0.0), 2),
        "overall_percent": overall,
        "count": len(goals),
        "reached_count": reached,
    }


def budget_summary(user_id):
    """Portfolio-wide budget health for the current month.

    ``budget_alerts`` lists the individual categories that need attention; this is
    the one-line aggregate the budgets page lacked: total budgeted, total spent
    against those budgets this month, what is left, the overall share used, and how
    many categories are over. Only spending in *budgeted* categories counts toward
    ``total_spent`` (an unbudgeted category is not measured against a limit).

    Returns ``{total_limit, total_spent, total_remaining, percent_used, count,
    over_count}``. ``percent_used`` is capped at 100 and is 0.0 with no budgets.
    """
    spending = current_month_spending(user_id)
    budgets = Budget.query.filter_by(user_id=user_id).all()
    total_limit = sum(b.amount for b in budgets)
    total_spent = sum(spending.get(b.category, 0.0) for b in budgets)
    over_count = sum(1 for b in budgets
                     if b.amount and spending.get(b.category, 0.0) > b.amount)
    percent = round(min(100 * total_spent / total_limit, 100), 1) if total_limit else 0.0
    return {
        "total_limit": round(total_limit, 2),
        "total_spent": round(total_spent, 2),
        "total_remaining": round(total_limit - total_spent, 2),
        "percent_used": percent,
        "count": len(budgets),
        "over_count": over_count,
    }


def budget_alerts(user_id):
    """Categories at or near their monthly budget, worst first.

    Returns a list of dicts for every budgeted category whose spending this
    month has reached the warning threshold (80%). Each entry carries the limit,
    the amount spent, the percentage used (capped at 100 for the bar), how much
    is left, and a status of ``"over"`` (>= 100%) or ``"warning"`` (80-99%).
    Categories comfortably under budget are omitted so the dashboard only shows
    what needs attention.
    """
    spending = current_month_spending(user_id)
    alerts = []
    for b in Budget.query.filter_by(user_id=user_id).all():
        spent = spending.get(b.category, 0.0)
        if not b.amount or spent < b.amount * WARNING_THRESHOLD:
            continue
        ratio = spent / b.amount
        alerts.append({
            "category": b.category,
            "limit": b.amount,
            "spent": round(spent, 2),
            "remaining": round(b.amount - spent, 2),
            "percent": min(100, round(100 * ratio)),
            "status": "over" if spent >= b.amount else "warning",
        })
    alerts.sort(key=lambda a: a["spent"] / a["limit"], reverse=True)
    return alerts
