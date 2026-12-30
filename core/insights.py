"""Read-only, bounded insights; money stays in integer paise, never model arithmetic."""
from calendar import monthrange
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
from fractions import Fraction
from statistics import median
import re

from core.errors import InvalidInput
from database import backend_queries as queries, budgets
from database.validation import month_start


def budget_alert(limit, spent):
    if limit is None:
        return "not_set"
    if spent > limit:
        return "over"
    if spent * 100 >= limit * 80 and limit > 0:
        return "warning"
    return "within"


def financial_insights(service, month, periods=6):
    if type(periods) is not int or periods not in (1, 3, 6, 12):
        raise InvalidInput("Choose a period of 1, 3, 6 or 12 months.")
    try:
        first = date.fromisoformat(month_start(month))
    except ValueError as error:
        raise InvalidInput(str(error)) from None
    index = (first.year - 1) * 12 + first.month - 1
    months = [date(n // 12 + 1, n % 12 + 1, 1) for n in range(max(0, index - periods + 1), index + 1)]
    with service._session(snapshot=True) as repo:
        today = service._today(repo.profile["time_zone"])
        series = []
        for start in months:
            end = min(start.replace(day=monthrange(start.year, start.month)[1]), today)
            totals, _ = repo.run(budgets.monthly_activity, start.isoformat(), through=end)
            series.append({"month": start.isoformat(), "through": end.isoformat(),
                           "partial": end < start.replace(day=monthrange(start.year, start.month)[1]),
                           "income_minor": totals["income"], "expense_minor": totals["expense"]})
        daily_end = min(today, first.replace(day=monthrange(first.year, first.month)[1]))
        daily_amounts = repo.run(budgets.daily_cash_flow, months[0].isoformat(), daily_end.isoformat())
        daily = [{"date": (months[0] + timedelta(days=offset)).isoformat(),
                  "expense_minor": daily_amounts.get((months[0] + timedelta(days=offset)).isoformat(), {}).get("expense", 0),
                  "income_minor": daily_amounts.get((months[0] + timedelta(days=offset)).isoformat(), {}).get("income", 0)}
                 for offset in range(max(0, (daily_end - months[0]).days + 1))]
        current = series[-1]["expense_minor"]
        previous = series[-2]["expense_minor"] if len(series) > 1 else None
        if len(series) == 1 and index > 0:
            prior_index = index - 1
            prior = date(prior_index // 12 + 1, prior_index % 12 + 1, 1)
            prior_end = min(prior.replace(day=monthrange(prior.year, prior.month)[1]), today)
            prior_totals, _ = repo.run(budgets.monthly_activity, prior.isoformat(), through=prior_end)
            previous = prior_totals["expense"]
        change = current - previous if previous is not None else None
        percent = (str((Decimal(change) * 100 / Decimal(previous)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP))
                   if previous else None)
        limits = repo.run(queries.list_budgets, first)
        _, spending = repo.run(budgets.monthly_activity, first.isoformat(), through=min(today, first.replace(day=monthrange(first.year, first.month)[1])))
        alerts = []
        for row in limits:
            spent = current if row["category_id"] is None else spending.get(row["category_id"], 0)
            status = budget_alert(row["limit_minor"], spent)
            if status in {"warning", "over"}:
                alerts.append({"category_name": row["category_name"] or "Overall budget", "status": status,
                               "limit_minor": row["limit_minor"], "spent_minor": spent})
        # Bound review work independently of the complete monthly SQL aggregates.
        review_index = max(0, index - 5)
        review_start = date(review_index // 12 + 1, review_index % 12 + 1, 1)
        page = repo.run(queries.transaction_page, start=review_start.isoformat(),
                        end=min(today, first.replace(day=monthrange(first.year, first.month)[1])).isoformat(),
                        kind="expense", limit=5000)
        entries = page["items"]
    grouped = defaultdict(list)
    for item in entries:
        key = (item["transaction_date"], item["account_id"], item["amount_minor"],
               re.sub(r"\s+", " ", item["description"].casefold()).strip())
        grouped[key].append(item)
    flags = []
    for group in grouped.values():
        if len(group) > 1 and group[0]["transaction_date"] >= first.isoformat():
            flags.append({"kind": "possible_duplicate", "ids": sorted(row["id"] for row in group),
                          "description": group[0]["description"], "date": group[0]["transaction_date"],
                          "amount_minor": group[0]["amount_minor"],
                          "reason": "Same date, account, amount and description; review before changing anything."})
    history_by_category = defaultdict(list)
    for row in entries:
        history_by_category[row["category_id"]].append(row)
    baselines = {}
    for item in entries:
        if item["transaction_date"] < first.isoformat():
            continue
        key = (item["category_id"], item["transaction_date"])
        if key not in baselines:
            history = [Fraction(row["amount_minor"]) for row in history_by_category[item["category_id"]]
                       if row["transaction_date"] < item["transaction_date"]]
            if len(history) >= 5:
                typical = median(history)
                baselines[key] = (typical, median(abs(value - typical) for value in history))
            else:
                baselines[key] = None
        if baselines[key] is None:
            continue
        typical, deviation = baselines[key]
        if item["amount_minor"] > max(typical * 3, typical + deviation * 3):
            flags.append({"kind": "unusual_expense", "ids": [item["id"]], "description": item["description"],
                          "date": item["transaction_date"], "amount_minor": item["amount_minor"],
                          "reason": "More than 3 times the median of earlier expenses in this category (at least 5 records)."})
    flags.sort(key=lambda row: (row["date"], row["ids"][0], row["kind"]), reverse=True)
    return {"month": first.isoformat(), "series": series, "daily_series": daily, "change_minor": change,
            "change_percent": percent, "budget_alerts": alerts, "expense_flags": flags[:50],
            "review_truncated": page["next_cursor"] is not None or len(flags) > 50,
            "reviewed_expenses": len(entries), "as_of": today.isoformat()}
