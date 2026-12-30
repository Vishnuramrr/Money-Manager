"""User-scoped account creation and ledger balances."""

from .connection import write_transaction
from .seed import name_key
from .validation import local_date, required_text, to_paise


def require_active_user(connection, user_id):
    user = connection.execute(
        "SELECT id FROM users WHERE id = ? AND archived_at IS NULL", (user_id,)
    ).fetchone()
    if user is None:
        raise ValueError("Active user not found.")


def account_kind(kind):
    if kind not in ("cash", "bank", "other"):
        raise ValueError("Choose cash, bank, or other for the account kind.")
    return kind


def create_account(connection, user_id, *, name, kind, opening_date, opening_balance="0"):
    name = required_text(name)
    kind = account_kind(kind)
    day = local_date(opening_date)
    paise = to_paise(opening_balance)
    with write_transaction(connection):
        require_active_user(connection, user_id)
        return connection.execute(
            """INSERT INTO accounts (user_id, name, name_key, kind, opening_date, opening_balance_minor)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (user_id, name, name_key(name), kind, day, paise),
        ).lastrowid


def account_balances(connection, user_id, *, as_of, account_id=None):
    """Calculate all requested balances in two queries, using exact Python integers."""
    day = local_date(as_of)
    scope = "" if account_id is None else " AND id = ?"
    params = (user_id,) if account_id is None else (user_id, account_id)
    accounts = connection.execute(
        f"SELECT id, opening_date, opening_balance_minor FROM accounts WHERE user_id = ?{scope}", params,
    )
    balances = {row["id"]: row["opening_balance_minor"] if row["opening_date"] <= day else None
                for row in accounts}
    if not balances:
        return balances

    scope = "" if account_id is None else " AND (account_id = ? OR destination_account_id = ?)"
    params = (user_id, day) if account_id is None else (user_id, day, account_id, account_id)
    rows = connection.execute(
        f"""SELECT kind, account_id, destination_account_id, amount_minor FROM transactions
            WHERE user_id = ? AND voided_at IS NULL AND transaction_date <= ?{scope}""",
        params,
    )
    for row in rows:
        source, destination, amount = row["account_id"], row["destination_account_id"], row["amount_minor"]
        if balances.get(source) is not None:
            balances[source] += amount if row["kind"] == "income" else -amount
        if balances.get(destination) is not None:
            balances[destination] += amount
    return balances


def account_balance(connection, user_id, account_id, *, as_of):
    """Return integer paise, or None for a date before the account opens."""
    if account_id is None:
        raise ValueError("Account not found for this user.")
    balances = account_balances(connection, user_id, as_of=as_of, account_id=account_id)
    if not balances:
        raise ValueError("Account not found for this user.")
    return balances[account_id]
