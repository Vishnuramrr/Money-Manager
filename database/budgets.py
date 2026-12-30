"""Create monthly budget limits and calculate cash-flow and spending totals."""

from calendar import monthrange
from datetime import date

from .accounts import require_active_user
from .connection import write_transaction
from .validation import month_start, to_paise, utc_timestamp


def _active_expense_category(connection, user_id, category_id):
    if category_id is not None and connection.execute(
        """SELECT id FROM categories
           WHERE user_id = ? AND id = ? AND kind = 'expense' AND archived_at IS NULL""",
        (user_id, category_id),
    ).fetchone() is None:
        raise ValueError("Choose an active expense category owned by this user.")


def create_budget(connection, user_id, month, *, limit, category_id=None):
    first_day = month_start(month)
    paise = to_paise(limit, minimum=0)
    with write_transaction(connection):
        require_active_user(connection, user_id)
        _active_expense_category(connection, user_id, category_id)
        return connection.execute(
            "INSERT INTO budgets (user_id, month_start, category_id, limit_minor) VALUES (?, ?, ?, ?)",
            (user_id, first_day, category_id, paise),
        ).lastrowid


def update_budget_limit(connection, user_id, budget_id, *, limit):
    paise = to_paise(limit, minimum=0)
    with write_transaction(connection):
        require_active_user(connection, user_id)
        result = connection.execute(
            "UPDATE budgets SET limit_minor = ?, updated_at = ? WHERE user_id = ? AND id = ? AND archived_at IS NULL",
            (paise, utc_timestamp(), user_id, budget_id),
        )
        if result.rowcount != 1:
            raise ValueError("Active budget not found for this user.")


def archive_budget(connection, user_id, budget_id):
    with write_transaction(connection):
        require_active_user(connection, user_id)
        now = utc_timestamp()
        result = connection.execute(
            "UPDATE budgets SET archived_at = ?, updated_at = ? WHERE user_id = ? AND id = ? AND archived_at IS NULL",
            (now, now, user_id, budget_id),
        )
        if result.rowcount != 1:
            raise ValueError("Active budget not found for this user.")


def activity_between(connection, user_id, start, end, *, category_kinds=(), include_transfers=True):
    """Aggregate scoped, active activity and category totals over inclusive dates."""
    kind_filter = "" if include_transfers else " AND kind IN ('income', 'expense')"
    rows = connection.execute(
        """SELECT kind, category_id, amount_minor FROM transactions
           WHERE user_id = ? AND voided_at IS NULL
             AND transaction_date BETWEEN ? AND ?""" + kind_filter,
        (user_id, start, end),
    )
    totals = {"income": 0, "expense": 0, "transfer": 0}
    by_category = {kind: {} for kind in category_kinds}
    for row in rows:
        amount, kind = row["amount_minor"], row["kind"]
        totals[kind] += amount
        if kind in by_category:
            amounts = by_category[kind]
            category_id = row["category_id"]
            amounts[category_id] = amounts.get(category_id, 0) + amount
    return totals, by_category


def daily_cash_flow(connection, user_id, start, end):
    """Read complete daily income and expenses in integer paise."""
    amounts = {}
    for row in connection.execute(
        """SELECT transaction_date, kind, amount_minor FROM transactions
           WHERE user_id = ? AND voided_at IS NULL AND kind IN ('income', 'expense')
             AND transaction_date BETWEEN ? AND ? ORDER BY transaction_date""",
        (user_id, start, end),
    ):
        day = amounts.setdefault(row["transaction_date"], {"income": 0, "expense": 0})
        day[row["kind"]] += row["amount_minor"]
    return amounts


def monthly_activity(connection, user_id, month, *, through=None):
    """Aggregate income, expenses and expense categories in one scan."""
    start = date.fromisoformat(month_start(month))
    last = start.replace(day=monthrange(start.year, start.month)[1])
    if through is not None:
        last = min(last, through)
    totals, by_category = activity_between(connection, user_id, start.isoformat(), last.isoformat(),
                                           category_kinds=("expense",), include_transfers=False)
    return {"income": totals["income"], "expense": totals["expense"]}, by_category["expense"]


def monthly_cash_flow(connection, user_id, month):
    totals, _ = monthly_activity(connection, user_id, month)
    return totals


def summarize_limit(limit, spent):
    """Apply the approved monthly remaining and overage rules."""
    return {
        "limit_minor": limit, "spent_minor": spent,
        "remaining_minor": max(0, limit - spent) if limit is not None else None,
        "overage_minor": max(0, spent - limit) if limit is not None else None,
    }


def budget_summary(connection, user_id, month, *, category_id=None, through=None):
    first_day = month_start(month)
    budget = connection.execute(
        """SELECT limit_minor FROM budgets
           WHERE user_id = ? AND month_start = ? AND category_id IS ? AND archived_at IS NULL""",
        (user_id, first_day, category_id),
    ).fetchone()
    totals, expenses = monthly_activity(connection, user_id, first_day, through=through)
    spent = totals["expense"] if category_id is None else expenses.get(category_id, 0)
    return summarize_limit(budget["limit_minor"] if budget is not None else None, spent)
