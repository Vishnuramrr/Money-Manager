"""HTTP contracts. Monetary responses serialize exact paise as JSON strings."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, PlainSerializer, StringConstraints

Kind = Literal["income", "expense", "transfer"]
CategoryKind = Literal["income", "expense"]
AccountKind = Literal["cash", "bank", "other"]
ResourceID = Annotated[int, Field(gt=0, le=2**63 - 1)]
StrictID = Annotated[int, Field(strict=True, gt=0, le=2**63 - 1)]
Paise = Annotated[int, PlainSerializer(str, return_type=str, when_used="json")]
Rupees = Annotated[str, StringConstraints(strict=True, pattern=r"^-?[0-9]+(\.[0-9]{1,2})?$", max_length=24)]
Day = Annotated[str, StringConstraints(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")]
Month = Annotated[str, StringConstraints(pattern=r"^[0-9]{4}-[0-9]{2}-01$")]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Description = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Profile(BaseModel):
    display_name: str
    currency_code: str
    time_zone: str


class AccountCreate(Input):
    name: Name
    kind: AccountKind
    opening_date: Day
    opening_balance: Rupees = "0"


class AccountUpdate(Input):
    name: Name | None = None
    kind: AccountKind | None = None
    opening_date: Day | None = None
    opening_balance: Rupees | None = None


class Account(BaseModel):
    id: int
    name: str
    kind: AccountKind
    opening_date: str
    opening_balance_minor: Paise
    archived_at: str | None


class AccountBalance(Account):
    balance_minor: Paise


class Balances(BaseModel):
    balance_as_of: str
    total_balance_minor: Paise
    account_balances: list[AccountBalance]


class CategoryRename(Input):
    name: Name


class CategoryCreate(CategoryRename):
    kind: CategoryKind


class Category(BaseModel):
    id: int
    name: str
    kind: CategoryKind
    archived_at: str | None = None


class Entry(Input):
    account_id: StrictID
    amount: Rupees
    transaction_date: Day
    description: Description
    category_id: StrictID | None = None
    destination_account_id: StrictID | None = None
    occurred_at_utc: Annotated[str, StringConstraints(max_length=40)] | None = None
    note: Annotated[str, StringConstraints(max_length=2000)] | None = None


class Revision(Input):
    revision: StrictID


class EntryUpdate(Entry, Revision):
    kind: Kind


class Transaction(BaseModel):
    id: int
    kind: Kind
    account_id: int
    amount_minor: Paise
    transaction_date: str
    description: str
    category_id: int | None
    destination_account_id: int | None
    account_name: str | None = None
    destination_account_name: str | None = None
    category_name: str | None = None
    occurred_at_utc: str | None
    note: str | None
    revision: int
    voided_at: str | None


class HistoryQuery(Input):
    start: Day | None = None
    end: Day | None = None
    kind: Kind | None = None
    account_id: ResourceID | None = None
    category_id: ResourceID | None = None
    void_status: Literal["active", "voided", "all"] = "active"
    sort: Literal["newest", "oldest"] = "newest"
    search: Annotated[str, StringConstraints(strip_whitespace=True, max_length=200)] = ""
    limit: int = Field(default=25, ge=1, le=200)
    cursor: Annotated[str, StringConstraints(max_length=32)] | None = None


class HistoryPage(BaseModel):
    items: list[Transaction]
    next_cursor: str | None


class BudgetCreate(Input):
    month: Month
    limit: Rupees
    category_id: StrictID | None = None


class BudgetUpdate(Input):
    limit: Rupees


class Created(BaseModel):
    id: int


class Budget(BaseModel):
    id: int
    month_start: str
    category_id: int | None
    category_name: str | None
    limit_minor: Paise
    archived_at: str | None


class BudgetSummary(BaseModel):
    limit_minor: Paise | None
    spent_minor: Paise
    remaining_minor: Paise | None
    overage_minor: Paise | None


class CategoryBudget(Budget, BudgetSummary):
    limit_minor: Paise


class BudgetStatus(BaseModel):
    overall_budget: BudgetSummary
    category_budgets: list[CategoryBudget]


class Breakdown(BaseModel):
    category_id: int
    category_name: str
    spent_minor: Paise


class CashFlow(BaseModel):
    month_start: str
    income_minor: Paise
    expense_minor: Paise
    net_cash_flow_minor: Paise


class Dashboard(CashFlow, Balances, BudgetStatus):
    expense_breakdown: list[Breakdown]
    recent_transactions: list[Transaction]
