"""Apply the approved first migration and starter data atomically."""

import argparse
import sqlite3
from contextlib import closing
from pathlib import Path

from .connection import DEFAULT_PATH, open_configured, write_transaction
from .seed import seed_default_profile

SCHEMA_PATH = Path(__file__).with_name("schema.sql")
SCHEMA_VERSION = 1
TABLES = {"users", "accounts", "categories", "transactions", "budgets", "transaction_audit_logs"}


def schema_statements():
    statement = ""
    for line in SCHEMA_PATH.read_text(encoding="utf-8").splitlines(keepends=True):
        statement += line
        if sqlite3.complete_statement(statement):
            yield statement
            statement = ""
    if statement.strip():
        raise RuntimeError("Incomplete SQL in the database schema.")


def initialize(path=DEFAULT_PATH):
    """Return True on first setup. Preserve an already initialized database."""
    with closing(open_configured(path, create=True)) as connection, write_transaction(connection):
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        objects = connection.execute(
            "SELECT type, name FROM sqlite_schema WHERE name NOT LIKE 'sqlite_%'"
        ).fetchall()
        if version == SCHEMA_VERSION:
            tables = {row["name"] for row in objects if row["type"] == "table"}
            if tables != TABLES:
                raise RuntimeError("Database version matches but its tables do not.")
            return False
        if version != 0 or objects:
            raise RuntimeError("Refusing to initialize a database with an unrecognized schema.")
        for statement in schema_statements():
            if not statement.lstrip().startswith("PRAGMA"):
                connection.execute(statement)
        seed_default_profile(connection)
        connection.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
        return True


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Initialize the Smart Finance database.")
    parser.add_argument("--path", type=Path, default=DEFAULT_PATH)
    options = parser.parse_args()
    created = initialize(options.path)
    print(f"{'Initialized' if created else 'Already initialized'}: {options.path.resolve()}")
