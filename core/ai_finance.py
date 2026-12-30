"""Answer supported financial chat reports from the existing scoped ledger service."""

from calendar import monthrange
from heapq import nlargest
import re

from database.validation import to_inr

from .finance_chat_query import (
    DATE_WINDOW, DAY_OR_RANGE, ISO_MONTH, MONTH_ACTIVITY_SHORTCUT, MULTI, NAMED_MONTH, RELATIVE, TRANSACTION_MONTH, MONTH_ONLY,
    classify, date_window, is_follow_up, reporting_months,
)

MAX_EXPENSE_PAGES = 20
PAGE_SIZE = 100
CATEGORIES_LIMIT = 10
SUMMARY_FIELDS = {
    "income": ("Income", "income_minor"),
    "expenses": ("Expenses", "expense_minor"),
    "transfer": ("Internal transfers", "transfer_minor"),
    "transaction_total": ("Total transaction amount", "transaction_total_minor"),
    "cash_flow": ("Net cash flow", "net_cash_flow_minor"),
    "savings": ("Net savings (income minus expenses)", "net_cash_flow_minor"),
}
TRANSACTION_TOTAL_COMPONENTS = tuple(SUMMARY_FIELDS[metric] for metric in ("income", "expenses", "transfer"))
TRANSACTION_TOTAL_NOTE = "Adds recorded income, expenses, and internal transfers. Each transfer is counted once."
CATEGORY_GROUPS = {"food": {"groceries", "dining", "food"}, "grocery": {"groceries"}}


class ReportTooLarge(Exception):
    """The ranked-item scan reached its per-request limit."""


def _money(value):
    return "Not set" if value is None else f"INR {to_inr(int(value)):,.2f}"


def _fact(label, amount, **details):
    return {"label": label, "amount_minor": None if amount is None else str(amount), **details}


def _clarify(message):
    return {"status": "clarification_required", "answer": message, "sources": [],
            "metadata": {"answer_kind": "clarification"}}


def _result(months, figures, title, *, note="", balance_as_of=None):
    lines = [title]
    for fact in figures:
        prefix = fact.get("reporting_month") or fact.get("transaction_date")
        date_label = f"{prefix} · " if prefix else ""
        lines.append(f"{date_label}{fact['label']}: {_money(fact['amount_minor'])}")
    if note:
        lines.append(note)
    metadata = {"answer_kind": "ledger", "currency": "INR", "reporting_month": months[0].isoformat(),
                "balance_as_of": balance_as_of, "ledger_facts": figures}
    if len(months) > 1:
        metadata["reporting_months"] = [month.isoformat() for month in months]
    return {"status": "ok", "answer": "\n".join(lines), "sources": [], "metadata": metadata}


def _snapshot(service, month):
    return service.dashboard_summary(month, recent_limit=1)


def _budget_facts(budget, label):
    return [
        _fact(name, budget[key])
        for name, key in ((label, "limit_minor"), ("Budget spending", "spent_minor"),
                          ("Budget remaining", "remaining_minor"), ("Budget overage", "overage_minor"))
    ]


def _budget_for_category(query, service, months):
    month, = months
    name = "groceries" if query.category == "grocery" else query.category
    matches = [row for row in service.list_categories("expense") if row["name"].casefold() == name]
    if len(matches) != 1:
        return _clarify("Which single expense category budget should I check? Use its recorded name.")
    category, = matches
    summary = service.budget_summary(month, category_id=category["id"])
    return _result(months, _budget_facts(summary, f"{category['name']} budget"), f"Budget for {month:%B %Y}.")


def _balance_rows(query, service, day):
    accounts = service.balances_as_of(day)
    if query.account:
        matches = [row for row in accounts if row["name"].casefold() == query.account]
        if len(matches) != 1:
            return None
        account, = matches
        amount = account["balance_minor"]
        return [_fact(f"{account['name']} balance", amount)] if amount is not None else None
    total = sum(row["balance_minor"] for row in accounts if row["balance_minor"] is not None)
    return [_fact("Total balance", total)]


