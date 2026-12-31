"""RESTful JSON API.

Auth (JWT):
    POST /api/auth/register   -> create account, returns tokens
    POST /api/auth/login      -> returns access + refresh tokens
    POST /api/auth/refresh    -> new access token (send refresh token)
    GET  /api/me              -> current user

Data (JWT bearer token OR session cookie):
    GET/POST     /api/transactions
    DELETE       /api/transactions/<id>
    GET          /api/summary
    GET          /api/quotes?symbols=AAPL,MSFT
    GET          /api/portfolio
"""
from datetime import date, datetime

import csv
import io

from flask import Blueprint, jsonify, request, g, Response
from flask_jwt_extended import (create_access_token, create_refresh_token,
                                jwt_required, get_jwt_identity)
from sqlalchemy import func

import market
from extensions import db, limiter
from models import (Transaction, Holding, User, Budget, RecurringTransaction,
                    SavingsGoal)
from queries import (current_month_spending, top_spending_categories,
                     upcoming_recurring)
from recurring import process_due_recurring
from security import auth_required

api = Blueprint("api", __name__, url_prefix="/api")


# --------------------------------------------------------------------------- #
#  Auth
# --------------------------------------------------------------------------- #
def _tokens(user):
    identity = str(user.id)
    return {
        "access_token": create_access_token(identity=identity),
        "refresh_token": create_refresh_token(identity=identity),
        "user": {"id": user.id, "username": user.username, "email": user.email},
    }


@api.route("/auth/register", methods=["POST"])
@limiter.limit("5 per hour")
def register():
    data = request.get_json(silent=True) or {}
    username = (data.get("username") or "").strip()
    email = (data.get("email") or "").strip() or None
    password = data.get("password") or ""

    if not username or not password:
        return jsonify({"error": "username and password are required"}), 400
    if len(password) < 6:
        return jsonify({"error": "password must be at least 6 characters"}), 400
    if User.query.filter_by(username=username).first():
        return jsonify({"error": "username already taken"}), 409
    if email and User.query.filter_by(email=email).first():
        return jsonify({"error": "email already registered"}), 409

    user = User(username=username, email=email)
    user.set_password(password)
    db.session.add(user)
    db.session.commit()
    return jsonify(_tokens(user)), 201


@api.route("/auth/login", methods=["POST"])
@limiter.limit("10 per minute")
def login():
    data = request.get_json(silent=True) or {}
    user = User.query.filter_by(username=(data.get("username") or "").strip()).first()
    if not user or not user.check_password(data.get("password") or ""):
        return jsonify({"error": "invalid username or password"}), 401
    return jsonify(_tokens(user))


@api.route("/auth/refresh", methods=["POST"])
@jwt_required(refresh=True)
def refresh():
    return jsonify({"access_token": create_access_token(identity=get_jwt_identity())})


@api.route("/me")
@auth_required
def me():
    user = db.session.get(User, g.user_id)
    return jsonify({"id": user.id, "username": user.username, "email": user.email})


# --------------------------------------------------------------------------- #
#  Data
# --------------------------------------------------------------------------- #
def _sum(user_id, t_type):
    return float(db.session.query(func.coalesce(func.sum(Transaction.amount), 0.0))
                 .filter_by(user_id=user_id, type=t_type).scalar())


@api.route("/summary")
@auth_required
def summary():
    income = _sum(g.user_id, "income")
    expense = _sum(g.user_id, "expense")
    return jsonify({"income": income, "expense": expense,
                    "balance": income - expense,
                    "top_categories": top_spending_categories(g.user_id)})


def _filtered_tx_query():
    """Build the current user's transaction query from request filters
    (type, category, from/to dates). Returns None if a date is malformed."""
    query = Transaction.query.filter_by(user_id=g.user_id)

    t_type = request.args.get("type")
    if t_type in ("income", "expense"):
        query = query.filter_by(type=t_type)

    category = request.args.get("category")
    if category:
        query = query.filter_by(category=category)

    try:
        if request.args.get("from"):
            query = query.filter(Transaction.date >= datetime.strptime(
                request.args["from"], "%Y-%m-%d").date())
        if request.args.get("to"):
            query = query.filter(Transaction.date <= datetime.strptime(
                request.args["to"], "%Y-%m-%d").date())
    except ValueError:
        return None

    return query.order_by(Transaction.date.desc(), Transaction.id.desc())


@api.route("/transactions.csv")
@auth_required
def transactions_csv():
    """Export the user's transactions as CSV (respects the same filters)."""
    query = _filtered_tx_query()
    if query is None:
        return jsonify({"error": "invalid date (use YYYY-MM-DD)"}), 400

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["date", "type", "category", "amount", "note"])
    for t in query.all():
        writer.writerow([t.date.isoformat(), t.type, t.category,
                         f"{t.amount:.2f}", t.note or ""])

    return Response(buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition":
                             "attachment; filename=transactions.csv"})


