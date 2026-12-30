"""Recognize the supported monthly ledger questions without using a model."""

import calendar
from dataclasses import dataclass, replace
from datetime import date, timedelta
import re

from .knowledge_query import GUIDANCE_REQUEST, RECORD_REQUEST, education_topics

METRICS = {
    "balance": r"\bbalances?\b",
    "income": r"\b(income|earnings?|salary|salaries|earn(?:ed)?|paychecks?|money in|money (?:did (?:i|we) )?receiv(?:e|ed)|received money|money came in|came in)\b",
    "expenses": r"\b(expenses?|spend(?:ing)?|spent|paid|outgoings?|money out|expenditures?|bills?|pay|money went out|went out)\b",
    "cash_flow": r"\b(?:net\s+)?cash\s*flow\b",
    "savings": r"\b(savings?|sav(?:e|ed|ing))\b",
    "budget": r"\b(budgets?|overspent|over budget|under budget)\b",
    "transfer": r"\b(?:transfer(?:s|red|ring)?|moved money|money moved)\b",
}
PERSONAL = r"\b(my|our|i|we|me|mine|ours)\b"
AMOUNT = r"\b(how much|what amount|what(?:'s| is| are) my|show|give|tell|check|current|remaining|left|total|net)\b"
GUIDANCE = r"\b(what does|what is a[n]?|how (can|do|should) (?:i|we)|why|explain|define|tips?|difference between)\b"
ACTION = r"^\s*(?:please\s+)?(?:add|create|edit|update|delete|void|archive|transfer|pay)\s"
DAY_OR_RANGE = r"\b(today|yesterday|right now|to date|this week|last week|last \d+ days|(?:this|last|next) (?:weekend|monday|tuesday|wednesday|thursday|friday|saturday|sunday)|this year|last year|year to date|since|between)\b|\b\d{4}-\d{2}-\d{2}\b"
ISO_DATE = r"\b[0-9]{4}-[0-9]{2}-[0-9]{2}\b"
SHORT_PERIOD = r"\b(?:this month so far|month[ -]to[ -]date|today|yesterday|right now|this week|last week|previous week|(?:last|past|previous) [0-9]+ days)\b"
DATE_WINDOW = rf"{ISO_DATE}|{SHORT_PERIOD}"
MAX_RANGE_DAYS = 366
TRANSACTION_WORDS = r"\b(?:transactions?|transations?|transctions?)\b"
TRANSACTION_TOTAL = r"\b(?:total|overall|combined|sum|aggregate|how much)\b"
ITEMS = r"\b(?:transactions?|purchases?|payments?|expenses?)\b"
RANK = r"\b(?:biggest|largest|highest|most expensive|top(?:\s+\d+)?)\b"
CATEGORY_WORDS = r"\b(?:categor(?:y|ies)|breakdown|where did i spend|where my money went)\b"
COMPARE = r"\b(?:compar(?:e[ds]?|ing|ison)|versus|vs\.?|changes?\s+(?:from|since)|more\s+than|less\s+than|difference)\b"
TREND = r"\b(?:trends?|over time|month(?:ly)?[- ]by[- ]month|over the (?:last|past))\b"
MULTI = r"\b(?:last|past|previous)\s+(\d+)\s+months\b"
ISO_MONTH = r"\b(\d{4})-(\d{2})\b(?!-\d)"
MONTH_NAMES = {name.lower(): index for index in range(1, 13)
               for name in (calendar.month_name[index], calendar.month_abbr[index])}