def _summary(query, service, months, *, today):
    month = months[0]
    if query.account:
        day = min(_month_end(month), today)
        figures = _balance_rows(query, service, day)
        if figures is None:
            return _clarify("Choose one recorded account name that was open on the reporting date.")
        return _result(months, figures, f"Ledger figures for {month:%B %Y}.", balance_as_of=day.isoformat())
    snapshot = _snapshot(service, month)
    figures = []
    if "balance" in query.metrics:
        label = "Total month-end balance" if snapshot["balance_as_of"] == _month_end(month).isoformat() else "Total balance"
        figures.append(_fact(label, snapshot["total_balance_minor"]))
        if re.search(r"\baccounts? balances\b|\bbalance for each account\b", query.text):
            figures.extend(_fact(account["name"], account["balance_minor"]) for account in snapshot["account_balances"])
    for metric in query.metrics:
        if metric in SUMMARY_FIELDS:
            label, key = SUMMARY_FIELDS[metric]
            figures.append(_fact(label, snapshot[key]))
    if "budget" in query.metrics:
        figures.extend(_budget_facts(snapshot["overall_budget"], "Overall budget"))
    note = ""
    if "budget" in query.metrics and snapshot["overall_budget"]["limit_minor"] is None:
        note = "No overall monthly budget is set for this reporting month."
    if "budget" in query.metrics and re.search(r"\bwhy\b", query.text):
        budget = snapshot["overall_budget"]
        if budget["limit_minor"] is None:
            note = "No overall monthly budget is set."
        elif budget["overage_minor"] > 0:
            note = ("Recorded expenses exceed your overall budget by " + _money(budget["overage_minor"]) + ".")
        else:
            note = "Your recorded expenses are within the overall budget."
    if "savings" in query.metrics:
        note = "Net savings are recorded income minus recorded expenses. Transfers are excluded."
    if ({"income", "expenses", "cash_flow", "savings"}.intersection(query.metrics)
            and snapshot["income_minor"] == snapshot["expense_minor"] == 0):
        note = " ".join(filter(None, (note, "There is no recorded income or spending for this month.")))
    return _result(months, figures, f"Ledger figures for {month:%B %Y}.", note=note,
                   balance_as_of=snapshot["balance_as_of"] if "balance" in query.metrics else None)


def _category_report(query, service, months, *, activity=None, period_label=None):
    month = months[0]
    kind = query.category_kind
    records = activity["categories"][kind] if activity is not None else _snapshot(service, month)["expense_breakdown"]
    breakdown = sorted((row for row in records if row["spent_minor"] > 0),
                       key=lambda row: (-row["spent_minor"], row["category_name"].casefold()))
    subject = "income" if kind == "income" else "spending"
    period = period_label or f"{month:%B %Y}"
    title = f"Recorded {subject} for {period}."
    if query.kind == "category":
        names = CATEGORY_GROUPS.get(query.category, {query.category}) if kind == "expense" else {query.category}
        matched = [row for row in breakdown if row["category_name"].casefold() in names]
        labels = {row["category_name"] for row in matched}
        if activity is None:
            labels.update(row["name"] for row in service.list_categories(kind) if row["name"].casefold() in names)
        else:
            labels.update(row["category_name"] for row in records if row["category_name"].casefold() in names)
        if not labels:
            return _clarify(f"That {kind} category is unavailable in your ledger. Ask for its recorded name.")
        label = "Food (" + ", ".join(sorted(labels)) + ")" if kind == "expense" and query.category == "food" else sorted(labels)[0]
        figures = [_fact(label, sum(row["spent_minor"] for row in matched))]
        no_entries = "No income was recorded" if kind == "income" else "No expenses were recorded"
        note = f"{no_entries} in that category for this period." if not matched else ""
        return _result(months, figures, title, note=note)

    if not breakdown:
        return _result(months, [], title, note="No categorized expenses were recorded for this month.")
    if query.kind == "top_category":
        highest = breakdown[0]["spent_minor"]
        rows = [row for row in breakdown if row["spent_minor"] == highest]
        title = f"Highest-spending {'categories' if len(rows) > 1 else 'category'} for {period}."
    else:
        rows = breakdown[:CATEGORIES_LIMIT]
    note = f"Showing {len(rows)} of {len(breakdown)} categories." if query.kind == "categories" and len(rows) < len(breakdown) else ""
    return _result(months, [_fact(row["category_name"], row["spent_minor"]) for row in rows], title, note=note)


def _month_end(month):
    return month.replace(day=monthrange(month.year, month.month)[1])


def _expense_items(service, first, last):
    cursor = None
    for _ in range(MAX_EXPENSE_PAGES):
        page = service.transaction_history(start=first, end=last, kind="expense", void_status="active",
                                           after=cursor, limit=PAGE_SIZE)
        yield from page["items"]
        cursor = page["next_cursor"]
        if cursor is None:
            return
    raise ReportTooLarge


