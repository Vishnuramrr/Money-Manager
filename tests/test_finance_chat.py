"""Exercise bounded chat reporting through the existing scoped ledger service."""

from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from core.ai_finance import ledger_answer
from core.finance_chat_query import classify, date_window, reporting_months
from core.finance_service import FinanceService
from database.initialize import initialize

TODAY = date(2090, 1, 20)


class ClassificationTests(TestCase):
    def test_requested_financial_questions_route_to_correct_reports(self):
        examples = {
            "What is my total income this month?": ("summary", "income"),
            "How much did I spend this month?": ("summary", "expenses"),
            "What is my net savings?": ("summary", "savings"),
            "Which category has the highest expenses?": ("top_category", "expenses"),
            "Compare my income with last month.": ("comparison", "income"),
            "What are my biggest expenses?": ("largest", "expenses"),
            "How much did I spend on food?": ("category", "expenses"),
            "What did I spend the most on?": ("top_category", "expenses"),
        }
        for question, (kind, metric) in examples.items():
            with self.subTest(question=question):
                query = classify(question)
                self.assertEqual((query.kind, query.metrics), (kind, (metric,)))

    def test_general_advice_questions_go_to_knowledge(self):
        for question in (
            "Explain how to create an emergency fund.",
            "What is the difference between assets and liabilities?",
            "How can I reduce unnecessary expenses?",
            "What is the capital of Jupiter?",
        ):
            with self.subTest(question=question):
                self.assertIsNone(classify(question))

    def test_month_pairs_current_comparison_and_context(self):
        query = classify("Compare my income between December 2089 and January 2090")
        self.assertEqual(reporting_months(query, TODAY), (date(2089, 12, 1), date(2090, 1, 1)))
        query = classify("How much was my income compared to last month?")
        self.assertEqual(reporting_months(query, TODAY), (date(2090, 1, 1), date(2089, 12, 1)))
        query = classify("Compare my spending for this month with last month")
        self.assertEqual(reporting_months(query, TODAY), (date(2090, 1, 1), date(2089, 12, 1)))
        query = classify("And last month?", "How much did I spend on food this month?")
        self.assertEqual(query.category, "food")
        self.assertEqual(reporting_months(query, TODAY), (date(2089, 12, 1),))
        query = classify("What is the difference between my income and expenses?")
        self.assertEqual((query.kind, query.metrics), ("summary", ("income", "expenses", "cash_flow")))


    def test_date_windows_use_inclusive_calendar_dates(self):
        sunday = date(2090, 1, 1)
        for question, dates in (
            ("today", (sunday, sunday)),
            ("yesterday", (date(2089, 12, 31),) * 2),
            ("this week", (date(2089, 12, 26), sunday)),
            ("last week", (date(2089, 12, 19), date(2089, 12, 25))),
            ("last 2 days", (date(2089, 12, 31), sunday)),
            ("month-to-date", (sunday, sunday)),
            ("from 2092-02-29 to 2092-03-01", (date(2092, 2, 29), date(2092, 3, 1))),
        ):
            with self.subTest(question=question):
                self.assertEqual(date_window(question, sunday), dates)
        for invalid in (
            "2090-02-29", "since 2090-01-01", "last 0 days", "past 367 days",
            "from 2090-01-06 to 2090-01-02", "from 2090-01-01 to 2091-01-02",
            "today and December 2089",
        ):
            with self.subTest(invalid=invalid):
                self.assertEqual(date_window(invalid, sunday), ())