NAMED_MONTH = rf"\b({'|'.join(MONTH_NAMES)})\s+(\d{{4}})\b"
RELATIVE = r"\b(?:(?:this|last|previous|next|upcoming)\s+month|(?:the\s+)?month before)\b"
UNQUALIFIED_MONTH = rf"\b(?:in|for|during)\s+(?:{'|'.join(MONTH_NAMES)})\b"
# A month name without a year is accepted for transaction totals where it is clearly a date.
TRANSACTION_MONTH = re.compile(
    rf"\b({'|'.join(MONTH_NAMES)})(?:'s)?(?=\s+(?:month\b|bills?\b|income\b|expenses?\b|spending\b|expenditures?\b|budget\b|balance\b|{TRANSACTION_WORDS}))"
    rf"|\b(?:in|for|during)\s+({'|'.join(MONTH_NAMES)})\b(?!\s+\d)"
)
MONTH_ACTIVITY_SHORTCUT = re.compile(
    rf"(?:(?:{'|'.join(MONTH_NAMES)})(?:\s+\d{{4}})?(?:\s+month)?|{RELATIVE})"
    rf"\s+(?:(?P<bills>bills?)|(?P<metric>income|expenses?|spending|expenditures?|budget|balance)|{TRANSACTION_WORDS})"
    rf"(?:\s+(?:in\s+)?numbers?\s+only)?[?.!]?"
)
MONTH_ONLY = re.compile(
    rf"(?:and\s+|(?:what|how) about\s+)?(?:in\s+|for\s+)?({'|'.join(MONTH_NAMES)})[?.!]?",
    re.IGNORECASE,
)
OTHER_PERIOD = r"\b(?:19|20|21)\d{2}\b|\b(?:this|last)\s+quarter\b"
FOLLOW_UP = re.compile(r"^(?:and\b|what about\b|how about\b|why\??$|can you expand\b)", re.IGNORECASE)
PERIOD_ONLY = re.compile(
    rf"(?:and\s+|(?:what|how) about\s+)?(?:the\s+)?(?:{ISO_MONTH}|{NAMED_MONTH}|{RELATIVE}|{DATE_WINDOW})[?.!]?",
    re.IGNORECASE,
)
CATEGORY_ALIASES = ("food", "groceries", "grocery", "dining", "transport", "housing", "utilities",
                    "shopping", "healthcare", "education", "entertainment")


@dataclass(frozen=True)
class LedgerQuery:
    kind: str
    metrics: tuple[str, ...]
    text: str
    category: str | None = None
    count: int = 5
    account: str | None = None
    category_kind: str = "expense"


def _without_dates(text):
    text = re.sub(rf"{DATE_WINDOW}|{NAMED_MONTH}|{ISO_MONTH}|{MULTI}|{RELATIVE}", "", text)
    return TRANSACTION_MONTH.sub("", text)


def _category(text):
    without_dates = _without_dates(text)
    target = re.search(r"\b(?:on|for)\s+(?:the\s+)?([\w -]+?)(?=\s+(?:in|during|from|between|since|as of|with|versus|vs)\b|[?.!,]|$)",
                       without_dates)
    if target:
        value = " ".join(target[1].split())
        if value and not value.endswith(" account") and value not in {"me", "us", "each category", "all categories", "with", "against", "versus", "vs", "and", "to"}:
            return value
    for category in CATEGORY_ALIASES:
        if re.search(rf"\b{category}\s+(?:expenses?|spending|costs?)\b", without_dates):
            return category
    return None


def _budget_category(text):
    scope = _without_dates(text).strip(" ?.!").strip()
    named = re.search(r"\bbudget(?: remaining| left)? (?:for|on) (?:my |the )?(.+?)(?:\s+(?:in|for|during))?$", scope)
    if not named:
        named = re.search(
            r"\b(?:my|our|the|in)\s+([\w -]+?)\s+budget\b|\b([\w-]+)\s+budget\b", scope,
        )
    if named:
        value = re.sub(r"^(?:my|our|the) ", "", next(group for group in named.groups() if group is not None).strip())
        if value not in {"a", "my", "our", "the", "overall", "total", "monthly", "remaining", "left", "category", "over", "under"}:
            return value
    return None


def _balance_account(text):
    scope = " ".join(_without_dates(text).split())
    match = re.search(r"\b(?:my |our |the )?([\w-]+(?: [\w-]+)?) account balance\b", scope)
    if not match:
        match = re.search(r"\bbalance (?:of|in|for) (?:my |our |the )?(.+?)(?:\s+(?:on|in|as of|for|from))?[?.!]*$", scope)
    if not match:
        match = re.search(r"\b(cash|bank|checking|savings) balance\b", scope)
    if match:
        name = re.sub(r"\s+(?:as of|on|in|for|from)$", "", match[1].strip())
        name = re.sub(r"\s+account$", "", name)
        if name not in {"total", "overall", "combined", "all", "all accounts"}:
            return re.sub(r"^(?:total|overall|combined) ", "", name)


def is_follow_up(question):
    text = " ".join(question.split())
    return bool(FOLLOW_UP.search(text) or PERIOD_ONLY.fullmatch(text) or MONTH_ONLY.fullmatch(text))


