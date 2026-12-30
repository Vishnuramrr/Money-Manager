"""Run the HTTP contract against a fresh temporary SQLite file for each test."""

from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase

from httpx import ASGITransport, AsyncClient

from api.main import create_app
from core.finance_service import FinanceService
from database import accounts, budgets, transactions
from database.connection import connect
from database.initialize import initialize

MONTH = "2090-01-01"
DAY = "2090-01-15"


class FinanceAPITests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "api.sqlite3"
        initialize(self.path)
        self.service = FinanceService(self.path, today=lambda _: date(2090, 1, 31))
        self.bank, self.cash = [row["id"] for row in self.service.list_accounts()]
        self.income = self.service.list_categories("income")[0]["id"]
        self.expense = self.service.list_categories("expense")[0]["id"]
        self.client = AsyncClient(transport=ASGITransport(app=create_app(self.service), raise_app_exceptions=False),
                                  base_url="http://127.0.0.1/api/")
        self.addAsyncCleanup(self.client.aclose)

    def entry(self, **changes):
        return {"account_id": self.cash, "category_id": self.expense, "amount": "20.25",
                "transaction_date": DAY, "description": "Groceries", **changes}

    async def get(self, path, **params):
        response = await self.client.get(path, params=params)
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    async def post(self, path, body, expected=201, **kwargs):
        response = await self.client.post(path, json=body, **kwargs)
        self.assertEqual(response.status_code, expected, response.text)
        return response.json() if response.content else None

    async def test_dashboard_and_each_projection_match_ledger(self):
        await self.post("transactions/income", self.entry(account_id=self.bank, category_id=self.income, amount="100.50"))
        await self.post("transactions/expense", self.entry())
        await self.post("transactions/transfer", self.entry(account_id=self.bank, destination_account_id=self.cash,
                                                           category_id=None, amount="30.00"))
        voided = await self.post("transactions/expense", self.entry(amount="55.00"))
        await self.post(f'transactions/{voided["id"]}/void', {"revision": 1}, expected=204)
        await self.post("budgets", {"month": MONTH, "limit": "25.00"})
        await self.post("budgets", {"month": MONTH, "limit": "10.00", "category_id": self.expense})
        result = await self.get("dashboard", month=MONTH)
        self.assertEqual((result["total_balance_minor"], result["income_minor"], result["expense_minor"],
                          result["net_cash_flow_minor"]), ("8025", "10050", "2025", "8025"))
        self.assertEqual({a["name"]: a["balance_minor"] for a in result["account_balances"]},
                         {"Cash": "975", "Bank": "7050"})
        self.assertEqual(result["expense_breakdown"][0]["spent_minor"], "2025")
        self.assertEqual(result["overall_budget"]["remaining_minor"], "475")
        self.assertEqual(result["category_budgets"][0]["overage_minor"], "1025")
        projections = {
            "cash-flow": ("month_start", "income_minor", "expense_minor", "net_cash_flow_minor"),
            "balances": ("balance_as_of", "total_balance_minor", "account_balances"),
            "budget-status": ("overall_budget", "category_budgets"),
        }
        for path, keys in projections.items():
            self.assertEqual(await self.get("dashboard/" + path, month=MONTH), {key: result[key] for key in keys})
        self.assertEqual(await self.get("dashboard/categories", month=MONTH), result["expense_breakdown"])
        self.assertEqual(await self.get("dashboard/recent-transactions", month=MONTH, limit=2), result["recent_transactions"][:2])
        self.assertEqual(len(result["recent_transactions"]), 3)
        self.assertEqual((await self.get("dashboard", month="2090-02-01"))["expense_minor"], "0")

    async def test_accounts_and_exact_money(self):
        self.assertEqual({row["name"] for row in await self.get("accounts")}, {"Cash", "Bank"})
        created = await self.post("accounts", {"name": "Safe", "kind": "cash", "opening_date": MONTH,
                                              "opening_balance": "90071992547409.93"})
        path = f'accounts/{created["id"]}'
        self.assertEqual((await self.get(path))["opening_balance_minor"], "9007199254740993")
        self.assertEqual((await self.client.patch(path, json={"name": "Coin safe"})).status_code, 204)
        self.assertEqual((await self.get(path))["name"], "Coin safe")
        await self.post(path + "/archive", None, expected=204)
        self.assertEqual(len(await self.get("accounts")), 2)
        self.assertEqual(len(await self.get("accounts", include_archived="true")), 3)
        self.assertNotIn("user_id", await self.get(path))

    async def test_profile_and_categories(self):
        self.assertEqual((await self.get("profile"))["display_name"], "My Finance")
        self.assertEqual((await self.get("profile"))["currency_code"], "INR")
        for kind in ("income", "expense"):
            rows = await self.get("categories/" + kind)
            self.assertTrue(rows)
            self.assertEqual({row["kind"] for row in rows}, {kind})


    async def test_category_management_preserves_history_and_budget(self):
        created = await self.post("categories", {"kind": "expense", "name": "Pet care"})
        category = created["id"]
        path = f"categories/{category}"
        await self.post("categories", {"kind": "expense", "name": "pet CARE"}, expected=409)
        transaction = await self.post("transactions/expense", self.entry(category_id=category))
        await self.post("budgets", {"month": MONTH, "limit": "25", "category_id": category})
        renamed = await self.client.patch(path, json={"name": "Vet care"})
        self.assertEqual(renamed.status_code, 200, renamed.text)
        self.assertEqual(renamed.json()["id"], category)
        archived = await self.post(path + "/archive", None, expected=200)
        self.assertTrue(archived["archived_at"])
        self.assertNotIn(category, {row["id"] for row in await self.get("categories/expense")})
        self.assertIn(category, {row["id"] for row in await self.get("categories/expense", include_archived=True)})
        await self.post("transactions/expense", self.entry(category_id=category), expected=422)
        await self.post("budgets", {"month": "2090-02-01", "limit": "25", "category_id": category}, expected=422)
        history = await self.get("transactions", category_id=category)
        self.assertEqual([(item["id"], item["category_name"]) for item in history["items"]],
                         [(transaction["id"], "Vet care")])
        summary = await self.get("dashboard", month=MONTH)
        self.assertEqual(summary["category_budgets"][0]["spent_minor"], "2025")
        self.assertEqual(summary["expense_minor"], "2025")

    async def test_transaction_creation_update_void_and_audit(self):
        key = {"Idempotency-Key": "manual-test"}
        first = await self.post("transactions/expense", self.entry(), headers=key)
        self.assertEqual(await self.post("transactions/expense", self.entry(), headers=key), first)
        path = f'transactions/{first["id"]}'
        self.assertEqual((await self.get(path))["amount_minor"], "2025")
        edit = self.entry(amount="21.75", kind="expense", revision=1)
        self.assertEqual((await self.client.put(path, json=edit)).status_code, 204)
        stale = await self.client.put(path, json=edit)
        self.assertEqual((stale.status_code, stale.json()["error"]["code"]), (409, "stale_revision"))
        await self.post(path + "/void", {"revision": 2}, expected=204)
        self.assertEqual((await self.get(path))["revision"], 3)
        self.assertEqual((await self.get("transactions"))["items"], [])
        audit = self.service.transaction_audit_history(first["id"])
        self.assertEqual([row["action"] for row in audit], ["CREATE", "UPDATE", "VOID"])
        self.assertIn('"amount_minor":2025', audit[1]["previous_values"])

    async def test_filters_search_sort_cursor_and_transfer_destination(self):
        descriptions = ("Item 100% match", "Item 100x match", "Item 100% second")
        ids = [(await self.post("transactions/expense", self.entry(description=name)))["id"] for name in descriptions]
        query = {"search": "100%", "sort": "oldest", "start": DAY, "end": DAY, "kind": "expense",
                 "account_id": self.cash, "category_id": self.expense, "limit": 1}
        first = await self.get("transactions", **query)
        second = await self.get("transactions", **query, cursor=first["next_cursor"])
        self.assertEqual([first["items"][0]["id"], second["items"][0]["id"]], [ids[0], ids[2]])
        self.assertIsNone(second["next_cursor"])
        self.assertEqual((await self.get("transactions", limit=1))["items"][0]["id"], ids[2])
        transfer = await self.post("transactions/transfer", self.entry(account_id=self.cash, category_id=None,
                                                                      destination_account_id=self.bank, note="Rent share"))
        found = await self.get("transactions", account_id=self.bank, search="rent share")
        self.assertEqual([row["id"] for row in found["items"]], [transfer["id"]])

    async def test_budgets_create_update_archive_and_summarize(self):
        body = {"month": MONTH, "limit": "30.00", "category_id": self.expense}
        created = await self.post("budgets", body)
        self.assertEqual((await self.post("budgets", body, 409))["error"]["code"], "duplicate")
        path = f'budgets/{created["id"]}'
        self.assertEqual((await self.client.patch(path, json={"limit": "15.50"})).status_code, 204)
        await self.post("transactions/expense", self.entry())
        self.assertEqual(await self.get("budgets/summary", month=MONTH, category_id=self.expense),
                         {"limit_minor": "1550", "spent_minor": "2025", "remaining_minor": "0", "overage_minor": "475"})
        await self.post(path + "/archive", None, 204)
        self.assertEqual(await self.get("budgets", month=MONTH), [])
        self.assertEqual(len(await self.get("budgets", month=MONTH, include_archived="true")), 1)

    async def test_invalid_input_and_error_mapping(self):
        for entry in (self.entry(amount=20.25), self.entry(amount="20.251"), self.entry(amount="0"),
                      self.entry(transaction_date="2090-02-30"), self.entry(category_id=self.income),
                      self.entry(user_id=2), self.entry(account_id=999)):
            with self.subTest(entry=entry):
                error = await self.post("transactions/expense", entry, 422)
                self.assertIn("error", error)
        bad_cursor = await self.client.get("transactions", params={"cursor": "nope"})
        self.assertEqual(bad_cursor.status_code, 422)
        bad_month = await self.client.get("dashboard", params={"month": "2090-02-02"})
        self.assertEqual(bad_month.status_code, 422)
        error = await self.post("accounts", {"name": "Cash", "kind": "cash", "opening_date": MONTH}, 409)
        self.assertNotIn("UNIQUE", str(error))
        missing = await self.client.get("transactions/999")
        self.assertEqual(missing.status_code, 404)

    async def test_other_profile_cannot_be_read_written_or_selected(self):
        with connect(self.path) as db:
            other = db.execute("INSERT INTO users(display_name) VALUES ('Other user')").lastrowid
            account = accounts.create_account(db, other, name="Private", kind="cash", opening_date=MONTH)
            category = db.execute("INSERT INTO categories(user_id, name, name_key, kind) VALUES (?, 'Private', 'private', 'expense')",
                                  (other,)).lastrowid
            transaction = transactions.create_transaction(db, other, transactions.TransactionInput(
                "expense", account, "1", DAY, "Private", category_id=category))
            budget = budgets.create_budget(db, other, MONTH, limit="1")
        for path in (f"accounts/{account}", f"transactions/{transaction}", f"transactions?account_id={account}"):
            self.assertEqual((await self.client.get(path)).status_code, 404)
        self.assertEqual((await self.client.patch(f"budgets/{budget}", json={"limit": "999"})).status_code, 404)
        await self.post(f"transactions/{transaction}/void", {"revision": 1}, 404)
        await self.post("transactions/expense", self.entry(account_id=account, category_id=category), 422)
        self.assertEqual((await self.client.get("transactions", params={"user_id": other})).status_code, 422)
        self.assertEqual((await self.get("transactions"))["items"], [])
        self.assertEqual(await self.get("budgets", month=MONTH), [])

    async def test_cors_and_cross_site_write(self):
        for origin, expected in (("http://127.0.0.1:5173", 200), ("https://outside.example", 400)):
            preflight = await self.client.options("accounts", headers={"Origin": origin,
                                                                        "Access-Control-Request-Method": "POST"})
            self.assertEqual(preflight.status_code, expected)
        account = self.cash
        await self.post(f"accounts/{account}/archive", None, 403, headers={"Origin": "https://outside.example"})
        self.assertIsNone((await self.get(f"accounts/{account}"))["archived_at"])


    async def test_income_category_chart_reuses_actual_ledger_totals_and_preserves_expense_contract(self):
        self.service._today = lambda _: date(2090, 1, 20)
        other_income = next(row["id"] for row in self.service.list_categories("income") if row["id"] != self.income)
        self.service.create_income(**self.entry(category_id=self.income, amount="10.01"))
        self.service.create_income(**self.entry(category_id=other_income, amount="100.01"))
        voided = self.service.create_income(**self.entry(category_id=self.income, amount="777.00"))
        self.service.void_transaction(voided, 1)
        self.service.create_income(**self.entry(category_id=self.income, amount="500.00", transaction_date="2090-01-25"))
        self.service.create_expense(**self.entry())
        self.service.create_transfer(account_id=self.bank, destination_account_id=self.cash,
                                     amount="30.00", transaction_date=DAY, description="Transfer")
        rows = await self.get("dashboard/categories", month=MONTH, kind="income")
        self.assertEqual([(row["category_id"], row["spent_minor"]) for row in rows], [(other_income, "10001"), (self.income, "1001")])
        self.assertEqual(await self.get("dashboard/categories", month=MONTH),
                         await self.get("dashboard/categories", month=MONTH, kind="expense"))
        self.assertEqual((await self.get("dashboard/categories", month=MONTH))[0]["spent_minor"], "2025")
        self.assertEqual(await self.get("dashboard/categories", month="2090-02-01", kind="income"), [])
        for params in ({"month": MONTH, "kind": "transfer"}, {"month": "2090-13-01", "kind": "income"}):
            self.assertEqual((await self.client.get("dashboard/categories", params=params)).status_code, 422)