class FinanceChatTests(TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "finance.sqlite3"
        initialize(self.path)
        self.today = TODAY
        self.service = FinanceService(self.path, today=lambda _: self.today)
        accounts = self.service.list_accounts()
        self.cash = accounts[1]["id"]
        self.bank = accounts[0]["id"]
        self.categories = {row["name"]: row["id"]
                           for kind in ("income", "expense") for row in self.service.list_categories(kind)}
        self.make("income", "Salary", "2200.10", "2090-01-02", "Payday")
        self.make("income", "Salary", "2000.00", "2089-12-02", "Earlier payday")
        self.make("expense", "Groceries", "40.25", "2090-01-03", "Market")
        self.make("expense", "Dining", "12.75", "2090-01-04", "Lunch")
        self.make("expense", "Housing", "300.50", "2090-01-05", "Rent")
        self.make("expense", "Groceries", "10", "2089-12-05", "Earlier market")
        self.service.create_transfer(account_id=self.cash, destination_account_id=self.bank, amount="1300",
                                     transaction_date="2090-01-06", description="Account transfer")
        voided = self.make("expense", "Groceries", "999", "2090-01-06", "Voided expense")
        self.service.void_transaction(voided, 1)

    def make(self, kind, category, amount, day, description):
        create = self.service.create_income if kind == "income" else self.service.create_expense
        return create(account_id=self.cash, category_id=self.categories[category], amount=amount,
                      transaction_date=day, description=description, note="Private note")

    def chat(self, question, *, history=""):
        return ledger_answer(question, self.service, today=self.today, previous_question=history)

    def facts(self, question):
        return self.chat(question)["metadata"]["ledger_facts"]

    def test_transaction_totals_accept_noisy_questions_and_count_transfers_once(self):
        for question in (
            "What is this month's total transaction amount?",
            "What was this? Ensembles this month to overall transaction amount.",
            "What is the total transation amount this month?",
        ):
            with self.subTest(question=question):
                answer = self.chat(question)
                self.assertEqual(answer["status"], "ok")
                self.assertEqual(answer["metadata"]["ledger_facts"][0]["amount_minor"], "385360")
                self.assertIn("Each transfer is counted once.", answer["answer"])
        follow_up = self.chat("And last month?", history="Total transaction amount this month")
        self.assertEqual(follow_up["metadata"]["ledger_facts"][0]["amount_minor"], "201000")
        self.assertIsNone(classify("What is a total transaction amount?"))

    def test_short_monthly_transaction_and_bill_requests(self):
        for question, amount, label in (
            ("December month transaction", "201000", "Total transaction amount"),
            ("December month bill", "1000", "Expenses"),
            ("December 2089 transactions.", "201000", "Total transaction amount"),
        ):
            with self.subTest(question=question):
                report = self.chat(question)
                self.assertEqual(report["status"], "ok")
                self.assertEqual(report["metadata"]["reporting_month"], "2089-12-01")
                self.assertEqual(report["metadata"]["ledger_facts"][0], {"label": label, "amount_minor": amount})
        self.assertEqual(self.chat("December month bill in numbers only.")["answer"], "10.00")
        self.assertIsNone(classify("Explain how to pay a bill online."))

    def test_transaction_totals_show_components_for_months_ranges_and_comparisons(self):
        january = [
            ("Total transaction amount", "385360"),
            ("Income", "220010"),
            ("Expenses", "35350"),
            ("Internal transfers", "130000"),
        ]
        december = [
            ("Total transaction amount", "201000"),
            ("Income", "200000"),
            ("Expenses", "1000"),
            ("Internal transfers", "0"),
        ]

        for question, expected in (
            ("January 2090 month transaction", january),
            ("Total transaction amount from 2090-01-02 to 2090-01-06", january),
            ("December month transaction", december),
        ):
            with self.subTest(question=question):
                response = self.chat(question)
                self.assertEqual(response["status"], "ok")
                facts = response["metadata"]["ledger_facts"]
                self.assertEqual([(fact["label"], fact["amount_minor"]) for fact in facts], expected)
        self.assertIn("Expenses: INR 353.50", self.chat("January 2090 month transaction")["answer"])

        comparison = self.facts("Compare my total transaction amount this month with last month")
        for month, expected in (("2090-01-01", january), ("2089-12-01", december)):
            facts = [fact for fact in comparison if fact.get("reporting_month") == month]
            self.assertEqual([(fact["label"], fact["amount_minor"]) for fact in facts], expected)
        self.assertEqual(comparison[-1]["amount_minor"], "184360")

        numbers_only = self.chat("January 2090 month transaction in numbers only")
        self.assertEqual(numbers_only["answer"], "3,853.60")
        self.assertTrue(numbers_only["metadata"]["numbers_only"])

    def test_ai_chat_excludes_scheduled_entries_until_their_date(self):
        self.make("expense", "Groceries", "20", "2090-01-20", "Today's groceries")
        self.make("expense", "Groceries", "9999", "2090-01-21", "Scheduled groceries")
        self.make("expense", "Dining", "80", "2090-02-01", "Scheduled dinner")
        self.service.create_budget("2090-01-01", limit="500")

        for question, amounts in (
            ("January 2090 transactions", ["387360", "220010", "37350", "130000"]),
            ("How much did I spend between 2090-01-20 and 2090-02-01?", ["2000"]),
            ("How much did I spend on groceries this month?", ["6025"]),
            ("How much is left in my overall budget this month?", ["50000", "37350", "12650", "0"]),
            ("February 2090 transactions", ["0", "0", "0", "0"]),
        ):
            with self.subTest(question=question):
                self.assertEqual([fact["amount_minor"] for fact in self.facts(question)], amounts)
        ranked = self.facts("What are my biggest expenses this month?")
        self.assertNotIn("Scheduled groceries", [fact["label"] for fact in ranked])
        self.assertIn("Today's groceries", [fact["label"] for fact in ranked])
        balance = self.chat("What was my balance on 2090-01-25?")
        self.assertEqual(balance["metadata"]["balance_as_of"], TODAY.isoformat())
        self.assertEqual(balance["metadata"]["ledger_facts"][0]["amount_minor"], "381660")

        self.today = date(2090, 1, 21)
        self.assertEqual(self.facts("How much did I spend this month?")[0]["amount_minor"], "1037250")

    def test_month_typos_preserve_ledger_totals_and_reporting_period(self):
        examples = (
            ("December monht transaction", "2089-12-01", "201000"),
            ("DECEMBER MOTNH TRANSACTIONS?", "2089-12-01", "201000"),
            ("December monht transation", "2089-12-01", "201000"),
            ("This monht transaction", "2090-01-01", "385360"),
            ("December 2089 monht transaction", "2089-12-01", "201000"),
        )
        for question, month, amount in examples:
            with self.subTest(question=question):
                answer = self.chat(question)
                self.assertEqual(answer["status"], "ok")
                self.assertEqual(answer["metadata"]["answer_kind"], "ledger")
                self.assertEqual(answer["metadata"]["reporting_month"], month)
                self.assertEqual(answer["metadata"]["ledger_facts"][0]["amount_minor"], amount)
        self.assertEqual(self.chat("December monht transaction in numbers only.")["answer"], "2,010.00")
        self.assertIsNone(classify("Explain how to track spending each monht."))

    def test_named_month_transaction_amount_in_numbers_only(self):
        response = self.chat("Give me that December month transaction amount in numbers only.")
        self.assertEqual(response["status"], "ok")
        self.assertEqual(response["answer"], "2,010.00")
        self.assertEqual(response["metadata"]["reporting_month"], "2089-12-01")
        self.assertTrue(response["metadata"]["numbers_only"])
        follow_up = self.chat("And the December month transaction amount in numbers only?",
                              history="Show my transaction total this month.")
        self.assertEqual(follow_up["answer"], "2,010.00")
        explicit = self.chat("Give me the transaction amount in December 2089.")
        self.assertEqual(explicit["metadata"]["ledger_facts"][0]["amount_minor"], "201000")
        may = self.chat("May I get my total transaction amount this month?")
        self.assertEqual(may["metadata"]["reporting_month"], "2090-01-01")

    def test_income_expenses_and_savings_use_exact_ledger_totals(self):
        before = self.path.read_bytes()
        for question, expected in (("What is my total income this month?", "220010"),
                                   ("How much did I spend this month?", "35350"),
                                   ("What is my net savings?", "184660")):
            with self.subTest(question=question):
                result = self.chat(question)
                self.assertEqual(result["metadata"]["ledger_facts"][0]["amount_minor"], expected)
                self.assertEqual(result["metadata"]["reporting_month"], "2090-01-01")
                self.assertEqual(result["sources"], [])
        self.assertIn("income minus recorded expenses", self.chat("What is my net savings?")["answer"])
        self.assertEqual(self.path.read_bytes(), before)

    def test_categories_and_food_group_are_exact(self):
        top = self.facts("Which category has the highest expenses?")
        self.assertEqual(top, [{"label": "Housing", "amount_minor": "30050"}])
        food = self.facts("How much did I spend on food?")
        self.assertEqual(food, [{"label": "Food (Dining, Groceries)", "amount_minor": "5300"}])
        categories = self.facts("Show spending by category")
        self.assertEqual([row["label"] for row in categories], ["Housing", "Groceries", "Dining"])
        previous = self.chat("and last month?", history="How much did I spend on food?")
        self.assertEqual(previous["metadata"]["ledger_facts"][0]["amount_minor"], "1000")

    def test_top_expenses_exclude_voids_transfers_and_private_notes(self):
        response = self.chat("Show my top 2 expenses this month")
        items = response["metadata"]["ledger_facts"]
        self.assertEqual([item["label"] for item in items], ["Rent", "Market"])
        self.assertEqual(items[0]["transaction_date"], "2090-01-05")
        self.assertNotIn("Private note", response["answer"])
        self.assertNotIn("Voided expense", response["answer"])

    def test_comparison_and_completed_month_trend(self):
        result = self.chat("Compare my income with last month")
        self.assertEqual(result["metadata"]["reporting_months"], ["2090-01-01", "2089-12-01"])
        self.assertEqual([item["amount_minor"] for item in result["metadata"]["ledger_facts"]],
                         ["220010", "200000", "20010"])
        trend = self.chat("Show spending trends over the last 3 months")
        self.assertEqual(trend["metadata"]["reporting_months"], ["2089-10-01", "2089-11-01", "2089-12-01"])
        self.assertIn("No recorded income or spending", trend["answer"])

    def test_relative_follow_ups_preserve_the_previous_report_period(self):
        today = date(2026, 12, 11)
        history = "What is my total income in January 2090?"
        for question in ("And last month?", "Previous month?", "What about the month before?"):
            with self.subTest(question=question):
                report = ledger_answer(question, self.service, today=today, previous_question=history)
                self.assertEqual(report["metadata"]["reporting_month"], "2089-12-01")
                self.assertEqual(report["metadata"]["ledger_facts"][0]["amount_minor"], "200000")
        actual = ledger_answer("What is my total income last month?", self.service, today=today)
        self.assertEqual(actual["metadata"]["reporting_month"], "2026-11-01")
        actual = ledger_answer("And this month?", self.service, today=today, previous_question=history,
                               previous_month=date(2090, 1, 1))
        self.assertEqual(actual["metadata"]["reporting_month"], "2026-12-01")
        report = ledger_answer("And last month?", self.service, today=today,
                               previous_question="Compare my income between December 2089 and January 2090")
        self.assertEqual(report["status"], "clarification_required")

    def test_ranges_transfers_and_income_categories_use_exact_scoped_activity(self):
        before = self.path.read_bytes()
        for question, amount in (
            ("How much did I spend from 2090-01-03 to 2090-01-04?", "5300"),
            ("How much did I spend between 2089-12-05 and 2090-01-03?", "5025"),
            ("How much did I earn on 2090-01-02?", "220010"),
            ("How much did I earn this month so far?", "220010"),
            ("How much salary did I earn this month?", "220010"),
            ("How much did I transfer this month?", "130000"),
            ("How much did I transfer on 2090-01-06?", "130000"),
            ("How much did I spend on 2090-01-06?", "0"),
        ):
            with self.subTest(question=question):
                self.assertEqual(self.facts(question)[0]["amount_minor"], amount)
        self.assertEqual(self.path.read_bytes(), before)

    def test_daily_balance_and_monthly_category_budget(self):
        self.service.create_budget("2090-01-01", limit="100.00", category_id=self.categories["Groceries"])
        self.service.create_budget("2090-01-01", limit="1000.00")
        wallet = self.service.create_account(name="Travel Fund", kind="other", opening_date="2090-01-05",
                                             opening_balance="15.50")
        self.assertTrue(wallet)
        balance = self.chat("What was the balance of Travel Fund account on 2090-01-05?")
        self.assertEqual(balance["metadata"]["balance_as_of"], "2090-01-05")
        self.assertEqual(balance["metadata"]["ledger_facts"][0]["amount_minor"], "1550")
        other = self.chat("What about Bank?", history=balance["metadata"]["ledger_question"])
        self.assertEqual(other["metadata"]["ledger_facts"][0]["label"], "Bank balance")
        self.assertEqual(other["metadata"]["balance_as_of"], "2090-01-05")
        self.assertEqual(self.chat("What was the balance of Travel Fund account on 2090-01-04?")["status"],
                         "clarification_required")
        grocery = self.facts("How much is left in my grocery budget this month?")
        self.assertEqual([entry["amount_minor"] for entry in grocery], ["10000", "4025", "5975", "0"])
        overall = self.facts("What is left in my overall budget this month?")
        self.assertEqual([entry["amount_minor"] for entry in overall], ["100000", "35350", "64650", "0"])
        for question in ("What is left in my groceries budget last week?",
                         "What is left in my unknown budget this month?",
                         "Transfer INR 10 from Cash to Bank?",
                         "How much did I transfer from Cash to Bank last month?",
                         "How many transfers did I make last month?",
                         "Predict my expenses next month?"):
            self.assertEqual(self.chat(question)["status"], "clarification_required", question)

    def test_follow_up_can_change_category_or_metric_and_keep_the_period(self):
        previous = "How much did I spend from 2090-01-03 to 2090-01-04?"
        first = self.chat(previous)
        focused = self.chat("What about groceries?", history=first["metadata"]["ledger_question"])
        self.assertEqual(focused["metadata"]["ledger_facts"][0]["amount_minor"], "4025")
        self.assertIn("2090-01-03 through 2090-01-04", focused["answer"])
        mixed = self.chat("And expenses last month?", history="How much did I earn in January 2090?")
        self.assertEqual(mixed["metadata"]["ledger_facts"][0]["amount_minor"], "1000")
        narrowed = self.chat("And income?", history="What did I spend in December 2089?")
        self.assertEqual(narrowed["metadata"]["ledger_facts"][0]["amount_minor"], "200000")
        self.assertEqual(narrowed["metadata"]["reporting_month"], "2089-12-01")

    def test_common_month_questions_resolve_to_latest_month_and_exact_ledger(self):
        for question, expected in (
            ("What is my income in December?", "200000"),
            ("How much did I spend in December?", "1000"),
            ("December expenses", "1000"),
            ("December income", "200000"),
            ("How much did I spend on groceries in December?", "1000"),
        ):
            with self.subTest(question=question):
                report = self.chat(question)
                self.assertEqual(report["status"], "ok")
                self.assertEqual(report["metadata"]["reporting_month"], "2089-12-01")
                self.assertEqual(report["metadata"]["ledger_facts"][0]["amount_minor"], expected)
        self.service.create_budget("2090-01-01", limit="100")
        report = self.chat("Why am I over budget?")
        self.assertEqual(report["metadata"]["answer_kind"], "ledger")
        self.assertIn("INR 253.50", report["answer"])
        self.assertIsNone(classify("Explain why budgeting helps."))

    def test_upcoming_budget_uses_next_period_and_saved_limits(self):
        for question in ("upcoming month budget", "next month budget", "What is my budget next month?"):
            report = self.chat(question)
            self.assertEqual(report["status"], "ok")
            self.assertEqual(report["metadata"]["reporting_month"], "2090-02-01")
            self.assertIn("No overall monthly budget", report["answer"])
        self.service.create_budget("2090-02-01", limit="1250")
        self.make("expense", "Groceries", "100", "2090-02-03", "Scheduled shopping")
        report = self.chat("upcoming month budget")
        self.assertEqual([fact["amount_minor"] for fact in report["metadata"]["ledger_facts"]],
                         ["125000", "0", "125000", "0"])
        query = classify("upcoming month budget")
        self.assertEqual(reporting_months(query, date(2089, 12, 28)), (date(2090, 1, 1),))

    def test_everyday_ledger_phrases_preserve_exact_amounts(self):
        for question, expected in (
            ("December expenditure", "1000"),
            ("Show my expenses for December", "1000"),
            ("What are my bills this month?", "35350"),
            ("How much money did I receive this month?", "220010"),
            ("Show my received money this month", "220010"),
        ):
            with self.subTest(question=question):
                report = self.chat(question)
                self.assertEqual(report["status"], "ok")
                self.assertEqual(report["metadata"]["ledger_facts"][0]["amount_minor"], expected)

    def test_month_name_followups_keep_metric_category_and_dates(self):
        for question in ("And December?", "What about December?", "December?", "In December?"):
            with self.subTest(question=question):
                report = self.chat(question, history="How much did I spend on groceries this month?")
                self.assertEqual(report["metadata"]["reporting_month"], "2089-12-01")
                self.assertEqual(report["metadata"]["ledger_facts"][0]["amount_minor"], "1000")
        report = ledger_answer("And December?", self.service,
                               previous_question="Show my income in January 2089",
                               previous_month=date(2089, 1, 1), today=TODAY)
        self.assertEqual(report["metadata"]["reporting_month"], "2088-12-01")
        self.assertEqual(report["metadata"]["ledger_facts"][0]["amount_minor"], "0")

    def test_missing_or_unsupported_scopes_remain_explicit(self):
        for question in ("How much did I spend on unicorns?", "What is my balance this year?",
                         "What is my savings account balance?", "Show my spending trend over the last 12 months"):
            self.assertEqual(self.chat(question)["status"], "clarification_required")
        self.assertIn("No categorized expenses", self.chat("Show spending by category for 2090-02")["answer"])
        self.assertIn("No expenses were recorded", self.chat("How much did I spend on groceries in 2090-02?")["answer"])
        self.assertIn("No expenses", self.chat("What are my biggest expenses in 2090-02?")["answer"])