def classify(question, previous_question=""):
    text = " ".join(question.casefold().replace("\u2019", "'").split())
    if re.search(ACTION, text) and not re.search(COMPARE, text):
        if not re.match(r"^(?:please )?transfer (?:total|history|activity)\b", text):
            return LedgerQuery("write", (), text)
    topics = education_topics(text)
    if topics:
        if RECORD_REQUEST.search(text):
            # A mixed request needs a choice before querying either source.
            if re.search(r"[.?!;]|\band\s+(?:explain|how|what)\b", text.rstrip(".?!")) and GUIDANCE_REQUEST.search(text):
                return LedgerQuery("ambiguous", (), text)
        else:
            if (re.search(r"\b(?:what is|how much (?:is|do (?:i|we) have in))\s+(?:in\s+)?(?:my|our)\b", text)
                    and not GUIDANCE_REQUEST.search(text)):
                return LedgerQuery("ambiguous", (), text)
            return None
    guidance = bool(re.search(GUIDANCE, text)) and not (re.search(PERSONAL, text) and re.search(r"\bdifference between\b", text))
    follow_up = bool(previous_question and is_follow_up(text))
    past = classify(previous_question) if follow_up else None
    personal_budget = bool(re.search(r"\bwhy (?:am i|are we) (?:over|under) budget\b", text))
    if guidance and not personal_budget and not (topics and RECORD_REQUEST.search(text)) and not (past and re.search(RELATIVE, text)):
        return None

    # Normalize known month typos for date recognition without fuzzy matching month names.
    text = re.sub(r"\b(?:monht|motnh)\b", "month", text)
    text = re.sub(r"\b(?:transcation|transction|transation)(s?)\b", r"transaction\1", text)
    text = re.sub(r"\b(?:expence|expences|expenceses)\b", "expenses", text)
    text = re.sub(r"\b(?:incme|incom)\b", "income", text)
    text = re.sub(r"\b(?:budjet|budegt)\b", "budget", text)
    text = re.sub(r"\b(?:money went out|money did i pay out)\b", "expenses", text)
    shortcut = MONTH_ACTIVITY_SHORTCUT.fullmatch(text)
    if shortcut:
        metric = shortcut["metric"]
        if shortcut["bills"] or metric in {"expense", "expenses", "spending", "expenditure", "expenditures"}:
            metric = "expenses"
        return LedgerQuery("summary", (metric or "transaction_total",), text)

    metrics = tuple(name for name, pattern in METRICS.items() if re.search(pattern, text))
    personal = bool(re.search(PERSONAL, text))
    period = bool(re.search(rf"{DATE_WINDOW}|{ISO_MONTH}|{NAMED_MONTH}|{RELATIVE}|{MULTI}", text)
                  or TRANSACTION_MONTH.search(text))
    amount = bool(re.search(AMOUNT, text))
    transaction_total = (not metrics and re.search(TRANSACTION_WORDS, text)
                         and (re.search(TRANSACTION_TOTAL, text)
                              or ((period or TRANSACTION_MONTH.search(text))
                                  and re.search(r"\bamounts?\b", text))))
    if transaction_total:
        metrics = ("transaction_total",)
    most_spent = bool(re.search(r"\b(?:spent|spend)\s+(?:the\s+)?most\s+on\b", text))
    category_query = most_spent or bool(re.search(CATEGORY_WORDS, text)
                                        and re.search(r"\b(?:spending|spent|spend|expenses?|money)\b", text))
    largest = bool(re.search(RANK, text) and re.search(ITEMS, text))
    compare = bool(re.search(COMPARE, text) and (metrics or past))
    trend = bool(re.search(TREND, text) or (re.search(MULTI, text) and metrics))
    actual = bool((metrics and (personal or amount or period or compare or trend))
                  or transaction_total or largest or category_query or (personal and amount)
                  or (personal and re.search(r"\b(?:afford|portfolio|investments?|debts?)\b", text)))
    named_balance = _balance_account(text) if "balance" in metrics else None
    if named_balance and set(metrics) == {"balance", "savings"}:
        metrics = ("balance",)
    if "budget" in metrics:
        # Spending and remaining-limit phrases describe the budget, not a second metric.
        metrics = ("budget",)
    elif "transfer" in metrics:
        if set(metrics) - {"transfer", "expenses"}:
            return LedgerQuery("unsupported", metrics, text)
        metrics = ("transfer",)
    if past and past.kind not in {"unsupported", "write"}:
        if MONTH_ONLY.fullmatch(text):
            return replace(past, text=text)
        if not metrics and not (period or amount or largest or category_query or trend):
            name = re.fullmatch(r"(?:and|what about|how about) (?:my |the )?([\w-]+(?: [\w-]+){0,3})[?.!]?", text)
            if name:
                subject = name[1]
                if past.metrics == ("expenses",) and past.kind in {"summary", "category"}:
                    return LedgerQuery("category", past.metrics, text, category=subject)
                if past.metrics == ("balance",):
                    return LedgerQuery("summary", past.metrics, text, account=subject.removesuffix(" account"))
                if past.metrics == ("budget",):
                    return LedgerQuery("category_budget", past.metrics, text, category=subject)
            return LedgerQuery("unsupported", past.metrics, text)
        metrics = metrics or past.metrics
        actual = True
    if not actual:
        return None

    if re.search(
        r"\b(?:mutual funds?|investments?|portfolio|savings rate|how many|number of|"
        r"how often|forecast|predict|projected|next week)\b", text,
    ):
        return LedgerQuery("unsupported", metrics, text)

    if re.search(r"\b(?:next|upcoming) month\b", text) and metrics != ("budget",):
        return LedgerQuery("unsupported", metrics, text)

    if past and (PERIOD_ONLY.fullmatch(text) or MONTH_ONLY.fullmatch(text)):
        return replace(past, text=text)
    if metrics == ("budget",):
        category = _budget_category(text)
        if category:
            return LedgerQuery("category_budget", metrics, text, category=category)
        if re.search(r"\b(?:category|categories)\b", text):
            return LedgerQuery("unsupported", metrics, text)
        return LedgerQuery("summary", metrics, text)
    if metrics == ("transfer",):
        if compare or trend or re.search(r"\b(?:from|to|between)\s+(?![0-9]{4}-[0-9]{2}-[0-9]{2}\b)[a-z]", text):
            return LedgerQuery("unsupported", metrics, text)
        return LedgerQuery("summary", metrics, text)
    if metrics == ("balance",):
        return LedgerQuery("unsupported" if compare or trend else "summary", metrics, text,
                           account=named_balance)

    if category_query:
        return LedgerQuery("top_category" if most_spent or re.search(RANK, text) else "categories", ("expenses",), text)
    if largest:
        if _category(text):
            return LedgerQuery("unsupported", metrics, text)
        requested = re.search(r"\btop\s+(\d+)\b", text)
        singular = re.search(r"\b(?:biggest|highest|largest|most expensive)\s+(?:expense|purchase|payment|transaction)\b", text)
        return LedgerQuery("largest", ("expenses",), text, count=int(requested[1]) if requested else 1 if singular else 5)
    if "transaction_total" not in metrics and re.search(r"\b(?:transactions?|purchases?|payments?)\b", text):
        return LedgerQuery("unsupported", metrics, text)

    category = _category(text) if "expenses" in metrics or metrics == ("income",) else None
    if metrics == ("income",) and not category:
        named = re.search(r"\b(salary|salaries|freelance|interest)\b", text)
        if named:
            category = "salary" if named[1] == "salaries" else named[1]
    same_month_cash_flow = (compare and set(metrics) == {"income", "expenses"}
                            and len(list(re.finditer(rf"{ISO_MONTH}|{NAMED_MONTH}|{RELATIVE}", text))) <= 1
                            and not re.search(r"\b(?:last|previous) month\b", text))
    if same_month_cash_flow:
        return LedgerQuery("summary", (*metrics, "cash_flow"), text)
    if compare or trend:
        supported = {"income", "expenses", "cash_flow", "savings", "transaction_total"}
        if category or any(metric not in supported for metric in metrics):
            return LedgerQuery("unsupported", metrics, text)
        return LedgerQuery("trend" if trend else "comparison", metrics or ("expenses",), text)
    if category:
        kind = "income" if metrics == ("income",) else "expense"
        return LedgerQuery("category", ("income" if kind == "income" else "expenses",), text,
                           category=category, category_kind=kind)
    return LedgerQuery("summary" if metrics else "unsupported", metrics, text)


