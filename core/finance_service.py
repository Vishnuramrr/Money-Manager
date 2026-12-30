"""Public backend operations for the initialized Smart Finance profile."""

import sqlite3
from calendar import monthrange
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from database import accounts, backend_queries as queries, budgets, transactions
from database.connection import DEFAULT_PATH
from database.repository import ProfileUnavailable, for_default_profile
from database.validation import MAX_PAISE, local_date, month_start

from . import errors


def _local_today(time_zone):
    return datetime.now(ZoneInfo(time_zone)).date()


def _identifier(value, label):
    if type(value) is not int or not 1 <= value <= MAX_PAISE:
        raise errors.InvalidInput(f"{label} must be a positive integer.")
    return value


def _found(row, label, error=errors.RecordNotFound):
    if row is None:
        raise error(f"{label} is unavailable for the active profile.")
    return dict(row)


def _entry(kind, details):
    try:
        entry = transactions.TransactionInput(kind=kind, **details)
    except TypeError:
        raise errors.InvalidInput("Supply only valid transaction fields.") from None
    if type(entry.account_id) is not int or not 1 <= entry.account_id <= MAX_PAISE:
        raise errors.InvalidAccountReference("Choose a valid account.")
    if entry.destination_account_id is not None and (
        type(entry.destination_account_id) is not int or not 1 <= entry.destination_account_id <= MAX_PAISE
    ):
        raise errors.InvalidAccountReference("Choose a valid destination account.")
    if entry.category_id is not None:
        _identifier(entry.category_id, "Category ID")
    if entry.note is not None and not isinstance(entry.note, str):
        raise errors.InvalidInput("Note must be text.")
    return entry


def _sqlite_error(error):
    code = getattr(error, "sqlite_errorcode", 0)
    if code & 0xFF in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
        return errors.DatabaseContention("The database is busy. Try again shortly.")
    if code in (sqlite3.SQLITE_CONSTRAINT_UNIQUE, sqlite3.SQLITE_CONSTRAINT_PRIMARYKEY):
        return errors.DuplicateRecord("That record already exists.")
    if isinstance(error, sqlite3.IntegrityError):
        return errors.DatabaseIntegrityError("The operation did not satisfy a database integrity rule.")
    return errors.DatabaseUnavailable("The finance database is unavailable.")