@api.route("/transactions", methods=["GET", "POST"])
@auth_required
def transactions():
    if request.method == "POST":
        data = request.get_json(force=True, silent=True) or {}
        try:
            t_type = data["type"]
            amount = float(data["amount"])
            if t_type not in ("income", "expense") or amount <= 0:
                raise ValueError
            d = (datetime.strptime(data["date"], "%Y-%m-%d").date()
                 if data.get("date") else date.today())
            txn = Transaction(user_id=g.user_id, type=t_type,
                              amount=round(amount, 2),
                              category=data.get("category", "Other"),
                              note=data.get("note", ""), date=d)
            db.session.add(txn)
            db.session.commit()
            return jsonify(txn.to_dict()), 201
        except (KeyError, ValueError, TypeError):
            return jsonify({"error": "invalid payload"}), 400

    # GET: paginated + filterable list.
    query = _filtered_tx_query()
    if query is None:
        return jsonify({"error": "invalid date (use YYYY-MM-DD)"}), 400

    try:
        page = max(1, int(request.args.get("page", 1)))
        per_page = min(200, max(1, int(request.args.get("per_page", 50))))
    except ValueError:
        return jsonify({"error": "invalid page/per_page"}), 400

    query = query.order_by(Transaction.date.desc(), Transaction.id.desc())
    total = query.count()
    items = query.offset((page - 1) * per_page).limit(per_page).all()

    return jsonify({
        "items": [t.to_dict() for t in items],
        "page": page,
        "per_page": per_page,
        "total": total,
        "pages": (total + per_page - 1) // per_page,
    })


@api.route("/transactions/<int:tid>", methods=["DELETE"])
@auth_required
def delete_transaction(tid):
    txn = Transaction.query.filter_by(id=tid, user_id=g.user_id).first()
    if not txn:
        return jsonify({"error": "not found"}), 404
    db.session.delete(txn)
    db.session.commit()
    return jsonify({"deleted": tid})


@api.route("/transactions/<int:tid>", methods=["PUT", "PATCH"])
@auth_required
def update_transaction(tid):
    txn = Transaction.query.filter_by(id=tid, user_id=g.user_id).first()
    if not txn:
        return jsonify({"error": "not found"}), 404

    data = request.get_json(force=True, silent=True) or {}
    try:
        # Partial update: fields absent from the body keep their current value,
        # but the resulting transaction must still be valid.
        t_type = data.get("type", txn.type)
        amount = float(data.get("amount", txn.amount))
        if t_type not in ("income", "expense") or amount <= 0:
            raise ValueError
        if data.get("date"):
            txn.date = datetime.strptime(data["date"], "%Y-%m-%d").date()
        txn.type = t_type
        txn.amount = round(amount, 2)
        txn.category = data.get("category", txn.category)
        if "note" in data:
            txn.note = data["note"]
        db.session.commit()
        return jsonify(txn.to_dict())
    except (KeyError, ValueError, TypeError):
        db.session.rollback()
        return jsonify({"error": "invalid payload"}), 400


@api.route("/quotes")
@auth_required
def quotes():
    raw = request.args.get("symbols", "")
    symbols = [s.strip() for s in raw.split(",") if s.strip()] \
        or [s["symbol"] for s in market.STOCKS]
    return jsonify(market.get_quotes(symbols))


@api.route("/portfolio")
@auth_required
def portfolio():
    holdings = Holding.query.filter_by(user_id=g.user_id).all()
    prices = market.get_quotes([h.symbol for h in holdings]) if holdings else {}
    rows, total = [], 0.0
    for h in holdings:
        price = prices.get(h.symbol) or 0.0
        value = price * h.quantity
        total += value
        rows.append({**h.to_dict(), "price": price, "value": round(value, 2)})
    rows.sort(key=lambda r: r["value"], reverse=True)
    return jsonify({"total": round(total, 2), "holdings": rows})


# --------------------------------------------------------------------------- #
#  Budgets (monthly spending limits per category)
# --------------------------------------------------------------------------- #
def _budget_status(budget, spending):
    spent = spending.get(budget.category, 0.0)
    return {
        **budget.to_dict(),
        "spent": round(spent, 2),
        "remaining": round(budget.amount - spent, 2),
        "percent": round(100 * spent / budget.amount, 1) if budget.amount else 0.0,
        "over_budget": spent > budget.amount,
    }


@api.route("/budgets")
@auth_required
def list_budgets():
    spending = current_month_spending(g.user_id)
    budgets = (Budget.query.filter_by(user_id=g.user_id)
               .order_by(Budget.category).all())
    return jsonify([_budget_status(b, spending) for b in budgets])


