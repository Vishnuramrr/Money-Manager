"""Exercise the service boundary against temporary SQLite stores."""

import json
import unittest
from contextlib import closing
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from core import errors
from core.finance_service import FinanceService
from database import accounts, budgets, transactions
from database.connection import connect, open_configured, write_transaction
from database.initialize import initialize
from database.seed import STARTER_CATEGORIES

MONTH = "2090-01-01"
DAY = "2090-01-15"


class FinanceServiceTests(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(TemporaryDirectory()))
        self.path = directory / "test.sqlite3"
        initialize(self.path)
        self.today = date(2090, 1, 31)
        self.service = FinanceService(self.path, today=lambda _: self.today)
        self.owner = self.service.active_profile()["id"]
        self.cash, self.bank = (next(row["id"] for row in self.service.list_accounts() if row["name"] == name)
                                for name in ("Cash", "Bank"))
        self.salary = self.category("income", "Salary")
        self.groceries = self.category("expense", "Groceries")
        self.utilities = self.category("expense", "Utilities")

    def category(self, kind, name):
        return next(row["id"] for row in self.service.list_categories(kind) if row["name"] == name)

    def expense(self, amount="20.25", **overrides):
        values = {"account_id": self.cash, "category_id": self.groceries, "amount": amount,
                  "transaction_date": DAY, "description": "Groceries"}
        values.update(overrides)
        return self.service.create_expense(**values)

    def income(self, amount="100.50"):
        return self.service.create_income(account_id=self.bank, category_id=self.salary, amount=amount,
                                          transaction_date=DAY, description="Salary")

    def transfer(self, amount="12.25"):
        return self.service.create_transfer(account_id=self.bank, destination_account_id=self.cash,
                                            amount=amount, transaction_date=DAY, description="Cash withdrawal")

    def test_default_profile_is_internal_and_does_not_fall_back(self):
        with connect(self.path) as db:
            db.execute("INSERT INTO users(display_name) VALUES (?)", ("My Finance",))
        self.assertEqual(self.service.active_profile()["id"], self.owner)
        with connect(self.path) as db:
            db.execute("UPDATE users SET archived_at = CURRENT_TIMESTAMP WHERE id = ?", (self.owner,))
        with self.assertRaises(errors.RecordNotFound):
            self.service.active_profile()

    def test_account_creation_listing_editing_and_archival(self):
        account = self.service.create_account(name="Savings", kind="bank", opening_date=MONTH, opening_balance="5.50")
        self.assertEqual(self.service.get_account(account)["opening_balance_minor"], 550)
        self.service.update_account(account, name="Reserve", opening_balance="7.25")
        self.assertEqual(self.service.get_account(account)["opening_balance_minor"], 725)
        self.assertIn("Reserve", [row["name"] for row in self.service.list_accounts()])
        self.service.archive_account(account)
        self.assertNotIn(account, [row["id"] for row in self.service.list_accounts()])
        self.assertIsNotNone(self.service.get_account(account)["archived_at"])
        self.assertIn(account, [row["id"] for row in self.service.list_accounts(include_archived=True)])

    def test_opening_details_are_locked_after_activity_in_either_transfer_account(self):
        row = self.transfer()
        self.service.void_transaction(row, 1)
        for account in (self.cash, self.bank):
            with self.subTest(account=account), self.assertRaises(errors.InvalidInput):
                self.service.update_account(account, opening_balance="1")
        self.service.update_account(self.bank, name="Bank renamed")
        self.assertEqual(self.service.get_account(self.bank)["name"], "Bank renamed")

    def test_starter_categories_by_kind(self):
        for kind, names in STARTER_CATEGORIES.items():
            self.assertEqual({row["name"] for row in self.service.list_categories(kind)}, set(names))
        self.assertEqual(self.service.get_category(self.salary)["kind"], "income")
        with self.assertRaises(errors.InvalidInput):
            self.expense(category_id=self.salary)

    def test_income_and_expense_services_use_integer_paise(self):
        income, expense = self.income(), self.expense()
        self.assertEqual(self.service.get_transaction(income)["amount_minor"], 10050)
        self.assertEqual(self.service.get_transaction(expense)["amount_minor"], 2025)

    def test_transfer_updates_both_balances_and_is_not_cash_flow(self):
        self.income()
        transfer = self.transfer()
        row = self.service.get_transaction(transfer)
        self.assertEqual((row["kind"], row["destination_account_id"]), ("transfer", self.cash))
        summary = self.service.dashboard_summary(MONTH)
        balances = {row["id"]: row["balance_minor"] for row in summary["account_balances"]}
        self.assertEqual(balances, {self.bank: 8825, self.cash: 1225})
        self.assertEqual((summary["income_minor"], summary["expense_minor"]), (10050, 0))

    def test_history_filters_dates_kind_account_category_and_void_state(self):
        income, expense, transfer = self.income(), self.expense(), self.transfer()
        voided = self.expense("1", transaction_date="2090-01-16")
        self.service.void_transaction(voided, 1)

        def ids(**filters):
            return [row["id"] for row in self.service.transaction_history(**filters)["items"]]

        self.assertEqual(ids(start=DAY, end=DAY, kind="expense", category_id=self.groceries), [expense])
        self.assertEqual(ids(account_id=self.cash), [transfer, expense])
        self.assertEqual(ids(account_id=self.bank), [transfer, income])
        self.assertEqual(ids(void_status="voided"), [voided])
        self.assertEqual(ids(void_status="all"), [voided, transfer, expense, income])

    def test_history_uses_stable_keyset_pagination(self):
        earlier = self.expense(transaction_date="2090-01-14")
        same_day = [self.expense(str(i)) for i in range(1, 5)]
        first = self.service.transaction_history(limit=2)
        self.assertEqual([item["id"] for item in first["items"]], same_day[-2:][::-1])
        self.expense("6", transaction_date="2090-01-16")
        second = self.service.transaction_history(limit=2, after=first["next_cursor"])
        self.assertEqual([item["id"] for item in second["items"]], same_day[:2][::-1])
        third = self.service.transaction_history(limit=2, after=second["next_cursor"])
        self.assertEqual([item["id"] for item in third["items"]], [earlier])
        self.assertIsNone(third["next_cursor"])

    def test_update_void_and_audit_preserve_prior_versions(self):
        entry = self.expense()
        entry_input = {"kind": "expense", "account_id": self.cash, "category_id": self.groceries,
                       "amount": "10", "transaction_date": DAY, "description": "Corrected"}
        self.service.update_transaction(entry, 1, **entry_input)
        with self.assertRaises(errors.StaleRevision):
            self.service.void_transaction(entry, 1)
        self.service.void_transaction(entry, 2)
        audit = self.service.transaction_audit_history(entry)
        self.assertEqual([row["action"] for row in audit], ["CREATE", "UPDATE", "VOID"])
        self.assertEqual(json.loads(audit[1]["previous_values"])["amount_minor"], 2025)
        self.assertEqual(json.loads(audit[2]["new_values"])["amount_minor"], 1000)
        self.assertEqual({row["actor_ref"] for row in audit}, {f"local:{self.owner}"})
        self.assertEqual(self.service.dashboard_summary(MONTH)["expense_minor"], 0)

    def test_budget_lifecycle_and_actuals(self):
        self.expense()
        overall = self.service.create_budget(MONTH, limit="25")
        category = self.service.create_budget(MONTH, limit="15", category_id=self.groceries)
        self.assertEqual([row["id"] for row in self.service.list_budgets(MONTH)], [overall, category])
        self.service.update_budget_limit(overall, limit="30")
        self.assertEqual(self.service.budget_summary(MONTH)["remaining_minor"], 975)
        self.assertEqual(self.service.budget_summary(MONTH, category_id=self.groceries)["overage_minor"], 525)
        self.assertIsNone(self.service.budget_summary("2090-02-01")["limit_minor"])
        self.service.archive_budget(overall)
        self.assertIsNone(self.service.budget_summary(MONTH)["limit_minor"])
        self.assertEqual(len(self.service.list_budgets(MONTH, include_archived=True)), 2)

    def test_scheduled_entries_count_starting_on_their_local_date(self):
        self.today = date(2090, 1, 15)
        self.income()
        self.expense("10")
        scheduled = self.expense("20", transaction_date="2090-01-16")
        later = self.expense("30", transaction_date="2090-02-01")
        self.service.create_income(account_id=self.bank, category_id=self.salary, amount="50",
                                   transaction_date="2090-01-16", description="Scheduled salary")
        self.service.create_transfer(account_id=self.bank, destination_account_id=self.cash,
                                     amount="7", transaction_date="2090-01-16", description="Scheduled transfer")
        self.service.create_budget(MONTH, limit="100")
        self.service.create_budget(MONTH, limit="50", category_id=self.groceries)
        self.service.create_budget("2090-02-01", limit="100")

        dashboard = self.service.dashboard_summary(MONTH)
        self.assertEqual(dashboard["balance_as_of"], DAY)
        self.assertEqual(dashboard["total_balance_minor"], 9050)
        self.assertEqual(dashboard["overall_budget"]["spent_minor"], 1000)
        self.assertEqual(dashboard["category_budgets"][0]["spent_minor"], 1000)
        self.assertEqual(self.service.budget_summary(MONTH)["spent_minor"], 1000)
        self.assertEqual(self.service.budget_summary(MONTH, category_id=self.groceries)["spent_minor"], 1000)
        self.assertEqual(self.service.budget_summary("2090-02-01")["spent_minor"], 0)
        self.assertEqual(self.service.dashboard_summary("2090-02-01")["total_balance_minor"], 9050)
        self.assertEqual(self.service.range_activity(MONTH, "2090-02-01")["transaction_total_minor"], 11050)
        self.assertEqual(self.service.range_activity("2090-01-16", "2090-01-31")["transaction_total_minor"], 0)
        self.assertIn(scheduled, [row["id"] for row in dashboard["recent_transactions"]])
        self.assertIn(later, [row["id"] for row in self.service.transaction_history()["items"]])

        self.today = date(2090, 1, 16)
        actual = self.service.range_activity(MONTH, "2090-02-01")
        self.assertEqual((actual["income_minor"], actual["expense_minor"], actual["transfer_minor"]),
                         (15050, 3000, 700))
        self.assertEqual(self.service.budget_summary(MONTH)["spent_minor"], 3000)
        accounts = {row["name"]: row["balance_minor"] for row in self.service.balances_as_of("2090-01-31")}
        self.assertEqual(accounts, {"Bank": 14350, "Cash": -2300})

        self.today = date(2090, 2, 1)
        self.assertEqual(self.service.budget_summary("2090-02-01")["spent_minor"], 3000)

    def test_dashboard_combines_month_end_balances_and_only_requested_month_activity(self):
        self.expense("2", transaction_date="2089-12-31")
        self.income()
        expense = self.expense()
        utilities = self.expense("5", category_id=self.utilities)
        transfer = self.transfer()
        voided = self.expense("30")
        self.service.void_transaction(voided, 1)
        self.expense("7", transaction_date="2090-02-01")
        self.service.create_budget(MONTH, limit="30")
        self.service.create_budget(MONTH, limit="15", category_id=self.groceries)
        self.service.archive_account(self.cash)
        result = self.service.dashboard_summary(MONTH, recent_limit=3)
        self.assertEqual(result["balance_as_of"], "2090-01-31")
        self.assertEqual((result["income_minor"], result["expense_minor"], result["net_cash_flow_minor"]),
                         (10050, 2525, 7525))
        self.assertEqual(result["total_balance_minor"], 7325)
        self.assertEqual({row["id"]: row["balance_minor"] for row in result["account_balances"]},
                         {self.bank: 8825, self.cash: -1500})
        self.assertEqual([row["spent_minor"] for row in result["expense_breakdown"]], [2025, 500])
        self.assertEqual([row["id"] for row in result["recent_transactions"]], [transfer, utilities, expense])
        self.assertEqual(result["overall_budget"]["remaining_minor"], 475)
        self.assertEqual(result["category_budgets"][0]["overage_minor"], 525)

    def test_cross_user_access_is_denied_without_leaking_other_records(self):
        with connect(self.path) as db:
            other = db.execute("INSERT INTO users(display_name) VALUES (?)", ("Second user",)).lastrowid
            account = accounts.create_account(db, other, name="Other account", kind="cash", opening_date=MONTH)
            category = db.execute(
                "INSERT INTO categories(user_id,name,name_key,kind) VALUES (?,?,?,?)",
                (other, "Other food", "other food", "expense"),
            ).lastrowid
            transaction = transactions.create_transaction(db, other, transactions.TransactionInput(
                "expense", account, "70", DAY, "Private transaction", category_id=category,
            ))
            budget = budgets.create_budget(db, other, MONTH, limit="90")
        for lookup, identifier in ((self.service.get_account, account), (self.service.get_category, category),
                                   (self.service.get_transaction, transaction),
                                   (self.service.transaction_audit_history, transaction)):
            with self.subTest(lookup=lookup), self.assertRaises(errors.RecordNotFound):
                lookup(identifier)
        for operation in (
            lambda: self.service.archive_account(account),
            lambda: self.service.void_transaction(transaction, 1),
            lambda: self.service.update_budget_limit(budget, limit="5"),
            lambda: self.service.transaction_history(account_id=account),
            lambda: self.service.create_budget(MONTH, limit="10", category_id=category),
        ):
            with self.subTest(operation=operation), self.assertRaises(errors.OwnershipViolation):
                operation()
        with self.assertRaises(errors.InvalidAccountReference):
            self.expense(account_id=account)
        with self.assertRaises(errors.InvalidInput):
            self.expense(user_id=other)
        self.assertEqual(self.service.dashboard_summary(MONTH)["expense_minor"], 0)

    def test_invalid_input_and_duplicates_get_consistent_errors(self):
        for call in (lambda: self.expense("0"), lambda: self.expense("1.001"),
                     lambda: self.expense(transaction_date="2090-02-30"),
                     lambda: self.service.transaction_history(limit=0),
                     lambda: self.service.transaction_history(after=("invalid date", 1)),
                     lambda: self.service.get_account(True)):
            with self.subTest(call=call), self.assertRaises(errors.InvalidInput):
                call()
        with self.assertRaises(errors.DuplicateRecord):
            self.service.create_account(name=" CASH ", kind="cash", opening_date=MONTH)
        self.service.create_budget(MONTH, limit="30")
        with self.assertRaises(errors.DuplicateRecord):
            self.service.create_budget(MONTH, limit="10")
        first = self.expense(idempotency_key="manual-1")
        self.assertEqual(self.expense(idempotency_key="manual-1"), first)
        with self.assertRaises(errors.DuplicateRecord):
            self.expense("50", idempotency_key="manual-1")

    def test_audit_failure_is_mapped_without_sql_details_and_rolls_back(self):
        with closing(open_configured(self.path)) as db:
            db.execute("""CREATE TRIGGER fail_backend_audit BEFORE INSERT ON transaction_audit_logs
                          BEGIN SELECT RAISE(ABORT, 'private test failure'); END""")
        with self.assertRaises(errors.DatabaseIntegrityError) as caught:
            self.expense()
        self.assertNotIn("private test failure", str(caught.exception))
        self.assertEqual(self.service.transaction_history()["items"], [])

    def test_contention_is_translated_and_database_is_not_created_implicitly(self):
        missing = self.path.with_name("missing.sqlite3")
        with self.assertRaises(errors.DatabaseUnavailable):
            FinanceService(missing).active_profile()
        self.assertFalse(missing.exists())
        with connect(self.path) as db, write_transaction(db):
            with self.assertRaises(errors.DatabaseContention):
                self.expense()
        self.assertEqual(self.service.transaction_history()["items"], [])
