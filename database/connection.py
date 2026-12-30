"""Configure SQLite connections for the finance database."""

import sqlite3
from contextlib import contextmanager
from pathlib import Path

DEFAULT_PATH = Path(__file__).with_name("smart_finance.sqlite3")
AUDIT_TRIGGERS = {"transactions_audit_create", "transactions_audit_change"}


SCHEMA_ACTIONS = {
    sqlite3.SQLITE_ATTACH, sqlite3.SQLITE_DETACH, sqlite3.SQLITE_ALTER_TABLE,
    sqlite3.SQLITE_CREATE_INDEX, sqlite3.SQLITE_CREATE_TEMP_INDEX,
    sqlite3.SQLITE_CREATE_TABLE, sqlite3.SQLITE_CREATE_TEMP_TABLE,
    sqlite3.SQLITE_CREATE_TRIGGER, sqlite3.SQLITE_CREATE_TEMP_TRIGGER,
    sqlite3.SQLITE_CREATE_VIEW, sqlite3.SQLITE_CREATE_TEMP_VIEW, sqlite3.SQLITE_CREATE_VTABLE,
    sqlite3.SQLITE_DROP_INDEX, sqlite3.SQLITE_DROP_TEMP_INDEX,
    sqlite3.SQLITE_DROP_TABLE, sqlite3.SQLITE_DROP_TEMP_TABLE,
    sqlite3.SQLITE_DROP_TRIGGER, sqlite3.SQLITE_DROP_TEMP_TRIGGER,
    sqlite3.SQLITE_DROP_VIEW, sqlite3.SQLITE_DROP_TEMP_VIEW, sqlite3.SQLITE_DROP_VTABLE,
}
PROTECTED_PRAGMAS = {"foreign_keys", "recursive_triggers", "user_version", "writable_schema"}


def _protect_schema(action, name, argument, database, source):
    if action in SCHEMA_ACTIONS:
        return sqlite3.SQLITE_DENY
    if action == sqlite3.SQLITE_PRAGMA and name.casefold() in PROTECTED_PRAGMAS and argument is not None:
        return sqlite3.SQLITE_DENY
    if action == sqlite3.SQLITE_DELETE and name in {"users", "accounts", "categories", "budgets"}:
        return sqlite3.SQLITE_DENY
    if action == sqlite3.SQLITE_INSERT and name == "transaction_audit_logs" and source not in AUDIT_TRIGGERS:
        return sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK


def open_configured(path, *, create=False):
    """Open in read/write mode. Only explicit initialization may create a file."""
    mode = "rwc" if create else "rw"
    uri = f"{Path(path).resolve().as_uri()}?mode={mode}"
    connection = sqlite3.connect(uri, uri=True, autocommit=True)
    connection.row_factory = sqlite3.Row
    try:
        for pragma in ("foreign_keys", "recursive_triggers"):
            connection.execute(f"PRAGMA {pragma} = ON")
            if connection.execute(f"PRAGMA {pragma}").fetchone()[0] != 1:
                raise RuntimeError(f"Could not enable SQLite {pragma}.")
    except BaseException:
        connection.close()
        raise
    return connection


@contextmanager
def connect(path=DEFAULT_PATH):
    """Open and close a normal application connection."""
    connection = open_configured(path)
    try:
        connection.set_authorizer(_protect_schema)
        yield connection
    finally:
        connection.close()


@contextmanager
def write_transaction(connection):
    """Acquire the write lock before reading data used in a mutation."""
    connection.execute("BEGIN IMMEDIATE")
    try:
        yield
        connection.execute("COMMIT")
    except BaseException:
        if connection.in_transaction:
            connection.execute("ROLLBACK")
        raise
