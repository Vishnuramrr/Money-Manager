"""User-scoped read queries and account maintenance."""

from .accounts import account_kind, require_active_user
from .connection import write_transaction
from .seed import name_key
from .validation import local_date, month_start, required_text, to_paise, utc_timestamp


def get_account(db, user_id, account_id):
    return db.execute("SELECT * FROM accounts WHERE user_id = ? AND id = ?", (user_id, account_id)).fetchone()


def list_accounts(db, user_id, *, include_archived=False):
    return db.execute(
        """SELECT * FROM accounts WHERE user_id = ? AND (? OR archived_at IS NULL)
           ORDER BY name_key, id""", (user_id, include_archived),
    ).fetchall()


def update_account(db, user_id, account_id, *, name=None, kind=None, opening_date=None, opening_balance=None):
    with write_transaction(db):
        require_active_user(db, user_id)
        current = get_account(db, user_id, account_id)
        if current is None or current["archived_at"] is not None:
            raise LookupError("Active account not found.")
        name = current["name"] if name is None else required_text(name)
        kind = current["kind"] if kind is None else account_kind(kind)
        day = current["opening_date"] if opening_date is None else local_date(opening_date)
        balance = current["opening_balance_minor"] if opening_balance is None else to_paise(opening_balance)
        if (day, balance) != (current["opening_date"], current["opening_balance_minor"]) and db.execute(
            """SELECT 1 FROM transactions WHERE user_id = ?
               AND (account_id = ? OR destination_account_id = ?) LIMIT 1""",
            (user_id, account_id, account_id),
        ).fetchone():
            raise ValueError("Opening details cannot change after account activity.")
        db.execute(
            """UPDATE accounts SET name = ?, name_key = ?, kind = ?, opening_date = ?, opening_balance_minor = ?
               WHERE user_id = ? AND id = ? AND archived_at IS NULL""",
            (name, name_key(name), kind, day, balance, user_id, account_id),
        )


def archive_account(db, user_id, account_id):
    with write_transaction(db):
        require_active_user(db, user_id)
        result = db.execute(
            "UPDATE accounts SET archived_at = ? WHERE user_id = ? AND id = ? AND archived_at IS NULL",
            (utc_timestamp(), user_id, account_id),
        )
        if result.rowcount != 1:
            raise LookupError("Active account not found.")


def get_category(db, user_id, category_id):
    return db.execute("SELECT * FROM categories WHERE user_id = ? AND id = ?", (user_id, category_id)).fetchone()


def list_categories(db, user_id, *, kind=None, include_archived=False):
    return db.execute(
        """SELECT * FROM categories WHERE user_id = ? AND (? IS NULL OR kind = ?)
           AND (? OR archived_at IS NULL) ORDER BY name_key, id""",
        (user_id, kind, kind, include_archived),
    ).fetchall()


def create_category(db, user_id, *, kind, name):
    if kind not in ("income", "expense"):
        raise ValueError("Category type must be income or expense.")
    name = required_text(name)
    with write_transaction(db):
        require_active_user(db, user_id)
        return db.execute(
            "INSERT INTO categories (user_id, kind, name, name_key) VALUES (?, ?, ?, ?)",
            (user_id, kind, name, name_key(name)),
        ).lastrowid


def rename_category(db, user_id, category_id, *, name):
    name = required_text(name)
    with write_transaction(db):
        require_active_user(db, user_id)
        result = db.execute(
            """UPDATE categories SET name = ?, name_key = ?
               WHERE user_id = ? AND id = ? AND archived_at IS NULL""",
            (name, name_key(name), user_id, category_id),
        )
        if result.rowcount != 1:
            raise LookupError("Active category not found.")


def archive_category(db, user_id, category_id):
    with write_transaction(db):
        require_active_user(db, user_id)
        result = db.execute(
            """UPDATE categories SET archived_at = ?
               WHERE user_id = ? AND id = ? AND archived_at IS NULL""",
            (utc_timestamp(), user_id, category_id),
        )
        if result.rowcount != 1:
            raise LookupError("Active category not found.")


def get_budget(db, user_id, budget_id):
    return db.execute("SELECT * FROM budgets WHERE user_id = ? AND id = ?", (user_id, budget_id)).fetchone()


def list_budgets(db, user_id, month, *, include_archived=False):
    return db.execute(
        """SELECT b.*, c.name AS category_name FROM budgets AS b
           LEFT JOIN categories AS c ON c.user_id = b.user_id AND c.id = b.category_id
           WHERE b.user_id = ? AND b.month_start = ? AND (? OR b.archived_at IS NULL)
           ORDER BY b.category_id IS NOT NULL, c.name_key, b.id""",
        (user_id, month_start(month), include_archived),
    ).fetchall()


def transaction_page(db, user_id, *, start=None, end=None, kind=None, account_id=None,
                     category_id=None, void_status="active", after=None, limit=50, search="", sort="newest"):
    predicates = ["t.user_id = ?"]
    parameters = [user_id]
    for clause, value in (
        ("t.transaction_date >= ?", start), ("t.transaction_date <= ?", end),
        ("t.kind = ?", kind), ("t.category_id = ?", category_id),
    ):
        if value is not None:
            predicates.append(clause)
            parameters.append(value)
    if account_id is not None:
        predicates.append("(t.account_id = ? OR t.destination_account_id = ?)")
        parameters.extend((account_id, account_id))
    if void_status == "active":
        predicates.append("t.voided_at IS NULL")
    elif void_status == "voided":
        predicates.append("t.voided_at IS NOT NULL")
    if search:
        # Treat search as literal text and match all pages before limiting the results.
        escaped = search.replace("!", "!!").replace("%", "!%").replace("_", "!_")
        pattern = f"%{escaped}%"
        predicates.append("""(t.description LIKE ? ESCAPE '!' OR t.note LIKE ? ESCAPE '!'
                              OR a.name LIKE ? ESCAPE '!' OR d.name LIKE ? ESCAPE '!'
                              OR c.name LIKE ? ESCAPE '!')""")
        parameters.extend([pattern] * 5)
    direction, comparison = ("ASC", ">") if sort == "oldest" else ("DESC", "<")
    if after is not None:
        predicates.append(f"(t.transaction_date, t.id) {comparison} (?, ?)")
        parameters.extend(after)
    rows = db.execute(
        f"""SELECT t.*, a.name AS account_name, d.name AS destination_account_name,
                    c.name AS category_name
             FROM transactions AS t
             JOIN accounts AS a ON a.user_id = t.user_id AND a.id = t.account_id
             LEFT JOIN accounts AS d ON d.user_id = t.user_id AND d.id = t.destination_account_id
             LEFT JOIN categories AS c ON c.user_id = t.user_id AND c.id = t.category_id
             WHERE {' AND '.join(predicates)}
             ORDER BY t.transaction_date {direction}, t.id {direction} LIMIT ?""",
        (*parameters, limit + 1),
    ).fetchall()
    page = rows[:limit]
    last = page[-1] if len(rows) > limit else None
    return {
        "items": [dict(row) for row in page],
        "next_cursor": (last["transaction_date"], last["id"]) if last is not None else None,
    }
