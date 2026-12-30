"""Create, correct, void, and inspect user-owned ledger records."""

import json
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from .accounts import require_active_user
from .connection import write_transaction
from .validation import local_date, required_text, to_paise, utc_timestamp

FIELDS = ("kind", "account_id", "destination_account_id", "category_id", "amount_minor",
          "transaction_date", "occurred_at_utc", "description", "note")


class TransactionConflict(ValueError):
    """A previously used submission key or revision conflicts with this write."""


class StaleTransactionRevision(TransactionConflict):
    """The expected revision is no longer current, or the record was voided."""


class IdempotencyConflict(TransactionConflict):
    """A manual submission key was reused with different values."""


class InvalidAccountReference(ValueError):
    """The selected account cannot be used for this transaction."""


@dataclass(frozen=True)
class TransactionInput:
    kind: str
    account_id: int
    amount: str | int | Decimal
    transaction_date: date | str
    description: str
    category_id: int | None = None
    destination_account_id: int | None = None
    occurred_at_utc: datetime | str | None = None
    note: str | None = None


def _prepare(entry):
    if entry.kind not in ("income", "expense", "transfer"):
        raise ValueError("Choose income, expense, or transfer.")
    if entry.kind == "transfer":
        if entry.category_id is not None or entry.destination_account_id in (None, entry.account_id):
            raise InvalidAccountReference("A transfer needs two distinct accounts and no category.")
    elif entry.category_id is None or entry.destination_account_id is not None:
        raise ValueError("Income and expenses need a category and no destination account.")
    return (
        entry.kind, entry.account_id, entry.destination_account_id, entry.category_id,
        to_paise(entry.amount, minimum=1), local_date(entry.transaction_date),
        utc_timestamp(entry.occurred_at_utc) if entry.occurred_at_utc is not None else None,
        required_text(entry.description), entry.note,
    )


def _validate_references(connection, user_id, values, previous=None):
    kind, account_id, destination, category_id, _, day, *_ = values
    for field, identifier in (("account_id", account_id), ("destination_account_id", destination)):
        if identifier is None and field == "destination_account_id":
            continue
        account = connection.execute(
            "SELECT opening_date, archived_at FROM accounts WHERE user_id = ? AND id = ?",
            (user_id, identifier),
        ).fetchone()
        already_assigned = previous is not None and previous[field] == identifier
        if account is None or (account["archived_at"] is not None and not already_assigned):
            raise InvalidAccountReference("Choose an active account owned by this user.")
        if day < account["opening_date"]:
            raise InvalidAccountReference("A transaction cannot precede an account's opening date.")
    if category_id is not None:
        category = connection.execute(
            "SELECT archived_at FROM categories WHERE user_id = ? AND id = ? AND kind = ?",
            (user_id, category_id, kind),
        ).fetchone()
        already_assigned = previous is not None and previous["category_id"] == category_id
        if category is None or (category["archived_at"] is not None and not already_assigned):
            raise ValueError("Choose an active category of the matching kind owned by this user.")


def get_transaction(connection, user_id, transaction_id):
    return connection.execute(
        "SELECT * FROM transactions WHERE user_id = ? AND id = ?", (user_id, transaction_id)
    ).fetchone()


def audit_history(connection, user_id, transaction_id):
    return connection.execute(
        """SELECT * FROM transaction_audit_logs
           WHERE user_id = ? AND transaction_id = ? ORDER BY revision""",
        (user_id, transaction_id),
    ).fetchall()


def _local_actor(user_id):
    return "local_profile", f"local:{user_id}"


def create_transaction(connection, user_id, entry, *, idempotency_key=None):
    values = _prepare(entry)
    key = required_text(idempotency_key) if idempotency_key is not None else None
    with write_transaction(connection):
        require_active_user(connection, user_id)
        if key is not None:
            prior = connection.execute(
                """SELECT t.id, a.new_values FROM transactions AS t
                   JOIN transaction_audit_logs AS a
                     ON a.user_id = t.user_id AND a.transaction_id = t.id AND a.revision = 1
                   WHERE t.user_id = ? AND t.idempotency_key = ?""",
                (user_id, key),
            ).fetchone()
            if prior is not None:
                original = json.loads(prior["new_values"])
                if tuple(original[field] for field in FIELDS) != values:
                    raise IdempotencyConflict("This submission key was used with different values.")
                return prior["id"]
        _validate_references(connection, user_id, values)
        changed_at = utc_timestamp()
        return connection.execute(
            """INSERT INTO transactions (
                   user_id, kind, account_id, destination_account_id, category_id, amount_minor,
                   transaction_date, occurred_at_utc, description, note, idempotency_key,
                   created_at, updated_at, change_actor_kind, change_actor_ref
               ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (user_id, *values, key, changed_at, changed_at, *_local_actor(user_id)),
        ).lastrowid


def _editable_transaction(connection, user_id, transaction_id, revision):
    require_active_user(connection, user_id)
    previous = get_transaction(connection, user_id, transaction_id)
    if previous is None:
        raise ValueError("Transaction not found for this user.")
    if previous["voided_at"] is not None or previous["revision"] != revision:
        raise StaleTransactionRevision("Transaction changed or was voided. Reload before trying again.")
    return previous


def update_transaction(connection, user_id, transaction_id, revision, entry):
    values = _prepare(entry)
    with write_transaction(connection):
        previous = _editable_transaction(connection, user_id, transaction_id, revision)
        _validate_references(connection, user_id, values, previous)
        connection.execute(
            """UPDATE transactions SET kind = ?, account_id = ?, destination_account_id = ?,
                   category_id = ?, amount_minor = ?, transaction_date = ?, occurred_at_utc = ?,
                   description = ?, note = ?, revision = revision + 1, updated_at = ?,
                   change_actor_kind = ?, change_actor_ref = ?
               WHERE user_id = ? AND id = ? AND revision = ?""",
            (*values, utc_timestamp(), *_local_actor(user_id), user_id, transaction_id, revision),
        )


def void_transaction(connection, user_id, transaction_id, revision):
    with write_transaction(connection):
        _editable_transaction(connection, user_id, transaction_id, revision)
        changed_at = utc_timestamp()
        connection.execute(
            """UPDATE transactions SET voided_at = ?, updated_at = ?, revision = revision + 1,
                   change_actor_kind = ?, change_actor_ref = ?
               WHERE user_id = ? AND id = ? AND revision = ?""",
            (changed_at, changed_at, *_local_actor(user_id), user_id, transaction_id, revision),
        )
