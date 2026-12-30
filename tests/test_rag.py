"""Test the local chat contract, exact ledger isolation, and Ollama error handling."""

from contextlib import contextmanager, nullcontext
from datetime import date
from pathlib import Path
import json
import re
from tempfile import TemporaryDirectory
from threading import Event, Thread
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import Mock, patch
from urllib.error import URLError

from httpx import ASGITransport, AsyncClient

from api.main import create_app
from core.embeddings import EmbeddingBusy, EmbeddingRuntime
from core.finance_service import FinanceService
from core.ollama_chat import (
    MODEL, ChatBusy, GenerationFailed, GenerationTimeout, InsufficientMemory, OllamaChat, OllamaUnavailable,
)
from core.rag import RAGService
from core.rag_retrieval import expand_query, select_evidence
from database.initialize import initialize

GUIDE = "Set a monthly budget for groceries and review spending weekly."
MATCH = {"id": "grocery-guide", "content": GUIDE, "similarity": 0.83,
         "metadata": {"source": "Budget guide", "title": "Grocery planning", "private_tag": "excluded"}}
QUESTION = "What does a grocery budget do?"



def reviewed_passages(filename):
    """Read the reviewed text without opening a production collection."""
    markdown = (Path(__file__).resolve().parents[1] / "docs" / filename).read_text(encoding="utf-8")
    for title, block, content in re.findall(
        r"(?ms)^## ([^\n]+)\n\n(.*?)^### Passage\n\n(.*?)(?=\n\n## |\Z)", markdown
    ):
        fields = dict(re.findall(r"^-\s+\*\*([^*]+):\*\*\s+([^\n]+)", block, re.M))
        yield {"id": fields["ID"], "content": content.strip(),
               "metadata": {"title": title, "source": fields["Publisher"], "section": fields["Section"]}}


class PilotRetrievalTests(TestCase):
    def test_original_six_question_source_order_with_and_without_drafts(self):
        pilot = list(reviewed_passages("rag-knowledge-pilot.md"))
        drafts = list(reviewed_passages("rag-knowledge-drafts-step5.md"))
        self.assertEqual((len(pilot), len(drafts)), (6, 4))
        # Frozen MiniLM similarities from the disposable Step 6 validation collection.
        scenarios = [
            ("How do I check bank statement entries and an unexpected withdrawal?", (0, 1),
             (.658, .512, .058, .065, -.029, .183, .170, .038, .170, .140)),
            ("Should I share an OTP or PIN for a UPI payment?", (1,),
             (.218, .592, .097, .157, .010, .048, .242, .061, .193, .217)),
            ("How can a monthly budget account for planned savings?", (2,),
             (.292, .169, .749, .273, -.045, -.045, .486, .189, .271, .416)),
            ("What do mutual fund units represent?", (3,),
             (.134, .055, .180, .724, .225, .136, .378, .125, .161, .100)),
            ("How does diversification reduce concentration risk?", (4,),
             (.014, -.100, .037, .382, .757, .068, .156, .152, .087, .064)),
            ("Where can an investor submit a securities complaint through SEBI SCORES?", (5,),
             (.248, .191, -.143, .090, .029, .723, .068, -.077, -.014, .059)),
        ]
        for question, expected, similarities in scenarios:
            for passages in (pilot, pilot + drafts):
                with self.subTest(question=question, collection_size=len(passages)):
                    matches = sorted(({**row, "similarity": score}
                                      for row, score in zip(passages, similarities)),
                                     key=lambda row: -row["similarity"])[:8]
                    evidence, _ = select_evidence(matches, expand_query(question), .35, focus=question)
                    self.assertEqual(list(dict.fromkeys(row["id"] for row, _ in evidence.values())),
                                     [pilot[index]["id"] for index in expected])


class FakeKnowledge:
    def __init__(self, matches):
        self.matches = matches
        self.pause = False

    def search(self, query, limit, embed):
        if not self.matches:
            return []
        embed(query)
        return self.matches[:limit]

    @contextmanager
    def pause_indexing(self):
        self.pause = True
        try:
            yield
        finally:
            self.pause = False