class FinanceService:
    """Expose finance operations without accepting an owner ID or exposing a connection."""

    def __init__(self, database_path=DEFAULT_PATH, *, today=_local_today):
        self._database_path = Path(database_path)
        self._today = today

    @contextmanager
    def _session(self, *, snapshot=False):
        try:
            with for_default_profile(self._database_path, snapshot=snapshot) as repository:
                yield repository
        except ProfileUnavailable as error:
            raise errors.RecordNotFound(str(error)) from None
        except transactions.InvalidAccountReference as error:
            raise errors.InvalidAccountReference(str(error)) from None
        except transactions.StaleTransactionRevision as error:
            raise errors.StaleRevision(str(error)) from None
        except transactions.IdempotencyConflict as error:
            raise errors.DuplicateRecord(str(error)) from None
        except sqlite3.Error as error:
            raise _sqlite_error(error) from None
        except LookupError as error:
            raise errors.RecordNotFound(str(error)) from None
        except ValueError as error:
            raise errors.InvalidInput(str(error)) from None

    def ledger_backup(self):
        """Download a consistent ledger snapshot without changing the live database."""
        from core.ledger_backup import create_backup
        try:
            return create_backup(self._database_path)
        except sqlite3.Error as error:
            raise _sqlite_error(error) from None

    def active_profile(self):
        with self._session() as repo:
            return repo.profile

    def reporting_date(self):
        return self._today(self.active_profile()["time_zone"])

    def create_account(self, *, name, kind, opening_date, opening_balance="0"):
        with self._session() as repo:
            return repo.run(accounts.create_account, name=name, kind=kind,
                            opening_date=opening_date, opening_balance=opening_balance)

    def get_account(self, account_id):
        with self._session() as repo:
            return _found(repo.run(queries.get_account, _identifier(account_id, "Account ID")), "Account")

    def list_accounts(self, *, include_archived=False):
        with self._session() as repo:
            return [dict(row) for row in repo.run(queries.list_accounts, include_archived=include_archived)]

    def update_account(self, account_id, *, name=None, kind=None, opening_date=None, opening_balance=None):
        identifier = _identifier(account_id, "Account ID")
        with self._session() as repo:
            _found(repo.run(queries.get_account, identifier), "Account", errors.OwnershipViolation)
            repo.run(queries.update_account, identifier, name=name, kind=kind,
                     opening_date=opening_date, opening_balance=opening_balance)

    def archive_account(self, account_id):
        identifier = _identifier(account_id, "Account ID")
        with self._session() as repo:
            _found(repo.run(queries.get_account, identifier), "Account", errors.OwnershipViolation)
            repo.run(queries.archive_account, identifier)

    def list_categories(self, kind, *, include_archived=False):
        if kind not in ("income", "expense"):
            raise errors.InvalidInput("Category type must be income or expense.")
        with self._session() as repo:
            return [dict(row) for row in repo.run(queries.list_categories, kind=kind, include_archived=include_archived)]

    def create_category(self, *, kind, name):
        with self._session() as repo:
            return repo.run(queries.create_category, kind=kind, name=name)

    def rename_category(self, category_id, *, name):
        with self._session() as repo:
            repo.run(queries.rename_category, _identifier(category_id, "Category ID"), name=name)

    def archive_category(self, category_id):
        with self._session() as repo:
            repo.run(queries.archive_category, _identifier(category_id, "Category ID"))

    def get_category(self, category_id):
        with self._session() as repo:
            return _found(repo.run(queries.get_category, _identifier(category_id, "Category ID")), "Category")

    def _create_transaction(self, kind, idempotency_key, details):
        entry = _entry(kind, details)
        with self._session() as repo:
            return repo.run(transactions.create_transaction, entry, idempotency_key=idempotency_key)

    def create_income(self, *, idempotency_key=None, **details):
        return self._create_transaction("income", idempotency_key, details)

    def create_expense(self, *, idempotency_key=None, **details):
        return self._create_transaction("expense", idempotency_key, details)

    def create_transfer(self, *, idempotency_key=None, **details):
        return self._create_transaction("transfer", idempotency_key, details)

    def get_transaction(self, transaction_id):
        with self._session() as repo:
            row = repo.run(transactions.get_transaction, _identifier(transaction_id, "Transaction ID"))
            return _found(row, "Transaction")

    def transaction_audit_history(self, transaction_id):
        identifier = _identifier(transaction_id, "Transaction ID")
        with self._session(snapshot=True) as repo:
            _found(repo.run(transactions.get_transaction, identifier), "Transaction")
            return [dict(row) for row in repo.run(transactions.audit_history, identifier)]

    def update_transaction(self, transaction_id, revision, *, kind, **details):
        identifier = _identifier(transaction_id, "Transaction ID")
        revision = _identifier(revision, "Revision")
        entry = _entry(kind, details)
        with self._session() as repo:
            _found(repo.run(transactions.get_transaction, identifier), "Transaction", errors.OwnershipViolation)
            repo.run(transactions.update_transaction, identifier, revision, entry)

    def void_transaction(self, transaction_id, revision):
        identifier = _identifier(transaction_id, "Transaction ID")
        revision = _identifier(revision, "Revision")
        with self._session() as repo:
            _found(repo.run(transactions.get_transaction, identifier), "Transaction", errors.OwnershipViolation)
            repo.run(transactions.void_transaction, identifier, revision)

    def transaction_history(self, *, start=None, end=None, kind=None, account_id=None,
                            category_id=None, void_status="active", after=None, limit=50, search="", sort="newest"):
        """Return a page ordered by local date and ID in the requested direction."""
        if kind not in (None, "income", "expense", "transfer"):
            raise errors.InvalidInput("Transaction type must be income, expense, or transfer.")
        if void_status not in ("active", "voided", "all"):
            raise errors.InvalidInput("Void status must be active, voided, or all.")
        if type(limit) is not int or not 1 <= limit <= 200:
            raise errors.InvalidInput("Page size must be between 1 and 200.")
        if sort not in ("newest", "oldest"):
            raise errors.InvalidInput("Sort order must be newest or oldest.")
        if not isinstance(search, str) or len(search) > 200:
            raise errors.InvalidInput("Use up to 200 characters for transaction search.")
        with self._session(snapshot=True) as repo:
            start = local_date(start) if start is not None else None
            end = local_date(end) if end is not None else None
            if start is not None and end is not None and start > end:
                raise errors.InvalidInput("The end date must be on or after the start date.")
            if after is not None:
                if not isinstance(after, (tuple, list)) or len(after) != 2:
                    raise errors.InvalidInput("The cursor must contain a date and transaction ID.")
                after = (local_date(after[0]), _identifier(after[1], "Cursor transaction ID"))
            if account_id is not None:
                _found(repo.run(queries.get_account, _identifier(account_id, "Account ID")),
                       "Account", errors.OwnershipViolation)
            if category_id is not None:
                _found(repo.run(queries.get_category, _identifier(category_id, "Category ID")),
                       "Category", errors.OwnershipViolation)
            return repo.run(queries.transaction_page, start=start, end=end, kind=kind,
                            account_id=account_id, category_id=category_id, void_status=void_status,
                            after=after, limit=limit, search=search.strip(), sort=sort)

    @staticmethod
    def _expense_category(repo, category_id):
        if category_id is not None:
            category = _found(repo.run(queries.get_category, _identifier(category_id, "Category ID")),
                              "Category", errors.OwnershipViolation)
            if category["kind"] != "expense":
                raise errors.InvalidInput("A budget requires an expense category.")

    def create_budget(self, month, *, limit, category_id=None):
        with self._session() as repo:
            self._expense_category(repo, category_id)
            return repo.run(budgets.create_budget, month, limit=limit, category_id=category_id)

    def update_budget_limit(self, budget_id, *, limit):
        identifier = _identifier(budget_id, "Budget ID")
        with self._session() as repo:
            budget = _found(repo.run(queries.get_budget, identifier), "Budget", errors.OwnershipViolation)
            if budget["archived_at"] is not None:
                raise errors.RecordNotFound("Active budget is unavailable.")
            repo.run(budgets.update_budget_limit, identifier, limit=limit)

    def archive_budget(self, budget_id):
        identifier = _identifier(budget_id, "Budget ID")
        with self._session() as repo:
            budget = _found(repo.run(queries.get_budget, identifier), "Budget", errors.OwnershipViolation)
            if budget["archived_at"] is not None:
                raise errors.RecordNotFound("Active budget is unavailable.")
            repo.run(budgets.archive_budget, identifier)

    def list_budgets(self, month, *, include_archived=False):
        with self._session() as repo:
            return [dict(row) for row in repo.run(queries.list_budgets, month, include_archived=include_archived)]

    def budget_summary(self, month, *, category_id=None):
        with self._session(snapshot=True) as repo:
            self._expense_category(repo, category_id)
            return repo.run(budgets.budget_summary, month, category_id=category_id,
                            through=self._today(repo.profile["time_zone"]))

    def range_activity(self, start, end, *, include_categories=False):
        """Report exact active transaction activity for a bounded date window."""
        with self._session(snapshot=True) as repo:
            first, last = (date.fromisoformat(local_date(value)) for value in (start, end))
            if not 0 <= (last - first).days < 366:
                raise errors.InvalidInput("Choose an ordered date range of at most 366 days.")
            actual_end = min(last, self._today(repo.profile["time_zone"]))
            totals, amounts = repo.run(budgets.activity_between, first.isoformat(), actual_end.isoformat(),
                                       category_kinds=("income", "expense") if include_categories else ())
            categories = {}
            for kind, by_id in amounts.items():
                rows = repo.run(queries.list_categories, kind=kind, include_archived=True)
                categories[kind] = [
                    {"category_id": row["id"], "category_name": row["name"],
                     "spent_minor": by_id.get(row["id"], 0)}
                    for row in rows
                ]
            return {
                "income_minor": totals["income"], "expense_minor": totals["expense"],
                "transfer_minor": totals["transfer"], "net_cash_flow_minor": totals["income"] - totals["expense"],
                "transaction_total_minor": totals["income"] + totals["expense"] + totals["transfer"],
                "categories": categories,
            }

    def balances_as_of(self, day):
        """Use the existing account balance rules for a specific local date."""
        with self._session(snapshot=True) as repo:
            cutoff = min(local_date(day), self._today(repo.profile["time_zone"]).isoformat())
            balances = repo.run(accounts.account_balances, as_of=cutoff)
            return [dict(row, balance_minor=balances[row["id"]])
                    for row in repo.run(queries.list_accounts, include_archived=True)]

    def dashboard_summary(self, month, *, recent_limit=5):
        """Return actual balances and activity through the earlier of today and month-end."""
        if type(recent_limit) is not int or not 1 <= recent_limit <= 200:
            raise errors.InvalidInput("Recent transaction limit must be between 1 and 200.")
        with self._session(snapshot=True) as repo:
            first = date.fromisoformat(month_start(month))
            last = first.replace(day=monthrange(first.year, first.month)[1])
            cutoff = min(last, self._today(repo.profile["time_zone"]))
            balances = repo.run(accounts.account_balances, as_of=cutoff.isoformat())
            balance_rows = [
                dict(row, balance_minor=balances[row["id"]])
                for row in repo.run(queries.list_accounts, include_archived=True)
                if balances[row["id"]] is not None
            ]
            totals, spending = repo.run(budgets.monthly_activity, first, through=cutoff)
            names = {row["id"]: row["name"]
                     for row in repo.run(queries.list_categories, kind="expense", include_archived=True)}
            breakdown = [
                {"category_id": category_id, "category_name": names[category_id], "spent_minor": spent}
                for category_id, spent in sorted(spending.items(), key=lambda item: (-item[1], item[0]))
            ]
            limits = {row["category_id"]: dict(row) for row in repo.run(queries.list_budgets, first)}
            overall = limits.pop(None, None)
            category_budgets = [
                dict(row, **budgets.summarize_limit(row["limit_minor"], spending.get(category_id, 0)))
                for category_id, row in limits.items()
            ]
            return {
                "month_start": first.isoformat(),
                "balance_as_of": cutoff.isoformat(),
                "total_balance_minor": sum(row["balance_minor"] for row in balance_rows),
                "income_minor": totals["income"],
                "expense_minor": totals["expense"],
                "net_cash_flow_minor": totals["income"] - totals["expense"],
                "expense_breakdown": breakdown,
                "recent_transactions": repo.run(queries.transaction_page, start=first.isoformat(),
                                                end=last.isoformat(), limit=recent_limit)["items"],
                "overall_budget": budgets.summarize_limit(
                    overall["limit_minor"] if overall else None, totals["expense"],
                ),
                "category_budgets": category_budgets,
                "account_balances": balance_rows,
            }
