"""Exercise the approved database against isolated, temporary stores."""

import json
import sqlite3
import unittest
from contextlib import closing
from dataclasses import replace
from datetime import date
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

from database.accounts import account_balance, create_account
from database.budgets import archive_budget, budget_summary, create_budget, monthly_cash_flow, update_budget_limit
from database.connection import connect, open_configured
from database.initialize import SCHEMA_PATH, TABLES, initialize
from database.seed import STARTER_CATEGORIES
from database.transactions import (
    TransactionConflict, TransactionInput, audit_history, create_transaction,
    get_transaction, update_transaction, void_transaction,
)
from database.validation import to_inr, to_paise

DAY = "2030-01-15"
MONTH = "2030-01-01"


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(TemporaryDirectory())) / "test.sqlite3"
        self.assertTrue(initialize(self.path))
        self.db = self.enterContext(connect(self.path))
        self.user = self.db.execute("SELECT id FROM users").fetchone()["id"]
        accounts = dict(self.db.execute("SELECT name, id FROM accounts WHERE user_id = ?", (self.user,)))
        self.cash, self.bank = accounts["Cash"], accounts["Bank"]
        self.salary = self.category("Salary")
        self.groceries = self.category("Groceries")

    def category(self, name):
        return self.db.execute("SELECT id FROM categories WHERE user_id = ? AND name = ?",
                               (self.user, name)).fetchone()["id"]

    def expense(self, amount="20.25"):
        return TransactionInput("expense", self.cash, amount, DAY, "Groceries", category_id=self.groceries)

    def add_income(self):
        return create_transaction(self.db, self.user, TransactionInput(
            "income", self.cash, "100.50", DAY, "Salary", category_id=self.salary,
        ))

    def add_transfer(self):
        return create_transaction(self.db, self.user, TransactionInput(
            "transfer", self.cash, "12.25", DAY, "Savings", destination_account_id=self.bank,
        ))

    def other_user(self):
        return self.db.execute("INSERT INTO users(display_name) VALUES (?)", ("Second profile",)).lastrowid

    def test_exact_schema_and_starter_rows(self):
        tables = {row[0] for row in self.db.execute("SELECT name FROM sqlite_schema WHERE type = 'table'")}
        self.assertEqual(tables, TABLES)
        self.assertEqual(tuple(self.db.execute("SELECT display_name, currency_code FROM users").fetchone()),
                         ("My Finance", "INR"))
        self.assertEqual([tuple(row) for row in self.db.execute(
            "SELECT name, kind, opening_balance_minor FROM accounts ORDER BY id"
        )], [("Cash", "cash", 0), ("Bank", "bank", 0)])
        for kind, names in STARTER_CATEGORIES.items():
            rows = self.db.execute("SELECT name FROM categories WHERE kind = ? ORDER BY id", (kind,))
            self.assertEqual(tuple(row[0] for row in rows), names)
        for table in ("transactions", "budgets", "transaction_audit_logs"):
            with self.subTest(table=table):
                self.assertEqual(self.db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0], 0)
        self.assertEqual(self.db.execute("PRAGMA integrity_check").fetchone()[0], "ok")

    def test_sql_matches_the_approved_reference(self):
        design = SCHEMA_PATH.parent.parent / "docs" / "database-design.md"
        approved = design.read_text(encoding="utf-8").split("```sql\n", 1)[1].split("```", 1)[0]
        self.assertEqual(SCHEMA_PATH.read_text(encoding="utf-8"), approved)

    def test_foreign_keys_on_every_connection(self):
        with connect(self.path) as second:
            for pragma in ("foreign_keys", "recursive_triggers"):
                self.assertEqual(second.execute(f"PRAGMA {pragma}").fetchone()[0], 1)
            with self.assertRaises(sqlite3.IntegrityError):
                second.execute("INSERT INTO categories(user_id,name,name_key,kind) VALUES (?,?,?,?)",
                               (9999, "Missing owner", "missing", "expense"))

    def test_cross_user_foreign_keys_reject_accounts_and_categories(self):
        other = self.other_user()
        other_cash = create_account(self.db, other, name="Cash", kind="cash", opening_date=DAY)
        sql = """INSERT INTO transactions(user_id,kind,account_id,category_id,amount_minor,
                 transaction_date,description,change_actor_kind,change_actor_ref) VALUES (?,?,?,?,?,?,?,?,?)"""
        for account, category in ((other_cash, self.groceries), (self.cash, self.salary)):
            with self.subTest(account=account, category=category), self.assertRaises(sqlite3.IntegrityError):
                self.db.execute(sql, (self.user, "expense", account, category, 100, DAY, "Test",
                                      "local_profile", f"local:{self.user}"))
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("INSERT INTO budgets(user_id,month_start,category_id,limit_minor) VALUES (?,?,?,?)",
                            (other, MONTH, self.groceries, 100))

    def test_create_account_and_no_balance_before_opening(self):
        account = create_account(self.db, self.user, name="Savings", kind="other",
                                 opening_date=DAY, opening_balance="-3.50")
        self.assertEqual(account_balance(self.db, self.user, account, as_of=DAY), -350)
        self.assertIsNone(account_balance(self.db, self.user, account, as_of="2030-01-14"))
        with self.assertRaises(sqlite3.IntegrityError):
            create_account(self.db, self.user, name="  SAVINGS ", kind="other", opening_date=DAY)

    def test_income_increases_balance(self):
        self.add_income()
        self.assertEqual(account_balance(self.db, self.user, self.cash, as_of=DAY), 10050)

    def test_expense_decreases_balance(self):
        create_transaction(self.db, self.user, self.expense())
        self.assertEqual(account_balance(self.db, self.user, self.cash, as_of=DAY), -2025)

    def test_transfer_moves_equal_paise_without_changing_cash_flow(self):
        self.add_income()
        create_transaction(self.db, self.user, self.expense())
        transfer = self.add_transfer()
        self.assertEqual(account_balance(self.db, self.user, self.cash, as_of=DAY), 6800)
        self.assertEqual(account_balance(self.db, self.user, self.bank, as_of=DAY), 1225)
        self.assertEqual(monthly_cash_flow(self.db, self.user, MONTH), {"income": 10050, "expense": 2025})
        void_transaction(self.db, self.user, transfer, 1)
        self.assertEqual(account_balance(self.db, self.user, self.cash, as_of=DAY), 8025)
        self.assertEqual(account_balance(self.db, self.user, self.bank, as_of=DAY), 0)

    def test_validation_rejects_bad_dates_amounts_and_references(self):
        other = self.other_user()
        other_bank = create_account(self.db, other, name="Bank", kind="bank", opening_date=DAY)
        recent_bank = create_account(self.db, self.user, name="Later bank", kind="bank",
                                     opening_date="2030-01-16")
        for entry in (
            replace(self.expense(), amount="0"),
            replace(self.expense(), amount="-1"),
            replace(self.expense(), transaction_date="2030-02-30"),
            replace(self.expense(), category_id=self.salary),
            TransactionInput("transfer", self.cash, "1", DAY, "Self", destination_account_id=self.cash),
            TransactionInput("transfer", self.cash, "1", DAY, "Other", destination_account_id=other_bank),
            TransactionInput("transfer", self.cash, "1", DAY, "Too early", destination_account_id=recent_bank),
        ):
            with self.subTest(entry=entry), self.assertRaises(ValueError):
                create_transaction(self.db, self.user, entry)

    def test_voided_expense_is_excluded_and_terminal(self):
        entry = create_transaction(self.db, self.user, self.expense())
        void_transaction(self.db, self.user, entry, 1)
        self.assertEqual(account_balance(self.db, self.user, self.cash, as_of=DAY), 0)
        self.assertEqual(monthly_cash_flow(self.db, self.user, MONTH), {"income": 0, "expense": 0})
        self.assertEqual(budget_summary(self.db, self.user, MONTH)["spent_minor"], 0)
        with self.assertRaises(TransactionConflict):
            update_transaction(self.db, self.user, entry, 2, self.expense())

    def test_audit_create_update_void_and_actor_snapshots(self):
        entry = create_transaction(self.db, self.user, self.expense())
        update_transaction(self.db, self.user, entry, 1, self.expense("12.34"))
        void_transaction(self.db, self.user, entry, 2)
        rows = audit_history(self.db, self.user, entry)
        self.assertEqual([(r["action"], r["revision"]) for r in rows],
                         [("CREATE", 1), ("UPDATE", 2), ("VOID", 3)])
        self.assertIsNone(rows[0]["previous_values"])
        for earlier, later in zip(rows, rows[1:]):
            self.assertEqual(json.loads(earlier["new_values"]), json.loads(later["previous_values"]))
        self.assertEqual(json.loads(rows[1]["new_values"])["amount_minor"], 1234)
        for row in rows:
            self.assertEqual((row["actor_kind"], row["actor_ref"]), ("local_profile", f"local:{self.user}"))
            snapshot = json.loads(row["new_values"])
            self.assertEqual(snapshot["updated_at"], row["changed_at"])
        self.assertEqual(json.loads(rows[2]["new_values"])["voided_at"], rows[2]["changed_at"])
        self.assertEqual(audit_history(self.db, self.other_user(), entry), [])

    def test_audit_failure_rolls_back_create_update_and_void(self):
        entry = create_transaction(self.db, self.user, self.expense())
        with closing(open_configured(self.path)) as admin:
            admin.execute("""CREATE TRIGGER test_reject_audit BEFORE INSERT ON transaction_audit_logs
                          BEGIN SELECT RAISE(ABORT, 'test audit failure'); END""")
        for operation in (
            lambda: create_transaction(self.db, self.user, self.expense()),
            lambda: update_transaction(self.db, self.user, entry, 1, self.expense("1")),
            lambda: void_transaction(self.db, self.user, entry, 1),
        ):
            with self.assertRaisesRegex(sqlite3.IntegrityError, "test audit failure"):
                operation()
            self.assertFalse(self.db.in_transaction)
        row = get_transaction(self.db, self.user, entry)
        self.assertEqual((row["amount_minor"], row["revision"], row["voided_at"]), (2025, 1, None))
        self.assertEqual(len(audit_history(self.db, self.user, entry)), 1)
        self.assertEqual(self.db.execute("SELECT count(*) FROM transactions").fetchone()[0], 1)

    def test_audit_is_append_only(self):
        entry = create_transaction(self.db, self.user, self.expense())
        for statement in (
            "UPDATE transaction_audit_logs SET actor_ref = 'forged'",
            "DELETE FROM transaction_audit_logs",
            "DELETE FROM transactions",
        ):
            with self.subTest(statement=statement), self.assertRaises(sqlite3.IntegrityError):
                self.db.execute(statement)
        with self.assertRaises(sqlite3.DatabaseError):
            self.db.execute("INSERT INTO transaction_audit_logs SELECT * FROM transaction_audit_logs")
        self.assertEqual(len(audit_history(self.db, self.user, entry)), 1)

    def test_normal_connection_cannot_change_guards_or_hard_delete_accounts(self):
        for statement in (
            "PRAGMA FOREIGN_KEYS = OFF",
            "PRAGMA RECURSIVE_TRIGGERS = OFF",
            "DROP TRIGGER transaction_audit_logs_prevent_delete",
            "CREATE TEMP TRIGGER transactions_audit_create AFTER INSERT ON users BEGIN SELECT 1; END",
            "DELETE FROM accounts WHERE user_id = 1",
        ):
            with self.subTest(statement=statement), self.assertRaises(sqlite3.DatabaseError):
                self.db.execute(statement)
        self.assertEqual(self.db.execute("PRAGMA foreign_keys").fetchone()[0], 1)
        self.assertEqual(self.db.execute("PRAGMA recursive_triggers").fetchone()[0], 1)

    def test_audit_actor_follows_each_user_on_a_reused_connection(self):
        first = self.add_income()
        other = self.other_user()
        account = create_account(self.db, other, name="Cash", kind="cash", opening_date=DAY)
        category = self.db.execute(
            "INSERT INTO categories(user_id,name,name_key,kind) VALUES (?,?,?,?)",
            (other, "Salary", "salary", "income"),
        ).lastrowid
        second = create_transaction(self.db, other, TransactionInput(
            "income", account, "10", DAY, "Salary", category_id=category,
        ))
        self.assertEqual(audit_history(self.db, self.user, first)[0]["actor_ref"], f"local:{self.user}")
        self.assertEqual(audit_history(self.db, other, second)[0]["actor_ref"], f"local:{other}")
        self.assertIsNone(get_transaction(self.db, self.user, second))

    def test_budget_actuals_and_new_month_reset(self):
        self.add_income()
        self.add_transfer()
        create_transaction(self.db, self.user, self.expense())
        voided = create_transaction(self.db, self.user, self.expense("10"))
        void_transaction(self.db, self.user, voided, 1)
        create_transaction(self.db, self.user, replace(self.expense("2"), transaction_date="2030-02-01"))
        create_budget(self.db, self.user, MONTH, limit="25")
        create_budget(self.db, self.user, MONTH, limit="15", category_id=self.groceries)
        self.assertEqual(budget_summary(self.db, self.user, MONTH),
                         {"limit_minor": 2500, "spent_minor": 2025, "remaining_minor": 475, "overage_minor": 0})
        self.assertEqual(budget_summary(self.db, self.user, MONTH, category_id=self.groceries),
                         {"limit_minor": 1500, "spent_minor": 2025, "remaining_minor": 0, "overage_minor": 525})
        self.assertEqual(budget_summary(self.db, self.user, "2030-02-01"),
                         {"limit_minor": None, "spent_minor": 200, "remaining_minor": None, "overage_minor": None})

    def test_duplicate_active_budgets_are_rejected_and_archived_scope_can_be_reused(self):
        for category in (None, self.groceries):
            budget = create_budget(self.db, self.user, MONTH, limit="25", category_id=category)
            with self.assertRaises(sqlite3.IntegrityError):
                create_budget(self.db, self.user, MONTH, limit="10", category_id=category)
            update_budget_limit(self.db, self.user, budget, limit="24")
            self.assertEqual(budget_summary(self.db, self.user, MONTH, category_id=category)["limit_minor"], 2400)
            archive_budget(self.db, self.user, budget)
            create_budget(self.db, self.user, MONTH, limit="10", category_id=category)

    def test_repeated_initialization_preserves_modified_and_archived_data(self):
        self.db.execute("UPDATE users SET display_name = ? WHERE id = ?", ("Renamed", self.user))
        self.db.execute("UPDATE accounts SET archived_at = CURRENT_TIMESTAMP WHERE id = ?", (self.bank,))
        self.add_income()
        self.assertFalse(initialize(self.path))
        self.assertEqual(self.db.execute("SELECT display_name FROM users").fetchone()[0], "Renamed")
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM accounts").fetchone()[0], 2)
        self.assertIsNotNone(self.db.execute("SELECT archived_at FROM accounts WHERE id = ?", (self.bank,)).fetchone()[0])
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM transaction_audit_logs").fetchone()[0], 1)

    def test_initialization_refuses_unknown_store_and_connect_does_not_create(self):
        foreign = self.path.with_name("foreign.sqlite3")
        with self.assertRaises(sqlite3.OperationalError), connect(foreign):
            pass
        self.assertFalse(foreign.exists())
        with closing(open_configured(foreign, create=True)) as db:
            db.execute("CREATE TABLE different (id INTEGER PRIMARY KEY)")
            db.execute("INSERT INTO different VALUES (1)")
        with self.assertRaises(RuntimeError):
            initialize(foreign)
        with closing(open_configured(foreign)) as db:
            self.assertEqual(db.execute("SELECT id FROM different").fetchone()[0], 1)

    def test_idempotency_compares_original_even_after_edit(self):
        initial = self.expense()
        entry = create_transaction(self.db, self.user, initial, idempotency_key="manual-1")
        update_transaction(self.db, self.user, entry, 1, self.expense("10"))
        self.assertEqual(create_transaction(self.db, self.user, initial, idempotency_key="manual-1"), entry)
        with self.assertRaises(TransactionConflict):
            create_transaction(self.db, self.user, self.expense("10"), idempotency_key="manual-1")
        self.assertEqual(len(audit_history(self.db, self.user, entry)), 2)

    def test_exact_paise_conversion_and_range(self):
        self.assertEqual(to_paise("123.45"), 12345)
        self.assertEqual(to_inr(12345), Decimal("123.45"))
        self.assertEqual(to_paise("-92233720368547758.08"), -2**63)
        self.assertEqual(to_paise("92233720368547758.07"), 2**63 - 1)
        for value in ("1.001", "NaN", "Infinity", "92233720368547758.08", 0.1, True):
            with self.subTest(value=value), self.assertRaises(ValueError):
                to_paise(value)
