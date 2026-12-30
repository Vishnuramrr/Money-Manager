"""Enhancements use disposable ledgers only; never the configured production store."""
from contextlib import closing
from datetime import date
from hashlib import sha256
from io import BytesIO
import importlib.util
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile, ZIP_DEFLATED

from httpx import AsyncClient, ASGITransport
from api.main import create_app
from core.errors import InvalidInput
from core.finance_service import FinanceService
from core.insights import budget_alert, financial_insights
from core.ledger_backup import create_backup, validate_backup
from database.initialize import initialize


class InsightsTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory()))
        self.path = self.directory / "ledger.sqlite3"
        initialize(self.path)
        self.service = FinanceService(self.path, today=lambda _: date(2090, 1, 20))
        self.account = self.service.list_accounts()[0]["id"]
        self.category = self.service.list_categories("expense")[0]["id"]

    def expense(self, amount="100.00", day="2090-01-15", description="Shopping", **extra):
        return self.service.create_expense(account_id=self.account, category_id=self.category,
            amount=amount, transaction_date=day, description=description, **extra)

    def report(self):
        return financial_insights(self.service, "2090-01-01")

    def test_months_year_boundary_exact_totals_and_partial_comparison(self):
        self.expense("100.01", "2089-12-20")
        self.expense("80.01")
        self.expense("999.00", "2090-01-25")
        report = self.report()
        self.assertEqual([row["month"] for row in report["series"]], ["2089-08-01", "2089-09-01", "2089-10-01", "2089-11-01", "2089-12-01", "2090-01-01"])
        self.assertEqual(report["change_minor"], -2000)
        self.assertEqual(report["change_percent"], "-20.0")
        self.assertEqual(report["series"][-1]["expense_minor"], 8001)
        self.assertTrue(report["series"][-1]["partial"])

    def test_selected_periods_keep_exact_totals_comparison_and_review_window(self):
        self.expense("100.01", "2089-12-20")
        self.expense("80.01")
        self.expense("11.00", "2089-07-15")
        self.expense("999.00", "2090-01-25")
        for periods in (1, 3, 6, 12):
            with self.subTest(periods=periods):
                report = financial_insights(self.service, "2090-01-01", periods=periods)
                self.assertEqual(len(report["series"]), periods)
                self.assertEqual(report["series"][-1]["month"], "2090-01-01")
                self.assertEqual(report["series"][-1]["expense_minor"], 8001)
                self.assertEqual(report["change_minor"], -2000)
                self.assertEqual(report["change_percent"], "-20.0")
                self.assertEqual(report["reviewed_expenses"], 2)
        self.assertEqual(financial_insights(self.service, "2090-01-01", periods=12)["series"][0]["month"], "2089-02-01")

    def test_period_validation_and_earliest_calendar_boundary(self):
        for periods in (0, 2, 13, -1, True, 6.0):
            with self.subTest(periods=periods), self.assertRaises(InvalidInput):
                financial_insights(self.service, "2090-01-01", periods=periods)
        report = financial_insights(self.service, "0001-01-01", periods=12)
        self.assertEqual(len(report["series"]), 1)
        self.assertIsNone(report["change_minor"])

    def test_daily_series_complete_exact_excludes_voids_and_future(self):
        self.expense("100.01", "2090-01-01")
        self.expense("20.02", "2090-01-01")
        income_category = self.service.list_categories("income")[0]["id"]
        self.service.create_income(account_id=self.account, category_id=income_category, amount="500.25", transaction_date="2090-01-03", description="Income")
        self.expense("50.00", "2089-12-31")
        gone = self.expense("777.00", "2090-01-02")
        self.service.void_transaction(gone, 1)
        self.expense("999.00", "2090-01-25")
        report = financial_insights(self.service, "2090-01-01", periods=1)
        daily = report["daily_series"]
        self.assertEqual(len(daily), 20)
        self.assertEqual(daily[0], {"date": "2090-01-01", "expense_minor": 12003, "income_minor": 0})
        self.assertEqual(daily[1]["expense_minor"], 0)
        self.assertEqual(daily[2]["income_minor"], 50025)
        self.assertEqual(sum(row["income_minor"] for row in daily), report["series"][0]["income_minor"])
        self.assertEqual(daily[-1]["date"], "2090-01-20")
        self.assertEqual(sum(row["expense_minor"] for row in daily), report["series"][0]["expense_minor"])
        full = self.report()
        self.assertEqual(sum(row["expense_minor"] for row in full["daily_series"]), sum(row["expense_minor"] for row in full["series"]))
        self.assertEqual(financial_insights(self.service, "2091-01-01", periods=1)["daily_series"], [])

    def test_zero_previous_month_has_no_infinite_percentage(self):
        self.expense()
        self.assertIsNone(self.report()["change_percent"])
        self.assertEqual(self.report()["change_minor"], 10000)

    def test_budget_threshold_exact_boundaries_and_zero_limits(self):
        for limit, spent, expected in [(100,79,"within"),(100,80,"warning"),(100,100,"warning"),(100,101,"over"),(0,0,"within"),(0,1,"over"),(None,100,"not_set")]:
            with self.subTest(limit=limit, spent=spent):
                self.assertEqual(budget_alert(limit, spent), expected)
        self.service.create_budget("2090-01-01", limit="125.00")
        self.service.create_budget("2090-01-01", category_id=self.category, limit="125.00")
        self.expense()
        self.assertEqual([row["status"] for row in self.report()["budget_alerts"]], ["warning", "warning"])

    def test_duplicate_checks_ignore_voids_future_and_different_accounts(self):
        a = self.expense(description="Monthly  shop")
        b = self.expense(description="monthly shop")
        gone = self.expense(description="monthly shop")
        self.service.void_transaction(gone, 1)
        self.expense(day="2090-01-25", description="monthly shop")
        flags = self.report()["expense_flags"]
        self.assertEqual(len(flags), 1)
        self.assertEqual(flags[0]["ids"], sorted([a,b]))
        self.assertEqual(self.report()["series"][-1]["expense_minor"], 20000)

    def test_unusual_expense_requires_earlier_same_category_history(self):
        self.expense("5000.00", description="Without history", day="2090-01-01")
        for day in range(2, 7):
            self.expense(day=f"2090-01-{day:02}", description=f"Earlier {day}")
        unusual = self.expense("5000.00", description="Large shop")
        flags = [row for row in self.report()["expense_flags"] if row["kind"] == "unusual_expense"]
        self.assertEqual([row["ids"] for row in flags], [[unusual]])

    def test_leap_month_and_invalid_month(self):
        self.service = FinanceService(self.path, today=lambda _: date(2088,2,29))
        report = financial_insights(self.service, "2088-02-01")
        self.assertEqual(report["series"][-1]["through"], "2088-02-29")
        self.assertFalse(report["series"][-1]["partial"])
        with self.assertRaises(InvalidInput):
            financial_insights(self.service, "2090-13-01")

    def test_insights_and_backup_leave_entire_database_unchanged(self):
        self.expense()
        before = sha256(self.path.read_bytes()).digest()
        self.report()
        data, manifest = validate_backup(create_backup(self.path), self.path)
        self.assertEqual(sha256(data).hexdigest(), manifest["ledger_sha256"])
        self.assertEqual(before, sha256(self.path.read_bytes()).digest())
        with closing(sqlite3.connect(":memory:")) as db:
            db.deserialize(data)
            self.assertEqual(db.execute("SELECT count(*) FROM transactions").fetchone()[0], 1)

    def test_backup_concurrency_is_rejected_and_lock_is_released_after_error(self):
        from core.errors import DatabaseContention
        from core.ledger_backup import _BACKUP_LOCK
        with _BACKUP_LOCK:
            with self.assertRaises(DatabaseContention): create_backup(self.path)
        with self.assertRaises(FileNotFoundError): create_backup(self.directory / "missing.sqlite3")
        validate_backup(create_backup(self.path), self.path)

    def test_large_integer_paise_stays_exact(self):
        self.expense("90071992547409.91")
        self.assertEqual(self.report()["series"][-1]["expense_minor"], 9007199254740991)

    def test_tampered_backup_rejected(self):
        archive = create_backup(self.path)
        with ZipFile(BytesIO(archive)) as source:
            output = BytesIO()
            with ZipFile(output,"w",ZIP_DEFLATED) as target:
                target.writestr("ledger.sqlite3", source.read("ledger.sqlite3"))
                manifest=json.loads(source.read("manifest.json")); manifest["ledger_sha256"]="0"*64
                target.writestr("manifest.json", json.dumps(manifest))
        with self.assertRaises(InvalidInput):
            validate_backup(output.getvalue())
        with self.assertRaises(InvalidInput):
            validate_backup(b"not a ZIP")

    def test_unexpected_zip_members_and_schema_mismatch_rejected(self):
        output=BytesIO()
        with ZipFile(output,"w") as archive:
            archive.writestr("../ledger.sqlite3",b"bad")
        with self.assertRaises(InvalidInput): validate_backup(output.getvalue())
        backup=create_backup(self.path)
        other=self.directory/"different.sqlite3"
        with closing(sqlite3.connect(other)) as db: db.execute("CREATE TABLE unexpected(id)")
        with self.assertRaises(InvalidInput): validate_backup(backup,other)

    def test_offline_restore_refuses_running_server_and_keeps_rollback(self):
        spec=importlib.util.spec_from_file_location("restore_ledger",Path(__file__).resolve().parents[1]/"scripts/restore-ledger.py")
        script=importlib.util.module_from_spec(spec); spec.loader.exec_module(script)
        backup=self.directory/"backup.zip"; backup.write_bytes(create_backup(self.path))
        with patch.object(script.socket,"create_connection"):
            with self.assertRaisesRegex(InvalidInput,"Stop the FastAPI"):
                script.restore(backup,self.path,self.directory)
        self.expense()
        rollback_root=Path(__file__).resolve().parents[1]/"backups"
        with TemporaryDirectory(dir=rollback_root) as rollback_dir, patch.object(script.socket,"create_connection",side_effect=ConnectionRefusedError):
            rollback,_=script.restore(backup,self.path,rollback_dir)
            validate_backup(rollback.read_bytes(),self.path)
            self.assertEqual(self.service.transaction_history()["items"],[])
            original,_=validate_backup(rollback.read_bytes())
            with closing(sqlite3.connect(":memory:")) as db:
                db.deserialize(original)
                self.assertEqual(db.execute("SELECT count(*) FROM transactions").fetchone()[0],1)