@api.route("/budgets", methods=["POST"])
@auth_required
def create_budget():
    data = request.get_json(silent=True) or {}
    category = (data.get("category") or "").strip()
    try:
        amount = float(data["amount"])
        if not category or amount <= 0:
            raise ValueError
    except (KeyError, ValueError, TypeError):
        return jsonify({"error": "invalid payload"}), 400
    if Budget.query.filter_by(user_id=g.user_id, category=category).first():
        return jsonify({"error": "budget for this category already exists"}), 409
    budget = Budget(user_id=g.user_id, category=category, amount=round(amount, 2))
    db.session.add(budget)
    db.session.commit()
    return jsonify(budget.to_dict()), 201


@api.route("/budgets/<int:bid>", methods=["PUT", "PATCH"])
@auth_required
def update_budget(bid):
    budget = Budget.query.filter_by(id=bid, user_id=g.user_id).first()
    if not budget:
        return jsonify({"error": "not found"}), 404
    data = request.get_json(silent=True) or {}
    try:
        amount = float(data.get("amount", budget.amount))
        if amount <= 0:
            raise ValueError
    except (ValueError, TypeError):
        return jsonify({"error": "invalid payload"}), 400
    budget.amount = round(amount, 2)
    if data.get("category"):
        budget.category = data["category"].strip()
    db.session.commit()
    return jsonify(budget.to_dict())


@api.route("/budgets/<int:bid>", methods=["DELETE"])
@auth_required
def delete_budget(bid):
    budget = Budget.query.filter_by(id=bid, user_id=g.user_id).first()
    if not budget:
        return jsonify({"error": "not found"}), 404
    db.session.delete(budget)
    db.session.commit()
    return jsonify({"deleted": bid})


# --- Recurring transactions -------------------------------------------------

@api.route("/recurring")
@auth_required
def list_recurring():
    rules = (RecurringTransaction.query.filter_by(user_id=g.user_id)
             .order_by(RecurringTransaction.next_date).all())
    return jsonify([r.to_dict() for r in rules])


@api.route("/recurring/upcoming")
@auth_required
def upcoming_recurring_rules():
    """Active recurring rules due within the next ``days`` days (default 14).

    The read-only forward-looking companion to ``GET /recurring``: instead of every
    rule, only those about to fire, soonest first, with the net effect of the
    window. ``days`` is clamped to 1..365.
    """
    try:
        days = int(request.args.get("days", 14))
    except (TypeError, ValueError):
        return jsonify({"error": "invalid days"}), 400
    days = max(1, min(days, 365))
    return jsonify(upcoming_recurring(g.user_id, days=days))


@api.route("/recurring", methods=["POST"])
@auth_required
def create_recurring():
    data = request.get_json(silent=True) or {}
    ttype = (data.get("type") or "").strip()
    category = (data.get("category") or "").strip()
    frequency = (data.get("frequency") or "").strip()
    note = (data.get("note") or "").strip() or None
    try:
        amount = float(data["amount"])
        if (amount <= 0 or ttype not in ("income", "expense")
                or not category
                or frequency not in RecurringTransaction.FREQUENCIES):
            raise ValueError
    except (KeyError, ValueError, TypeError):
        return jsonify({"error": "invalid payload"}), 400

    start = data.get("start_date")
    if start:
        try:
            next_date = date.fromisoformat(start)
        except (ValueError, TypeError):
            return jsonify({"error": "invalid start_date"}), 400
    else:
        next_date = date.today()

    rule = RecurringTransaction(
        user_id=g.user_id, type=ttype, amount=round(amount, 2),
        category=category, note=note, frequency=frequency, next_date=next_date,
    )
    db.session.add(rule)
    db.session.commit()
    return jsonify(rule.to_dict()), 201


@api.route("/recurring/<int:rid>", methods=["PUT", "PATCH"])
@auth_required
def update_recurring(rid):
    rule = RecurringTransaction.query.filter_by(id=rid, user_id=g.user_id).first()
    if not rule:
        return jsonify({"error": "not found"}), 404
    data = request.get_json(silent=True) or {}
    if "amount" in data:
        try:
            amount = float(data["amount"])
            if amount <= 0:
                raise ValueError
        except (ValueError, TypeError):
            return jsonify({"error": "invalid payload"}), 400
        rule.amount = round(amount, 2)
    if data.get("category"):
        rule.category = data["category"].strip()
    if "note" in data:
        rule.note = (data.get("note") or "").strip() or None
    if data.get("frequency"):
        if data["frequency"] not in RecurringTransaction.FREQUENCIES:
            return jsonify({"error": "invalid payload"}), 400
        rule.frequency = data["frequency"]
    if "active" in data:
        rule.active = bool(data["active"])
    if data.get("next_date"):
        try:
            rule.next_date = date.fromisoformat(data["next_date"])
        except (ValueError, TypeError):
            return jsonify({"error": "invalid payload"}), 400
    db.session.commit()
    return jsonify(rule.to_dict())