class RAGTests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.database = Path(temp.name) / "finance.sqlite3"
        initialize(self.database)
        self.finance = FinanceService(self.database)
        self.embedder = Mock()
        self.embedder.embed.return_value = [1.0] + [0.0] * 383
        self.embedder.reserve_slot.side_effect = nullcontext
        self.ollama = Mock()
        self.ollama.generate.return_value = (["S1.1"], {"model": MODEL})

    def client(self, matches):
        self.knowledge = FakeKnowledge(matches)
        app = create_app(self.finance, embedding_runtime=self.embedder, knowledge_store=self.knowledge,
                         rag_service=RAGService(self.ollama))
        return AsyncClient(transport=ASGITransport(app=app), base_url="http://127.0.0.1")

    async def test_everyday_transcript_variations_return_exact_ledger_facts(self):
        self.finance = FinanceService(self.database, today=lambda _: date(2090, 1, 31))
        account = self.finance.list_accounts()[0]["id"]
        expense = self.finance.list_categories("expense")[0]["id"]
        income = self.finance.list_categories("income")[0]["id"]
        self.finance.create_expense(account_id=account, category_id=expense, amount="12.34", transaction_date="2090-01-15", description="Test expense")
        self.finance.create_income(account_id=account, category_id=income, amount="50.01", transaction_date="2090-01-15", description="Test income")
        async with self.client([]) as client:
            for question, expected in [("January monht transcation", "6235"), ("My total expences this month", "1234"),
                                       ("What did I pay this month?", "1234"), ("How much money came in this month?", "5001")]:
                with self.subTest(question=question):
                    report = (await client.post("/api/ai/chat", json={"question": question})).json()
                    self.assertEqual(report["status"], "ok", report)
                    self.assertEqual(report["metadata"]["answer_kind"], "ledger")
                    self.assertEqual(str(report["metadata"]["ledger_facts"][0]["amount_minor"]), expected)
        self.embedder.embed.assert_not_called()
        self.ollama.generate.assert_not_called()

    async def test_upcoming_budget_never_loads_local_models(self):
        async with self.client([]) as client:
            response = await client.post("/api/ai/chat", json={"question": "upcoming month budget"})
        self.assertEqual(response.status_code, 200)
        report = response.json()
        self.assertEqual(report["status"], "ok")
        self.assertEqual(report["metadata"]["answer_kind"], "ledger")
        self.embedder.embed.assert_not_called()
        self.ollama.generate.assert_not_called()

    async def test_greetings_and_common_ledger_questions_use_no_models(self):
        self.finance = FinanceService(self.database, today=lambda _: date(2090, 1, 31))
        async with self.client([]) as client:
            for question in ("Hi", "Hello!", "What are my bills this month?",
                             "Show my expenses for December", "How much money did I receive this month?",
                             "December monht transcation", "What is my total expences this month?",
                             "What is my incom this month?", "What is my budjet this month?"):
                response = await client.post("/api/ai/chat", json={"question": question})
                self.assertEqual(response.status_code, 200)
                report = response.json()
                self.assertIn(report["status"], ("ok", "clarification_required"))
                self.assertEqual(report["sources"], [])
                self.assertIn(report["metadata"]["answer_kind"], ("ledger", "clarification"))
            first = (await client.post("/api/ai/chat", json={"question": "How much did I spend in January 2090?"})).json()
            followup = await client.post("/api/ai/chat", json={
                "question": "And December?",
                "conversation_context": [
                    {"role": "user", "content": "How much did I spend in January 2090?"},
                    {"role": "assistant", "content": "A ledger report was shown.",
                     "reporting_month": first["metadata"]["reporting_month"],
                     "ledger_question": first["metadata"]["ledger_question"]},
                ],
            })
            self.assertEqual(followup.json()["metadata"]["reporting_month"], "2089-12-01")
        self.embedder.embed.assert_not_called()
        self.ollama.generate.assert_not_called()

    async def test_returns_verified_excerpts_and_only_cited_sources(self):
        irrelevant = {**MATCH, "id": "irrelevant", "similarity": 0.12}
        relevant_but_uncited = {**MATCH, "id": "uncited", "content": "Review the grocery budget at the end of each month.", "similarity": 0.61}
        with patch.dict("os.environ", {"SMART_FINANCE_RAG_MIN_SIMILARITY": "0.35"}):
            async with self.client([MATCH, relevant_but_uncited, irrelevant]) as client:
                response = await client.post("/api/ai/chat", json={
                    "question": QUESTION, "conversation_context": [{"role": "user", "content": "Tell me about budgeting."}],
                })
        self.assertEqual(response.status_code, 200, response.text)
        result = response.json()
        self.assertEqual(result["status"], "ok")
        self.assertIn(GUIDE, result["answer"])
        self.assertEqual(result["sources"][0]["id"], "grocery-guide")
        self.assertEqual(result["sources"][0]["metadata"], {"source": "Budget guide", "title": "Grocery planning"})
        self.assertEqual(result["metadata"]["candidate_count"], 2)
        prompt = self.ollama.generate.call_args.args[0][1]["content"]
        self.assertIn("S1.1 | ", prompt)
        self.assertIn("S2.1 | ", prompt)
        self.assertNotIn("S3.1 | ", prompt)
        self.assertEqual(len(result["sources"]), 1)
        self.assertEqual(self.embedder.embed.call_count, 2)


    async def test_diversification_how_question_quotes_mechanism_and_loss_qualification(self):
        diversification = list(reviewed_passages("rag-knowledge-pilot.md"))[4]
        self.ollama.generate.return_value = (["S1.4"], {})
        questions = (
            "How does diversification reduce concentration risk?",
            "Explain why spreading investments helps reduce investment risk.",
        )
        async with self.client([{**diversification, "similarity": .82}]) as client:
            for question in questions:
                with self.subTest(question=question):
                    result = (await client.post("/api/ai/chat", json={"question": question})).json()
                    self.assertEqual(result["status"], "ok", result)
                    self.assertIn("spreading investments across different holdings", result["answer"])
                    self.assertIn("depends less on any single investment", result["answer"])
                    self.assertIn("losses are still possible", result["answer"])
                    self.assertExactCitation(result, diversification)
                    prompt = self.ollama.generate.call_args.args[0][1]["content"]
                    self.assertIn("complete answer: S1.1, S1.4", prompt)

    async def test_diversification_how_question_withholds_incomplete_evidence(self):
        diversification = list(reviewed_passages("rag-knowledge-pilot.md"))[4]
        sentences = re.split(r"(?<=[.!?])\s+", diversification["content"])
        for missing in (sentences[0], sentences[-1]):
            with self.subTest(missing=missing):
                incomplete = " ".join(sentence for sentence in sentences if sentence != missing)
                async with self.client([{**diversification, "content": incomplete, "similarity": .82}]) as client:
                    result = (await client.post("/api/ai/chat", json={
                        "question": "How does diversification reduce concentration risk?",
                    })).json()
                self.assertEqual(result["status"], "insufficient_context", result)
                self.assertEqual(result["sources"], [])
        self.ollama.generate.assert_not_called()

    async def test_diversification_rejects_a_valid_id_from_an_unrelated_passage(self):
        diversification = list(reviewed_passages("rag-knowledge-pilot.md"))[4]
        self.ollama.generate.return_value = (["S2.1"], {})
        async with self.client([{**diversification, "similarity": .85}, {**MATCH, "similarity": .66}]) as client:
            result = (await client.post("/api/ai/chat", json={
                "question": "How does diversification reduce concentration risk?",
            })).json()
        self.assertIn("S2.1 | ", self.ollama.generate.call_args.args[0][1]["content"])
        self.assertEqual(result["status"], "insufficient_context", result)
        self.assertEqual(result["sources"], [])

    async def test_upi_credential_question_quotes_privacy_instruction_despite_distractors(self):
        _, safety, *_ = reviewed_passages("rag-knowledge-pilot.md")
        self.ollama.generate.return_value = (["S1.1", "S1.2"], {})
        async with self.client([{**safety, "similarity": .78}]) as client:
            result = (await client.post("/api/ai/chat", json={
                "question": "Should I share an OTP or PIN for a UPI payment?",
            })).json()
        self.assertEqual(result["status"], "ok", result)
        self.assertIn("PIN and one-time password (OTP) private", result["answer"])
        self.assertNotIn("collect request", result["answer"])
        self.assertNotIn("check the recipient", result["answer"])
        self.assertExactCitation(result, safety)
        prompt = self.ollama.generate.call_args.args[0][1]["content"]
        self.assertIn("complete answer: S1.3", prompt)

    async def test_upi_credential_question_requires_supported_privacy_guidance_for_both(self):
        _, safety, *_ = reviewed_passages("rag-knowledge-pilot.md")
        prefix = safety["content"].split(" Keep your banking password")[0]
        for instruction in ("Keep your OTP private.", "You can share your OTP and PIN with the recipient.",
                            "Never share your OTP and PIN, except when the recipient asks."):
            with self.subTest(instruction=instruction):
                passage = {**safety, "similarity": .78, "content": f"{prefix} {instruction}"}
                async with self.client([passage]) as client:
                    result = (await client.post("/api/ai/chat", json={
                        "question": "Should I share an OTP or PIN for a UPI payment?",
                    })).json()
                self.assertEqual(result["status"], "insufficient_context", result)
                self.assertEqual(result["sources"], [])
        self.ollama.generate.assert_not_called()

    async def test_emergency_fund_building_keeps_the_worked_saving_process(self):
        emergency, *_ = reviewed_passages("rag-knowledge-drafts-step5.md")
        # The model may still confirm the source with a background excerpt.
        self.ollama.generate.return_value = (["S1.1"], {})
        self.finance = Mock(wraps=self.finance)
        async with self.client([{**emergency, "similarity": .78}]) as client:
            result = (await client.post("/api/ai/chat", json={
                "question": "I spend ₹3,000 monthly on groceries. How should I build an emergency fund?",
            })).json()
        self.assertEqual(result["status"], "ok", result)
        for excerpt in ("For illustration", "essential expenses are ₹18,000 a month", "₹54,000",
                        "setting aside ₹3,000 a month", "18 months", "assuming no withdrawals or interest"):
            self.assertIn(excerpt, result["answer"])
        self.assertExactCitation(result, emergency)
        self.assertEqual(self.finance.mock_calls, [])
        prompt = self.ollama.generate.call_args.args[0][1]["content"]
        self.assertIn("complete answer: S1.4, S1.5", prompt)

    async def test_emergency_fund_building_withholds_a_target_without_the_saving_step(self):
        emergency, *_ = reviewed_passages("rag-knowledge-drafts-step5.md")
        missing_step = re.sub(r"Starting from zero[^.]*\.\s*", "", emergency["content"])
        async with self.client([{**emergency, "content": missing_step, "similarity": .78}]) as client:
            result = (await client.post("/api/ai/chat", json={
                "question": "How can I start an emergency fund?",
            })).json()
        self.assertEqual(result["status"], "insufficient_context", result)
        self.assertEqual(result["sources"], [])
        self.ollama.generate.assert_not_called()

    async def test_emergency_budget_includes_the_regular_saving_action(self):
        emergency, *_ = reviewed_passages("rag-knowledge-drafts-step5.md")
        _, _, budget, *_ = reviewed_passages("rag-knowledge-pilot.md")
        self.ollama.generate.return_value = (["S1.1", "S1.2", "S2.4"], {})
        async with self.client([{**emergency, "similarity": .649}, {**budget, "similarity": .481}]) as client:
            response = await client.post("/api/ai/chat", json={
                "question": "How can I set aside cash for an emergency in my monthly budget?",
            })
        data = response.json()
        self.assertEqual(data["status"], "ok", data)
        self.assertIn("Give planned savings a place in the budget", data["answer"])
        self.assertNotIn("₹3,000", data["answer"])
        self.assertNotIn("three months", data["answer"])
        self.assertExactCitation(data, budget)
        prompt = self.ollama.generate.call_args.args[0][1]["content"]
        self.assertIn("Prioritize a sentence giving the requested action", prompt)
        self.assertIn("S2.2 | Give planned savings", prompt)

    async def test_compound_interest_includes_the_requested_year_two_result(self):
        _, _, compound, _ = reviewed_passages("rag-knowledge-drafts-step5.md")
        self.ollama.generate.return_value = (["S1.2"], {})
        questions = (
            "In the example, how does 6% compound interest grow ₹10,000 after two years?",
            "What is the compound interest balance by the end of year two?",
        )
        async with self.client([{**compound, "similarity": .80}]) as client:
            for question in questions:
                with self.subTest(question=question):
                    data = (await client.post("/api/ai/chat", json={"question": question})).json()
                    self.assertEqual(data["status"], "ok", data)
                    self.assertIn("₹10,600 after one year", data["answer"])
                    self.assertIn("₹11,236", data["answer"])
                    self.assertNotIn("₹11,200", data["answer"])
                    self.assertExactCitation(data, compound)
                    prompt = self.ollama.generate.call_args.args[0][1]["content"]
                    self.assertIn("S1.3 | The second year's interest", prompt)
                    self.assertIn("With simple interest on the original", prompt)
            comparison = (await client.post("/api/ai/chat", json={
                "question": "Compare compound interest and simple interest after two years.",
            })).json()
            self.assertEqual(comparison["status"], "ok", comparison)
            self.assertIn("₹11,236", comparison["answer"])
            self.assertRegex(comparison["answer"], "With simple interest.*₹11,200")
            self.assertExactCitation(comparison, compound)
            unsupported = await client.post("/api/ai/chat", json={
                "question": "How does 16% compound interest grow ₹10,000 after two years?",
            })
        self.assertEqual(unsupported.json()["status"], "insufficient_context")
        self.assertEqual(self.ollama.generate.call_count, 3)

    async def test_lower_instalment_comparison_includes_both_schedules_and_difference(self):
        *_, borrowing = reviewed_passages("rag-knowledge-drafts-step5.md")
        self.ollama.generate.return_value = (["S1.5"], {})
        async with self.client([{**borrowing, "similarity": .592}]) as client:
            data = (await client.post("/api/ai/chat", json={
                "question": "Why can a lower monthly loan instalment cost more overall?",
            })).json()
        self.assertEqual(data["status"], "ok", data)
        prompt = self.ollama.generate.call_args.args[0][1]["content"]
        for excerpt in ("Six instalments of ₹2,200 total ₹13,200.",
                        "Twelve instalments of ₹1,150 total ₹13,800.",
                        "The lower instalment costs ₹600 more overall in this example."):
            self.assertIn(excerpt, data["answer"])
            self.assertIn(excerpt, prompt)
        self.assertExactCitation(data, borrowing)
        self.embedder.embed.assert_called_once()

    async def test_educational_and_personal_questions_use_only_their_own_pipeline(self):
        emergency, _, compound, _ = reviewed_passages("rag-knowledge-drafts-step5.md")
        self.finance.create_account(name="Savings", kind="bank", opening_date="2020-01-01",
                                    opening_balance="42.37")
        self.finance = Mock(wraps=self.finance)
        educational = (
            ("How much emergency fund should someone maintain?", emergency),
            ("I spend ₹3,000 monthly on groceries. How should I build an emergency fund?", emergency),
            ("Explain compound interest with an example.", compound),
        )
        for question, passage in educational:
            with self.subTest(question=question):
                async with self.client([{**passage, "similarity": .78}]) as client:
                    result = (await client.post("/api/ai/chat", json={"question": question})).json()
                self.assertEqual(result["status"], "ok", result)
                self.assertExactCitation(result, passage)
        self.assertEqual(self.finance.mock_calls, [])
        self.ollama.generate.reset_mock()
        self.embedder.reset_mock()
        async with self.client([{**emergency, "similarity": .78}]) as client:
            self.knowledge.search = Mock(wraps=self.knowledge.search)
            for question in ("How much did I spend last month?", "What is my current savings balance?"):
                result = (await client.post("/api/ai/chat", json={"question": question})).json()
                self.assertEqual(result["metadata"]["answer_kind"], "ledger", result)
            self.assertEqual(result["metadata"]["ledger_facts"],
                             [{"label": "Savings balance", "amount_minor": "4237"}])
            before = list(self.finance.mock_calls)
            ambiguous = (await client.post("/api/ai/chat", json={
                "question": "How much is in my emergency fund?",
            })).json()
            self.assertEqual(ambiguous["status"], "clarification_required")
            self.assertEqual(self.finance.mock_calls, before)
        self.knowledge.search.assert_not_called()
        self.embedder.embed.assert_not_called()
        self.ollama.generate.assert_not_called()

    async def test_emergency_and_inflation_examples_keep_linked_numeric_evidence(self):
        emergency, inflation, *_ = reviewed_passages("rag-knowledge-drafts-step5.md")
        cases = [
            ("How much would three months of essential expenses cost in the emergency fund example, "
             "and how long would saving take?", emergency, "S1.4", ("₹54,000", "₹3,000", "18 months")),
            ("In the inflation example, what happened to the grocery basket and its purchasing power?",
             inflation, "S1.3", ("₹2,000", "₹2,100", "5%", "₹100 short")),
        ]
        for question, passage, partial_id, facts in cases:
            with self.subTest(question=question):
                self.ollama.generate.return_value = ([partial_id], {})
                async with self.client([{**passage, "similarity": .78}]) as client:
                    result = (await client.post("/api/ai/chat", json={"question": question})).json()
                self.assertEqual(result["status"], "ok", result)
                self.assertExactCitation(result, passage)
                self.assertIn("For illustration", result["answer"])
                for fact in facts:
                    self.assertIn(fact, result["answer"])

    async def test_missing_numerical_example_components_are_withheld(self):
        emergency, inflation, *_ = reviewed_passages("rag-knowledge-drafts-step5.md")
        cases = (
            ("Show the emergency fund example and its saving timeline.", emergency, "Starting from zero"),
            ("What happened to the grocery basket in the inflation example?", inflation, "That basket costs"),
        )
        for question, passage, remove in cases:
            with self.subTest(question=question):
                incomplete = re.sub(rf"{re.escape(remove)}[^.]*\.\s*", "", passage["content"])
                self.assertNotEqual(incomplete, passage["content"])
                async with self.client([{**passage, "content": incomplete, "similarity": .78}]) as client:
                    result = (await client.post("/api/ai/chat", json={"question": question})).json()
                self.assertEqual(result["status"], "insufficient_context")
                self.assertEqual(result["sources"], [])
        self.ollama.generate.assert_not_called()

    async def test_educational_follow_ups_keep_the_topic_and_requested_detail(self):
        emergency, inflation, compound, borrowing = reviewed_passages("rag-knowledge-drafts-step5.md")
        scenarios = (
            ("Explain compound interest.", "What happens after two years?", compound, "S1.2", "₹11,236"),
            ("How much is the compound interest balance after one year?", "And by the end of year two?",
             compound, "S1.2", "₹11,236"),
            ("Explain the emergency fund example.", "How long would that take?", emergency, "S1.4", "18 months"),
            ("Explain inflation with a grocery basket.", "What is the percentage increase?", inflation, "S1.3", "5%"),
            ("Describe both loans in the borrowing example.", "Which option costs more?", borrowing, "S1.5", "₹600"),
        )
        self.finance = Mock(wraps=self.finance)
        for previous, question, passage, selected, fact in scenarios:
            with self.subTest(question=question):
                self.ollama.generate.return_value = ([selected], {})
                async with self.client([{**passage, "similarity": .79}]) as client:
                    result = (await client.post("/api/ai/chat", json={
                        "question": question,
                        "conversation_context": [{"role": "user", "content": previous},
                                                 {"role": "assistant", "content": "The example was shown."}],
                    })).json()
                self.assertEqual(result["status"], "ok", result)
                self.assertIn(fact, result["answer"])
                self.assertExactCitation(result, passage)
        self.assertEqual(self.finance.mock_calls, [])

    async def test_educational_context_switches_and_does_not_contaminate_the_ledger(self):
        _, inflation, compound, _ = reviewed_passages("rag-knowledge-drafts-step5.md")
        history = [{"role": "user", "content": "Explain compound interest."},
                   {"role": "assistant", "content": "Compound interest earns interest on interest."}]
        async with self.client([{**inflation, "similarity": .82}]) as client:
            switched = (await client.post("/api/ai/chat", json={
                "question": "And what is inflation?", "conversation_context": history,
            })).json()
            self.assertEqual(switched["status"], "ok", switched)
            self.assertExactCitation(switched, inflation)
            self.assertNotIn("Compound interest", self.ollama.generate.call_args.args[0][1]["content"])
        async with self.client([{**compound, "similarity": .82}]) as client:
            self.knowledge.search = Mock(wraps=self.knowledge.search)
            self.ollama.generate.reset_mock()
            self.embedder.reset_mock()
            ledger = (await client.post("/api/ai/chat", json={
                "question": "And how much did I spend last month?", "conversation_context": history,
            })).json()
            self.assertEqual(ledger["metadata"]["answer_kind"], "ledger", ledger)
            self.knowledge.search.assert_not_called()
            self.embedder.embed.assert_not_called()
            self.ollama.generate.assert_not_called()

    async def test_follow_up_uses_latest_educational_period_without_crossing_unrelated_turns(self):
        _, _, compound, _ = reviewed_passages("rag-knowledge-drafts-step5.md")
        history = [{"role": "user", "content": "Explain compound interest."},
                   {"role": "assistant", "content": "An explanation was shown."},
                   {"role": "user", "content": "What happens after two years?"},
                   {"role": "assistant", "content": "The example was shown."}]
        self.ollama.generate.return_value = (["S1.2"], {})
        async with self.client([{**compound, "similarity": .82}]) as client:
            retained = (await client.post("/api/ai/chat", json={
                "question": "And the final balance?", "conversation_context": history,
            })).json()
            self.assertEqual(retained["status"], "ok", retained)
            self.assertIn("₹11,236", retained["answer"])
            history[2]["content"] = "What is the capital of France?"
            self.ollama.generate.return_value = ([], {})
            unrelated = (await client.post("/api/ai/chat", json={
                "question": "What happens after two years?", "conversation_context": history,
            })).json()
            self.assertEqual(unrelated["status"], "insufficient_context")
            prompt = self.ollama.generate.call_args.args[0][1]["content"]
            self.assertNotIn("Question: Compound interest example", prompt)

    async def test_genuine_but_irrelevant_and_wrong_topic_quotes_are_rejected(self):
        _, inflation, compound, _ = reviewed_passages("rag-knowledge-drafts-step5.md")
        async with self.client([{**compound, "similarity": .84}]) as client:
            self.knowledge.search = Mock(wraps=self.knowledge.search)
            result = (await client.post("/api/ai/chat", json={
                "question": "What is today's inflation rate?",
            })).json()
            self.assertEqual(result["status"], "insufficient_context")
            self.assertEqual(result["sources"], [])
            self.knowledge.search.assert_not_called()
            self.ollama.generate.assert_not_called()
            wrong_topic = (await client.post("/api/ai/chat", json={
                "question": "What is inflation?",
            })).json()
            self.assertEqual(wrong_topic["status"], "insufficient_context")
            self.assertEqual(wrong_topic["sources"], [])
            self.ollama.generate.assert_called_once()

        query_vector = [1.0, 0.0] + [0.0] * 382
        irrelevant_vector = [0.0, 1.0] + [0.0] * 382
        self.embedder.embed.side_effect = [query_vector, irrelevant_vector]
        async with self.client([{**inflation, "similarity": .78}]) as client:
            result = (await client.post("/api/ai/chat", json={
                "question": "Explain inflation on Jupiter's clouds.",
            })).json()
        self.assertEqual(result["status"], "insufficient_context")
        self.assertEqual(result["sources"], [])

    async def test_semantically_relevant_paraphrase_can_use_a_literal_quote(self):
        _, inflation, *_ = reviewed_passages("rag-knowledge-drafts-step5.md")
        self.ollama.generate.return_value = (["S1.2"], {})
        async with self.client([{**inflation, "similarity": .76}]) as client:
            result = (await client.post("/api/ai/chat", json={
                "question": "Why doesn't the same cash go as far when prices climb?",
            })).json()
        self.assertEqual(result["status"], "ok", result)
        self.assertIn("the same rupees buy less", result["answer"])
        self.assertExactCitation(result, inflation)

    async def test_missing_loan_schedule_is_insufficient_context(self):
        *_, borrowing = reviewed_passages("rag-knowledge-drafts-step5.md")
        partial = borrowing["content"].replace("Twelve instalments of ₹1,150 total ₹13,800. ", "")
        async with self.client([{**borrowing, "similarity": .592, "content": partial}]) as client:
            data = (await client.post("/api/ai/chat", json={
                "question": "Why can a lower monthly loan installment cost more overall?",
            })).json()
        self.assertEqual(data["status"], "insufficient_context", data)
        self.assertEqual(data["sources"], [])
        self.ollama.generate.assert_not_called()

    async def test_incomplete_or_unknown_model_output_cannot_supply_comparison_evidence(self):
        *_, borrowing = reviewed_passages("rag-knowledge-drafts-step5.md")
        async with self.client([{**borrowing, "similarity": .592}]) as client:
            for selected in ([], ["S1.5", "S9.1"]):
                with self.subTest(selected=selected):
                    self.ollama.generate.return_value = (selected, {})
                    data = (await client.post("/api/ai/chat", json={
                        "question": "Compare the loan repayment schedules and their total costs.",
                    })).json()
                    self.assertEqual(data["status"], "insufficient_context", data)
                    self.assertEqual(data["sources"], [])

    def assertExactCitation(self, result, passage):
        quote = result["sources"][0]["quote"]
        self.assertEqual(len(result["sources"]), 1)
        self.assertEqual(result["sources"][0]["id"], passage["id"])
        self.assertEqual(result["sources"][0]["metadata"], passage["metadata"])
        self.assertTrue(all(part in passage["content"] for part in quote.split(" … ")))
        self.assertEqual(result["answer"], f"“{quote}”")

    async def test_empty_and_irrelevant_collections_do_not_call_ollama(self):
        for matches in ([], [{**MATCH, "similarity": 0.2}]):
            async with self.client(matches) as client:
                result = await client.post("/api/ai/chat", json={"question": QUESTION})
            self.assertEqual(result.json()["status"], "insufficient_context")
            self.assertEqual(result.json()["sources"], [])
        self.ollama.generate.assert_not_called()

    async def test_relevance_threshold_is_configurable(self):
        with patch.dict("os.environ", {"SMART_FINANCE_RAG_MIN_SIMILARITY": "0.9"}):
            async with self.client([MATCH]) as client:
                response = await client.post("/api/ai/chat", json={"question": QUESTION})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "insufficient_context")
        self.ollama.generate.assert_not_called()

    async def test_fabricated_or_unknown_citation_is_withheld(self):
        for excerpts in (["Your checking balance is INR 99,999."], ["S9.1"], [{}], []):
            self.ollama.generate.return_value = (excerpts, {})
            async with self.client([MATCH]) as client:
                response = await client.post("/api/ai/chat", json={"question": QUESTION})
            result = response.json()
            self.assertEqual(result["status"], "insufficient_context")
            self.assertEqual(result["sources"], [])
            self.assertNotIn("99,999", result["answer"])

    async def test_personal_finance_uses_scoped_ledger_and_exact_paise(self):
        self.finance = FinanceService(self.database, today=lambda _: date(2090, 1, 31))
        account = next(row["id"] for row in self.finance.list_accounts() if row["name"] == "Cash")
        category = self.finance.list_categories("expense")[0]["id"]
        self.finance.create_expense(account_id=account, category_id=category, transaction_date="2090-01-07",
                                    amount="123.45", description="Private description", note="Private note")
        before = self.database.read_bytes()
        async with self.client([MATCH]) as client:
            self.knowledge.search = Mock(wraps=self.knowledge.search)
            response = await client.post("/api/ai/chat", json={"question": "How much did I spend in 2090-01?"})
            ambiguous = await client.post("/api/ai/chat", json={"question": "What is my exact balance this year?"})
            balance = await client.post("/api/ai/chat", json={"question": "What was my total account balance in 2090-01?"})
            empty_scope = await client.post("/api/ai/chat", json={"question": "How much did I spend from 2090-01-10 to 2090-01-01?"})
        self.assertEqual(response.status_code, 200, response.text)
        data = response.json()
        self.assertEqual(data["metadata"]["answer_kind"], "ledger")
        self.assertEqual(data["metadata"]["ledger_facts"], [{"label": "Expenses", "amount_minor": "12345"}])
        self.assertEqual(data["metadata"]["reporting_month"], "2090-01-01")
        self.assertIn("INR 123.45", data["answer"])
        self.assertEqual(balance.json()["metadata"]["ledger_facts"][0]["amount_minor"], "-12345")
        self.assertEqual(balance.json()["metadata"]["balance_as_of"], "2090-01-31")
        self.assertEqual(ambiguous.json()["status"], "clarification_required")
        self.assertEqual(empty_scope.json()["status"], "clarification_required")
        self.assertNotIn("Private", response.text)
        self.assertEqual(self.database.read_bytes(), before)
        self.knowledge.search.assert_not_called()
        self.ollama.generate.assert_not_called()
        self.embedder.embed.assert_not_called()

    async def test_chained_periods_keep_the_resolved_month_and_ledger_topic(self):
        question = "What is my total income in January 2090?"
        async with self.client([MATCH]) as client:
            body = {"question": question, "conversation_context": []}
            for next_question, month in (
                ("And last month?", "2090-01-01"),
                ("Previous month?", "2089-12-01"),
                ("What about the month before?", "2089-11-01"),
                (None, "2089-10-01"),
            ):
                response = await client.post("/api/ai/chat", json=body)
                self.assertEqual(response.status_code, 200, response.text)
                metadata = response.json()["metadata"]
                self.assertEqual(metadata["reporting_month"], month)
                self.assertEqual(metadata["ledger_question"], question)
                self.assertEqual(metadata["ledger_facts"][0]["label"], "Income")
                body = {"question": next_question, "conversation_context": [
                    {"role": "user", "content": body["question"]},
                    {"role": "assistant", "content": "A ledger report was shown.",
                     "ledger_question": question, "reporting_month": month},
                ]}
            invalid_turn = dict(body["conversation_context"][1], reporting_month="0000-01-01")
            result = await client.post("/api/ai/chat", json={"question": QUESTION, "conversation_context": [invalid_turn]})
            self.assertEqual(result.status_code, 422)
        self.ollama.generate.assert_not_called()

    async def test_range_context_survives_the_existing_chat_contract_without_generation(self):
        self.finance = FinanceService(self.database, today=lambda _: date(2090, 1, 31))
        account = self.finance.list_accounts()[0]["id"]
        categories = {row["name"]: row["id"] for row in self.finance.list_categories("expense")}
        for day, grocery, amount in (("2090-01-03", True, "25.50"), ("2090-01-04", False, "49.95"),
                                      ("2090-01-05", True, "75.20")):
            self.finance.create_expense(account_id=account, category_id=categories["Groceries" if grocery else "Dining"],
                                        transaction_date=day, description="Fixture expense", amount=amount)
        question = "How much did I spend between 2090-01-03 and 2090-01-04?"
        async with self.client([MATCH]) as client:
            first = (await client.post("/api/ai/chat", json={"question": question})).json()
            self.assertEqual(first["metadata"]["ledger_facts"][0]["amount_minor"], "7545")
            metadata = first["metadata"]
            context = [{"role": "user", "content": question},
                       {"role": "assistant", "content": "A ledger report was shown.",
                        **{name: metadata[name] for name in ("ledger_question", "reporting_month")}}]
            response = await client.post("/api/ai/chat", json={"question": "What about groceries?",
                                                               "conversation_context": context})
            result = response.json()
            self.assertEqual(result["metadata"]["ledger_facts"][0]["amount_minor"], "2550")
            self.assertIn("2090-01-03 through 2090-01-04", result["answer"])
            invalid = await client.post("/api/ai/chat", json={"question": "How much did I spend from 2090-02-03 to 2090-02-01?"})
            self.assertEqual(invalid.json()["status"], "clarification_required")
        self.embedder.embed.assert_not_called()
        self.ollama.generate.assert_not_called()

    async def test_knowledge_prompt_excludes_prior_ledger_questions_and_answers(self):
        async with self.client([MATCH]) as client:
            for structured in ({}, {"reporting_month": "2090-01-01",
                                    "ledger_question": "Show my private January income."}):
                response = await client.post("/api/ai/chat", json={"question": QUESTION, "conversation_context": [
                    {"role": "user", "content": "Show my total income in January 2090. Private pay question."},
                    {"role": "assistant", "content": "Private employer and INR 123,456.78.", **structured},
                    {"role": "user", "content": "What does budgeting mean?"},
                    {"role": "assistant", "content": "A spending plan."},
                ]})
                self.assertEqual(response.status_code, 200, response.text)
                prompt = self.ollama.generate.call_args.args[0][1]["content"]
                self.assertIn("A spending plan.", prompt)
                self.assertNotIn("Private", prompt)
                self.assertNotIn("123,456.78", prompt)

    async def test_errors_and_input_validation(self):
        async with self.client([MATCH]) as client:
            for body in ({"question": "   "}, {"question": 3}, {"question": "x" * 601},
                         {"question": QUESTION, "conversation_context": [{"role": "system", "content": "hi"}]},
                         {"question": QUESTION, "user_id": 999}):
                self.assertEqual((await client.post("/api/ai/chat", json=body)).status_code, 422)
            for error, status, code in (
                (OllamaUnavailable("offline"), 503, "ollama_unavailable"),
                (GenerationTimeout("timeout"), 504, "generation_timeout"),
                (GenerationFailed("format error"), 502, "generation_failed"),
            ):
                self.ollama.generate.side_effect = error
                response = await client.post("/api/ai/chat", json={"question": QUESTION})
                self.assertEqual((response.status_code, response.json()["error"]["code"]), (status, code))
            self.embedder.embed.side_effect = EmbeddingBusy("Embedding busy")
            response = await client.post("/api/ai/chat", json={"question": QUESTION})
            self.assertEqual((response.status_code, response.json()["error"]["code"]), (429, "embedding_busy"))

    async def test_low_memory_reuses_exact_relevant_evidence_and_releases_reservations(self):
        self.ollama.generate.side_effect = InsufficientMemory("memory low")
        async with self.client([MATCH]) as client:
            response = await client.post("/api/ai/chat", json={"question": QUESTION})
        self.assertEqual(response.status_code, 200, response.text)
        report = response.json()
        self.assertEqual(report["status"], "ok")
        self.assertEqual(report["sources"][0]["quote"], GUIDE)
        self.assertEqual(report["metadata"]["generation_method"], "retrieval")
        self.assertTrue(report["metadata"]["memory_limited"])
        self.assertNotIn("model", report["metadata"])
        self.assertFalse(self.knowledge.pause)
        self.embedder.reserve_slot.assert_called_once()

    async def test_low_memory_fallback_still_rejects_semantically_irrelevant_quotes(self):
        self.ollama.generate.side_effect = InsufficientMemory("memory low")
        self.embedder.embed.side_effect = [[1.0] + [0.0] * 383, [0.0, 1.0] + [0.0] * 382]
        async with self.client([MATCH]) as client:
            response = await client.post("/api/ai/chat", json={"question": QUESTION})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["status"], "insufficient_context")
        self.assertEqual(response.json()["sources"], [])

    async def test_low_memory_retains_mechanism_qualification_and_numerical_completeness(self):
        self.ollama.generate.side_effect = InsufficientMemory("memory low")
        rows = list(reviewed_passages("rag-knowledge-pilot.md")) + list(reviewed_passages("rag-knowledge-drafts-step5.md"))
        scenarios = [
            ("How does diversification reduce concentration risk?", "diversification", ("spread", "loss")),
            ("How can I build an emergency fund?", "emergency", ("54,000", "3,000", "18")),
            ("Should I share an OTP or PIN for a UPI payment?", "digital-payment-safety", ("OTP", "PIN")),
        ]
        for question, topic, fragments in scenarios:
            row = next(row for row in rows if topic in row["id"])
            async with self.client([{**row, "similarity": .85}]) as client:
                response = await client.post("/api/ai/chat", json={"question": question})
            with self.subTest(question=question):
                self.assertEqual(response.status_code, 200, response.text)
                report = response.json()
                self.assertEqual(report["status"], "ok", report)
                for fragment in fragments:
                    self.assertIn(fragment.casefold(), report["answer"].casefold())
                self.assertEqual(report["sources"][0]["id"], row["id"])
                for quote in re.split(r" \u2026 ", report["sources"][0]["quote"]):
                    self.assertIn(quote, " ".join(row["content"].split()))

    async def test_low_memory_checks_required_examples_in_their_full_source_context(self):
        self.ollama.generate.side_effect = InsufficientMemory("memory low")
        row = next(row for row in reviewed_passages("rag-knowledge-drafts-step5.md") if "emergency" in row["id"])
        async with self.client([{**row, "similarity": .85}]) as client:
            response = await client.post("/api/ai/chat", json={"question": "How can I build an emergency fund?"})
        self.assertEqual(response.json()["status"], "ok", response.text)
        self.assertEqual(self.embedder.embed.call_args.args[0], row["content"])
        self.assertIn("54,000", response.json()["answer"])

    async def test_incomplete_mechanism_never_becomes_a_low_memory_answer(self):
        self.ollama.generate.side_effect = InsufficientMemory("memory low")
        row = {"id": "incomplete-diversification", "content": "Diversification reduces concentration risk but investment losses are still possible.",
               "similarity": .9, "metadata": {"title": "Incomplete source", "source": "Test"}}
        async with self.client([row]) as client:
            result = await client.post("/api/ai/chat", json={"question": "How does diversification reduce concentration risk?"})
        self.assertEqual(result.json()["status"], "insufficient_context")
        self.ollama.generate.assert_not_called()

    def test_generation_slot_and_indexing_guard_are_shared_for_chat(self):
        started, release = Event(), Event()
        knowledge = FakeKnowledge([MATCH])

        def blocking(_):
            if not knowledge.pause:
                raise AssertionError("Indexing was not paused")
            started.set()
            if not release.wait(4):
                raise AssertionError("Test did not release generation")
            return ["S1.1"], {}

        self.ollama.generate.side_effect = blocking
        service = RAGService(self.ollama)
        kwargs = {"finance": self.finance, "knowledge": knowledge, "embeddings": self.embedder}
        result = []
        worker = Thread(target=lambda: result.append(service.answer(QUESTION, [], **kwargs)))
        worker.start()
        try:
            self.assertTrue(started.wait(3))
            with self.assertRaises(ChatBusy):
                service.answer(QUESTION, [], **kwargs)
        finally:
            release.set()
            worker.join(4)
        self.assertEqual(result[0]["status"], "ok")
        self.assertFalse(knowledge.pause)