def date_window(text, today):
    """Return inclusive local bounds, None without a date window, or () if invalid."""
    text = text.casefold()
    expressions = list(re.finditer(DATE_WINDOW, text))
    if not expressions:
        return None
    remainder = re.sub(DATE_WINDOW, "", text)
    if re.search(rf"{NAMED_MONTH}|{ISO_MONTH}|{RELATIVE}|{MULTI}", remainder):
        return ()
    try:
        if len(expressions) == 2:
            first, last = expressions
            separator = text[first.end():last.start()].strip()
            prefix = text[:first.start()].rstrip()
            if separator not in {"to", "through", "until", "and"} or (
                separator == "and" and not prefix.endswith("between")
            ):
                return ()
            start, end = date.fromisoformat(first[0]), date.fromisoformat(last[0])
        elif len(expressions) == 1:
            expression = expressions[0][0]
            if re.fullmatch(ISO_DATE, expression):
                if re.search(r"\b(?:from|since|between|through|until|to)\s+" + ISO_DATE, text):
                    return ()
                start = end = date.fromisoformat(expression)
            elif expression == "yesterday":
                start = end = today - timedelta(days=1)
            elif expression in {"today", "right now"}:
                start = end = today
            elif expression in {"last week", "previous week"}:
                end = today - timedelta(days=today.weekday() + 1)
                start = end - timedelta(days=6)
            elif expression == "this week":
                start, end = today - timedelta(days=today.weekday()), today
            elif expression.startswith(("month", "this month")):
                start, end = today.replace(day=1), today
            else:
                count = int(re.search(r"[0-9]+", expression)[0])
                if not 1 <= count <= MAX_RANGE_DAYS:
                    return ()
                start, end = today - timedelta(days=count - 1), today
        else:
            return ()
        return (start, end) if 0 <= (end - start).days < MAX_RANGE_DAYS else ()
    except (ValueError, OverflowError):
        return ()


