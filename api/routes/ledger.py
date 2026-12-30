from typing import Annotated

from fastapi import APIRouter, Header, Query, Response

from api import schemas as s
from api.dependencies import Service
from core.errors import InvalidInput

router = APIRouter()
IdempotencyKey = Annotated[str | None, Header(max_length=100)]


@router.get("/profile", response_model=s.Profile, tags=["Profile"])
def profile(service: Service):
    return service.active_profile()


@router.get("/accounts", response_model=list[s.Account], tags=["Accounts"])
def accounts(service: Service, include_archived: bool = False):
    return service.list_accounts(include_archived=include_archived)


@router.post("/accounts", response_model=s.Created, status_code=201, tags=["Accounts"])
def create_account(body: s.AccountCreate, service: Service):
    return {"id": service.create_account(**body.model_dump())}


@router.get("/accounts/{account_id}", response_model=s.Account, tags=["Accounts"])
def account(account_id: s.ResourceID, service: Service):
    return service.get_account(account_id)


@router.patch("/accounts/{account_id}", status_code=204, tags=["Accounts"])
def update_account(account_id: s.ResourceID, body: s.AccountUpdate, service: Service):
    service.update_account(account_id, **body.model_dump(exclude_none=True))
    return Response(status_code=204)


@router.post("/accounts/{account_id}/archive", status_code=204, tags=["Accounts"])
def archive_account(account_id: s.ResourceID, service: Service):
    service.archive_account(account_id)
    return Response(status_code=204)


@router.get("/categories/{kind}", response_model=list[s.Category], tags=["Categories"])
def categories(kind: s.CategoryKind, service: Service, include_archived: bool = False):
    return service.list_categories(kind, include_archived=include_archived)


@router.post("/categories", response_model=s.Category, status_code=201, tags=["Categories"])
def create_category(body: s.CategoryCreate, service: Service):
    category_id = service.create_category(**body.model_dump())
    return service.get_category(category_id)


@router.patch("/categories/{category_id}", response_model=s.Category, tags=["Categories"])
def rename_category(category_id: s.ResourceID, body: s.CategoryRename, service: Service):
    service.rename_category(category_id, name=body.name)
    return service.get_category(category_id)


@router.post("/categories/{category_id}/archive", response_model=s.Category, tags=["Categories"])
def archive_category(category_id: s.ResourceID, service: Service):
    service.archive_category(category_id)
    return service.get_category(category_id)


@router.get("/transactions", response_model=s.HistoryPage, tags=["Transactions"])
def history(filters: Annotated[s.HistoryQuery, Query()], service: Service):
    cursor = None
    if filters.cursor is not None:
        day, separator, identifier = filters.cursor.partition(":")
        if not separator or not identifier.isascii() or not identifier.isdecimal():
            raise InvalidInput("The transaction cursor is invalid.")
        cursor = (day, int(identifier))
    values = filters.model_dump(exclude={"cursor"})
    data = service.transaction_history(**values, after=cursor)
    next_cursor = data["next_cursor"]
    return {"items": data["items"], "next_cursor": f"{next_cursor[0]}:{next_cursor[1]}" if next_cursor else None}


@router.get("/transactions/{transaction_id}", response_model=s.Transaction, tags=["Transactions"])
def transaction(transaction_id: s.ResourceID, service: Service):
    return service.get_transaction(transaction_id)


@router.post("/transactions/income", response_model=s.Created, status_code=201, tags=["Transactions"])
def create_income(body: s.Entry, service: Service, idempotency_key: IdempotencyKey = None):
    return {"id": service.create_income(**body.model_dump(), idempotency_key=idempotency_key)}


@router.post("/transactions/expense", response_model=s.Created, status_code=201, tags=["Transactions"])
def create_expense(body: s.Entry, service: Service, idempotency_key: IdempotencyKey = None):
    return {"id": service.create_expense(**body.model_dump(), idempotency_key=idempotency_key)}


@router.post("/transactions/transfer", response_model=s.Created, status_code=201, tags=["Transactions"])
def create_transfer(body: s.Entry, service: Service, idempotency_key: IdempotencyKey = None):
    return {"id": service.create_transfer(**body.model_dump(), idempotency_key=idempotency_key)}


@router.put("/transactions/{transaction_id}", status_code=204, tags=["Transactions"])
def update_transaction(transaction_id: s.ResourceID, body: s.EntryUpdate, service: Service):
    service.update_transaction(transaction_id, **body.model_dump())
    return Response(status_code=204)


@router.post("/transactions/{transaction_id}/void", status_code=204, tags=["Transactions"])
def void_transaction(transaction_id: s.ResourceID, body: s.Revision, service: Service):
    service.void_transaction(transaction_id, body.revision)
    return Response(status_code=204)


@router.get("/budgets", response_model=list[s.Budget], tags=["Budgets"])
def budgets(month: s.Month, service: Service, include_archived: bool = False):
    return service.list_budgets(month, include_archived=include_archived)


@router.get("/budgets/summary", response_model=s.BudgetSummary, tags=["Budgets"])
def budget_summary(month: s.Month, service: Service, category_id: s.ResourceID | None = None):
    return service.budget_summary(month, category_id=category_id)


@router.post("/budgets", response_model=s.Created, status_code=201, tags=["Budgets"])
def create_budget(body: s.BudgetCreate, service: Service):
    return {"id": service.create_budget(**body.model_dump())}


@router.patch("/budgets/{budget_id}", status_code=204, tags=["Budgets"])
def update_budget(budget_id: s.ResourceID, body: s.BudgetUpdate, service: Service):
    service.update_budget_limit(budget_id, limit=body.limit)
    return Response(status_code=204)


@router.post("/budgets/{budget_id}/archive", status_code=204, tags=["Budgets"])
def archive_budget(budget_id: s.ResourceID, service: Service):
    service.archive_budget(budget_id)
    return Response(status_code=204)