class InsightsAPITests(unittest.IsolatedAsyncioTestCase):
    async def test_contract_validation_backup_and_no_model_loading(self):
        with TemporaryDirectory() as directory:
            path=Path(directory)/"api.sqlite3"; initialize(path)
            service=FinanceService(path,today=lambda _:date(2090,1,20))
            account=service.list_accounts()[0]["id"]; category=service.list_categories("expense")[0]["id"]
            service.create_expense(account_id=account,category_id=category,amount="12.34",transaction_date="2090-01-01",description="Test")
            from unittest.mock import Mock
            embedding=Mock(); knowledge=Mock(); rag=Mock()
            app=create_app(service,embedding_runtime=embedding,knowledge_store=knowledge,rag_service=rag)
            async with AsyncClient(transport=ASGITransport(app=app),base_url="http://127.0.0.1") as client:
                response=await client.get("/api/insights",params={"month":"2090-01-01"})
                self.assertEqual(response.status_code,200,response.text)
                self.assertEqual(response.json()["series"][-1]["expense_minor"],"1234")
                self.assertEqual(response.json()["daily_series"][-20]["expense_minor"], "1234")
                self.assertEqual((await client.get("/api/insights",params={"month":"bad"})).status_code,422)
                response=await client.get("/api/data/backup")
                self.assertEqual(response.status_code,200,response.text)
                self.assertEqual(response.headers["cache-control"],"no-store")
                validate_backup(response.content,path)
            self.assertEqual(embedding.mock_calls,[]);self.assertEqual(knowledge.mock_calls,[]);self.assertEqual(rag.mock_calls,[])


    async def test_period_query_returns_requested_months_and_rejects_unsupported_values(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "periods.sqlite3"
            initialize(path)
            service = FinanceService(path, today=lambda _: date(2090, 1, 20))
            async with AsyncClient(transport=ASGITransport(app=create_app(service)), base_url="http://127.0.0.1") as client:
                for periods in (1, 3, 6, 12):
                    result = await client.get("/api/insights", params={"month": "2090-01-01", "months": periods})
                    self.assertEqual(result.status_code, 200, result.text)
                    self.assertEqual(len(result.json()["series"]), periods)
                    self.assertEqual(result.json()["series"][-1]["expense_minor"], "0")
                for periods in (0, 2, 13, "wrong"):
                    result = await client.get("/api/insights", params={"month": "2090-01-01", "months": periods})
                    self.assertEqual(result.status_code, 422)