def shift_month(month, steps):
    year, offset = divmod(month.year * 12 + month.month - 1 + steps, 12)
    return date(year, offset + 1, 1)


def reporting_months(query, today, *, previous_month=None):
    text = query.text
    range_text = re.sub(r"\b(?:between|since)\b", "", text) if query.kind == "comparison" else text
    if re.search(DAY_OR_RANGE, range_text):
        return ()
    current = today.replace(day=1)
    explicit = []
    try:
        for match in re.finditer(rf"{ISO_MONTH}|{NAMED_MONTH}|{RELATIVE}", text):
            year, month, name, named_year = match.groups()
            if year:
                period = date(int(year), int(month), 1)
            elif name:
                period = date(int(named_year), MONTH_NAMES[name], 1)
            else:
                if match[0] == "this month":
                    period = current
                elif re.fullmatch(r"(?:next|upcoming)\s+month", match[0]):
                    period = shift_month(previous_month or current, 1)
                else:
                    period = shift_month(previous_month or current, -1)
            if period not in explicit:
                explicit.append(period)
        leftover = re.sub(rf"{ISO_MONTH}|{NAMED_MONTH}|{RELATIVE}", "", text)
        month_only = MONTH_ONLY.fullmatch(leftover)
        if month_only:
            month = MONTH_NAMES[month_only[1]]
            anchor = previous_month or current
            year = anchor.year if month <= anchor.month else anchor.year - 1
            explicit.append(date(year, month, 1))
            leftover = ""
        if query.metrics:
            for named in TRANSACTION_MONTH.finditer(leftover):
                month = MONTH_NAMES[named[1] or named[2]]
                year = current.year if month <= current.month else current.year - 1
                period = date(year, month, 1)
                if period not in explicit:
                    explicit.append(period)
            leftover = TRANSACTION_MONTH.sub("", leftover)
        if re.search(UNQUALIFIED_MONTH, leftover) or re.search(OTHER_PERIOD, leftover):
            return ()
        if query.kind == "comparison":
            if len(explicit) > 2:
                return ()
            if len(explicit) == 2:
                return tuple(explicit)
            if explicit and re.search(r"\b(?:with|to|against|versus|vs|from|since)\b", text) and explicit[0] != (previous_month or current):
                return (previous_month or current, explicit[0])
            first = explicit[0] if explicit else current
            return (first, shift_month(first, -1))
        if len(explicit) > 1:
            return ()
        if query.kind == "trend":
            found = re.search(MULTI, text)
            count = int(found[1]) if found else 3
            if not 2 <= count <= 6:
                return ()
            ending = explicit[0] if explicit else shift_month(current, -1) if found else current
            return tuple(shift_month(ending, n) for n in range(1 - count, 1))
        if re.search(MULTI, text):
            return ()
        return (explicit[0] if explicit else current,)
    except ValueError:
        return ()