def _largest(query, service, months, *, today, window=None, period_label=None):
    if not 1 <= query.count <= 10:
        return _clarify("Ask for the top 1 to 10 expenses for one period.")
    month = months[0]
    start, end = window or (month, _month_end(month))
    try:
        actual_end = min(end, today)
        items = _expense_items(service, start, actual_end) if start <= actual_end else ()
        ranked = nlargest(query.count, items,
                          key=lambda row: (row["amount_minor"], row["transaction_date"], row["id"]))
    except ReportTooLarge:
        return _clarify("This period has too many expense entries for an exact chat ranking. Use the Transactions page.")
    figures = [_fact(row["description"], row["amount_minor"], transaction_date=row["transaction_date"]) for row in ranked]
    period = period_label or f"{month:%B %Y}"
    return _result(months, figures, f"Largest recorded expenses for {period}.",
                   note="" if ranked else "No expenses were recorded for this period.")


def _compare_or_trend(query, service, months):
    transaction_total = "transaction_total" in query.metrics
    snapshots = [(month, service.range_activity(month, _month_end(month)) if transaction_total
                  else _snapshot(service, month)) for month in months]
    figures = []
    metrics = [SUMMARY_FIELDS[metric] for metric in query.metrics]
    period_fields = [*metrics, *TRANSACTION_TOTAL_COMPONENTS] if transaction_total else metrics
    for month, report in snapshots:
        figures.extend(_fact(label, report[key], reporting_month=month.isoformat()) for label, key in period_fields)
    latest, earlier = (snapshots[0], snapshots[1]) if query.kind == "comparison" else (snapshots[-1], snapshots[0])
    for label, key in metrics:
        figures.append(_fact(f"{label} change ({latest[0]:%b %Y} minus {earlier[0]:%b %Y})",
                             latest[1][key] - earlier[1][key]))
    title = f"Ledger comparison for {months[0]:%B %Y} and {months[1]:%B %Y}."
    if query.kind == "trend":
        title = f"Recorded trend from {months[0]:%B %Y} through {months[-1]:%B %Y}."
    empty = [f"{month:%B %Y}" for month, report in snapshots if report["income_minor"] == report["expense_minor"] == 0]
    note = "No recorded income or spending for " + ", ".join(empty) + "." if empty else ""
    if transaction_total:
        note = TRANSACTION_TOTAL_NOTE
    return _result(months, figures, title, note=note)


def _context_question(query, period):
    if query.kind == "category":
        metric = "income" if query.category_kind == "income" else "spending"
        return f"Show my {metric} on {query.category} {period}"
    if query.kind == "category_budget":
        return f"Show my budget for {query.category} {period}"
    if query.kind == "top_category":
        return f"Show my highest spending category {period}"
    if query.kind == "categories":
        return f"Show my spending by category {period}"
    if query.kind == "largest":
        return f"Show my top {query.count} expenses {period}"
    if query.account:
        return f"Show the balance of {query.account} account {period}"
    metrics = " and ".join(metric.replace("_", " ") for metric in query.metrics)
    return f"Show my {metrics} {period}"


def _range_report(query, service, window, *, today):
    start, end = window
    months = (start.replace(day=1),)
    period = f"{start.isoformat()} through {end.isoformat()}" if start != end else start.isoformat()
    if query.kind == "largest":
        return _largest(query, service, months, today=today, window=window, period_label=period)
    if "balance" in query.metrics:
        if start != end or len(query.metrics) != 1:
            return _clarify("Choose one date to check a balance as of that date.")
        day = min(end, today)
        figures = _balance_rows(query, service, day)
        if figures is None:
            return _clarify("Choose one recorded account name that was open on the reporting date.")
        return _result(months, figures, f"Ledger balances for {day.isoformat()}.", balance_as_of=day.isoformat())
    by_category = query.kind in {"category", "categories", "top_category"}
    activity = service.range_activity(start, end, include_categories=by_category)
    if by_category:
        return _category_report(query, service, months, activity=activity, period_label=period)
    figures = [_fact(SUMMARY_FIELDS[metric][0], activity[SUMMARY_FIELDS[metric][1]]) for metric in query.metrics]
    note = ""
    if "transaction_total" in query.metrics:
        figures.extend(_fact(label, activity[key]) for label, key in TRANSACTION_TOTAL_COMPONENTS)
        note = TRANSACTION_TOTAL_NOTE
    elif "transfer" in query.metrics:
        note = "Internal transfers move money between accounts and are excluded from income and expenses."
    report = _result(months, figures, f"Ledger figures for {period}.", note=note)
    short_total = query.metrics == ("transaction_total",) or MONTH_ACTIVITY_SHORTCUT.fullmatch(query.text)
    if short_total and re.search(r"\b(?:numbers?|digits?|amount) only\b", query.text):
        report["answer"] = _money(figures[0]["amount_minor"]).removeprefix("INR ")
        report["metadata"]["numbers_only"] = True
    return report


