from calendar import monthrange
from datetime import date
from typing import Literal
from core.errors import InvalidInput
from fastapi import APIRouter, Query

from api.dependencies import Service
from api.schemas import Balances, Breakdown, BudgetStatus, CashFlow, Dashboard, Month, Transaction

router = APIRouter(prefix="/dashboard", tags=["Dashboard"])


@router.get("", response_model=Dashboard)
def summary(service: Service, month: Month, recent_limit: int = Query(5, ge=1, le=200)):
    return service.dashboard_summary(month, recent_limit=recent_limit)


@router.get("/cash-flow", response_model=CashFlow)
def cash_flow(service: Service, month: Month):
    return service.dashboard_summary(month)


@router.get("/balances", response_model=Balances)
def balances(service: Service, month: Month):
    return service.dashboard_summary(month)


@router.get("/categories", response_model=list[Breakdown])
def category_breakdown(service: Service, month: Month, kind: Literal["expense", "income"] = "expense"):
    if kind == "expense":
        return service.dashboard_summary(month)["expense_breakdown"]
    try:
        first = date.fromisoformat(month)
        last = first.replace(day=monthrange(first.year, first.month)[1])
    except ValueError:
        raise InvalidInput("Choose a valid reporting month.") from None
    rows = service.range_activity(first.isoformat(), last.isoformat(), include_categories=True)["categories"]["income"]
    return sorted((row for row in rows if row["spent_minor"] > 0), key=lambda row: (-row["spent_minor"], row["category_id"]))


@router.get("/recent-transactions", response_model=list[Transaction])
def recent_transactions(service: Service, month: Month, limit: int = Query(5, ge=1, le=200)):
    return service.dashboard_summary(month, recent_limit=limit)["recent_transactions"]


@router.get("/budget-status", response_model=BudgetStatus)
def budget_status(service: Service, month: Month):
    return service.dashboard_summary(month)