@api.route("/recurring/<int:rid>", methods=["DELETE"])
@auth_required
def delete_recurring(rid):
    rule = RecurringTransaction.query.filter_by(id=rid, user_id=g.user_id).first()
    if not rule:
        return jsonify({"error": "not found"}), 404
    db.session.delete(rule)
    db.session.commit()
    return jsonify({"deleted": rid})


@api.route("/recurring/run", methods=["POST"])
@auth_required
def run_recurring():
    """Materialise this user's due rules now (also runs daily via Celery beat)."""
    created = process_due_recurring(user_id=g.user_id)
    return jsonify({"created": created})


# --- Savings goals ----------------------------------------------------------
#
# A goal is a named savings target (e.g. "Emergency fund") with progress tracked
# by contributions. Complements budgets: budgets cap category spending, goals
# track saving toward a target.

def _parse_goal_date(data, current=None):
    """Return the parsed target_date, or raise ValueError on a bad string.

    Missing key -> keep ``current``; explicit null -> clear it.
    """
    if "target_date" not in data:
        return current
    raw = data["target_date"]
    if not raw:
        return None
    return datetime.strptime(raw, "%Y-%m-%d").date()


@api.route("/goals")
@auth_required
def list_goals():
    goals = (SavingsGoal.query.filter_by(user_id=g.user_id)
             .order_by(SavingsGoal.name).all())
    return jsonify([goal.to_dict() for goal in goals])


@api.route("/goals", methods=["POST"])
@auth_required
def create_goal():
    data = request.get_json(silent=True) or {}
    name = (data.get("name") or "").strip()
    try:
        target = float(data["target_amount"])
        current = float(data.get("current_amount", 0) or 0)
        if not name or target <= 0 or current < 0:
            raise ValueError
        target_date = _parse_goal_date(data)
    except (KeyError, ValueError, TypeError):
        return jsonify({"error": "invalid payload"}), 400
    if SavingsGoal.query.filter_by(user_id=g.user_id, name=name).first():
        return jsonify({"error": "goal with this name already exists"}), 409
    goal = SavingsGoal(user_id=g.user_id, name=name,
                       target_amount=round(target, 2),
                       current_amount=round(current, 2), target_date=target_date)
    db.session.add(goal)
    db.session.commit()
    return jsonify(goal.to_dict()), 201


@api.route("/goals/<int:gid>", methods=["PUT", "PATCH"])
@auth_required
def update_goal(gid):
    goal = SavingsGoal.query.filter_by(id=gid, user_id=g.user_id).first()
    if not goal:
        return jsonify({"error": "not found"}), 404
    data = request.get_json(silent=True) or {}
    try:
        target = float(data.get("target_amount", goal.target_amount))
        current = float(data.get("current_amount", goal.current_amount))
        if target <= 0 or current < 0:
            raise ValueError
        goal.target_date = _parse_goal_date(data, goal.target_date)
    except (ValueError, TypeError):
        return jsonify({"error": "invalid payload"}), 400
    goal.target_amount = round(target, 2)
    goal.current_amount = round(current, 2)
    if data.get("name"):
        goal.name = data["name"].strip()
    db.session.commit()
    return jsonify(goal.to_dict())


@api.route("/goals/<int:gid>/contribute", methods=["POST"])
@auth_required
def contribute_goal(gid):
    """Add to (or, with a negative amount, correct) a goal's saved total.

    The balance never drops below zero, so an over-large withdrawal clamps to 0.
    """
    goal = SavingsGoal.query.filter_by(id=gid, user_id=g.user_id).first()
    if not goal:
        return jsonify({"error": "not found"}), 404
    data = request.get_json(silent=True) or {}
    try:
        amount = float(data["amount"])
        if amount == 0:
            raise ValueError
    except (KeyError, ValueError, TypeError):
        return jsonify({"error": "invalid payload"}), 400
    goal.current_amount = round(max(goal.current_amount + amount, 0.0), 2)
    db.session.commit()
    return jsonify(goal.to_dict())


@api.route("/goals/<int:gid>", methods=["DELETE"])
@auth_required
def delete_goal(gid):
    goal = SavingsGoal.query.filter_by(id=gid, user_id=g.user_id).first()
    if not goal:
        return jsonify({"error": "not found"}), 404
    db.session.delete(goal)
    db.session.commit()
    return jsonify({"deleted": gid})