class OllamaClientTests(TestCase):
    def test_generation_reservation_blocks_bulk_embedding_calls(self):
        runtime = EmbeddingRuntime()
        with runtime.reserve_slot():
            with self.assertRaises(EmbeddingBusy):
                runtime.embed("A document that must wait during generation.")

    def test_memory_check_uses_correct_floor_for_cold_and_warm_model(self):
        for memory, resident in ((2000, []), (400, [{"name": MODEL, "context_length": 2048}]),
                                 (1000, [{"name": MODEL, "context_length": 4096}])):
            client = OllamaChat(memory_probe=lambda: memory)
            with patch.object(client, "_request", return_value={"models": resident}) as send:
                with self.assertRaises(InsufficientMemory):
                    client.generate([])
                send.assert_called_once_with("/api/ps")

    def test_client_uses_fixed_model_and_unloads_after_low_memory(self):
        client = OllamaChat(memory_probe=iter([890, 450]).__next__)
        result = {"done": True, "message": {"content": json.dumps({"evidence_ids": []})},
                  "eval_count": 18, "eval_duration": 1_000_000_000}
        with patch.object(client, "_request", side_effect=[
            {"models": [{"name": MODEL, "context_length": 2048}]}, result, {},
        ]) as send:
            _, timings = client.generate([])
        self.assertEqual(send.call_args_list[1].kwargs["payload"]["options"]["num_ctx"], 2048)
        self.assertEqual(send.call_args_list[1].kwargs["payload"]["model"], MODEL)
        self.assertEqual(send.call_args_list[2].args[0], "/api/generate")
        self.assertEqual(timings["tokens_per_second"], 18.0)
        self.assertEqual(timings["available_memory_after_mib"], 450)

    def test_local_socket_errors_are_distinguished(self):
        client = OllamaChat()
        with patch.object(client._opener, "open", side_effect=URLError(ConnectionRefusedError())):
            with self.assertRaises(OllamaUnavailable):
                client.generate([])
        with patch.object(client._opener, "open", side_effect=TimeoutError):
            with self.assertRaises(GenerationTimeout):
                client.generate([])