def ledger_answer(question, service, *, previous_question="", previous_month=None, today=None):
    query = classify(question, previous_question)
    if query is None:
        return None
    if query.kind == "ambiguous":
        return _clarify("Are you asking about your recorded finances or looking for a general explanation?")
    if query.kind == "write":
        return _clarify("Use the finance app to make changes. Chat can read existing ledger reports.")
    if query.kind == "unsupported":
        return _clarify("That breakdown is unavailable in chat. Ask for totals, an account balance, or a recorded category.")
    if today is None:
        today = service.reporting_date()

    follow_up = bool(previous_question and is_follow_up(question))
    has_period = bool(re.search(rf"{DAY_OR_RANGE}|{DATE_WINDOW}|{ISO_MONTH}|{NAMED_MONTH}|{RELATIVE}|{MULTI}", query.text))
    if query.metrics and (TRANSACTION_MONTH.search(query.text) or MONTH_ONLY.fullmatch(query.text)):
        has_period = True
    prior = classify(previous_question) if follow_up else None
    relative = re.search(RELATIVE, query.text) if follow_up else None
    previous_window = date_window(prior.text, today) if prior else None
    if (relative and previous_window and previous_window[0].replace(day=1) != previous_window[1].replace(day=1)
            and relative[0] != "this month"):
        return _clarify("The previous period covered multiple months. Which reporting month should I use?")
    if prior and previous_month is None and (relative or not has_period) and not previous_window:
        earlier_months = reporting_months(prior, today)
        if len(earlier_months) == 1:
            previous_month, = earlier_months
        elif len(earlier_months) > 1 and (not relative or relative[0] != "this month"):
            return _clarify("The previous report covered multiple months. Which reporting month should I use?")

    window = date_window(query.text, today)
    if window is None and follow_up and not has_period:
        window = previous_window
    if window is not None:
        if not window or query.kind in {"comparison", "trend", "category_budget"} or "budget" in query.metrics:
            return _clarify("Choose an ordered date range of at most 366 days for activity, or a reporting month for budgets and comparisons.")
        result = _range_report(query, service, window, today=today)
        if result["status"] == "ok":
            start, end = window
            period = f"on {start.isoformat()}" if start == end else f"from {start.isoformat()} to {end.isoformat()}"
            result["metadata"]["ledger_question"] = _context_question(query, period)[:500]
        return result

    if not has_period and "balance" in query.metrics and "current" in query.text and not previous_month:
        result = _range_report(query, service, (today, today), today=today)
        if result["status"] == "ok":
            result["metadata"]["ledger_question"] = _context_question(query, f"on {today.isoformat()}")[:500]
        return result

    months = (previous_month,) if follow_up and not has_period and previous_month else reporting_months(
        query, today, previous_month=previous_month if relative or (follow_up and MONTH_ONLY.fullmatch(query.text)) else None,
    )
    if not months:
        return _clarify("Choose a reporting month, a supported date range, or two months to compare.")
    if query.kind in {"comparison", "trend"}:
        if len(months) < 2:
            return _clarify("Which months should I compare?")
        return _compare_or_trend(query, service, months)
    if query.kind == "category_budget":
        result = _budget_for_category(query, service, months)
    elif ({"transfer", "transaction_total"}.intersection(query.metrics) or query.category_kind == "income"
          or (MONTH_ACTIVITY_SHORTCUT.fullmatch(query.text) and query.metrics == ("expenses",))):
        month, = months
        result = _range_report(query, service, (month, _month_end(month)), today=today)
    elif query.kind in {"category", "categories", "top_category"}:
        result = _category_report(query, service, months)
    elif query.kind == "largest":
        result = _largest(query, service, months, today=today)
    else:
        result = _summary(query, service, months, today=today)
    if result["status"] == "ok" and follow_up and not has_period:
        result["metadata"]["ledger_question"] = _context_question(query, f"in {months[0]:%Y-%m}")[:500]
    return result
