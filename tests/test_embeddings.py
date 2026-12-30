"""Exercise the approved model and the local embedding API contract."""

import asyncio
from importlib.util import find_spec
from math import isfinite, sqrt
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest import IsolatedAsyncioTestCase, TestCase, skipUnless
from unittest.mock import patch

from httpx import ASGITransport, AsyncClient

from api.main import create_app
from core.embedding_assets import ASSETS, model_directory, verify_asset
from core.embeddings import CPU_PROVIDER, DIMENSIONS, EmbeddingRuntime
from core.finance_service import FinanceService
from database.initialize import initialize

MODEL_INSTALLED = (
    find_spec("onnxruntime") is not None and find_spec("tokenizers") is not None
    and all((model_directory() / name).is_file() for name in ASSETS)
)


@skipUnless(MODEL_INSTALLED, "Install the optional embedding runtime and verified model assets.")
class MiniLMTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.runtime = EmbeddingRuntime()

    def test_real_financial_text_on_cpu(self):
        for name in ASSETS:
            verify_asset(model_directory() / name, name)
        reference = self.runtime.embed("Monthly grocery spending was ₹2,480.75.")
        related = self.runtime.embed("How much did I spend on groceries this month?")
        different = self.runtime.embed("A train crosses a railway bridge near the ocean.")
        self.assertEqual(self.runtime._model.session.get_providers(), [CPU_PROVIDER])
        for vector in (reference, related, different):
            self.assertEqual(len(vector), DIMENSIONS)
            self.assertTrue(all(isfinite(value) for value in vector))
            self.assertAlmostEqual(sqrt(sum(value ** 2 for value in vector)), 1.0, places=6)

        def cosine(first, second):
            return sum(left * right for left, right in zip(first, second))

        self.assertGreater(cosine(reference, related), cosine(reference, different))
        self.assertEqual(reference, self.runtime.embed("Monthly grocery spending was ₹2,480.75."))

    def test_token_limit_caps_long_documents(self):
        prefix = "expense " * 300
        self.assertEqual(self.runtime.embed(prefix + "cash"), self.runtime.embed(prefix + "bank"))
        self.assertEqual(self.runtime._model.tokenizer.truncation["max_length"], 256)


class EmbeddingAPITests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        database = self.directory / "finance.sqlite3"
        initialize(database)
        self.ledger = FinanceService(database)

    def client(self, embedding_runtime):
        app = create_app(self.ledger, embedding_runtime=embedding_runtime)
        return AsyncClient(transport=ASGITransport(app=app), base_url="http://127.0.0.1")

    @skipUnless(MODEL_INSTALLED, "Install the optional embedding runtime and verified model assets.")
    async def test_actual_http_response(self):
        async with self.client(EmbeddingRuntime()) as client:
            outcome = await client.post("/api/embeddings", json={"text": "Paid the monthly electricity bill."})
        self.assertEqual(outcome.status_code, 200, outcome.text)
        data = outcome.json()
        self.assertEqual((data["dimensions"], data["provider"]), (DIMENSIONS, CPU_PROVIDER))
        self.assertEqual(len(data["embedding"]), DIMENSIONS)
        self.assertTrue(all(isfinite(value) for value in data["embedding"]))

    async def test_input_validation_and_missing_model(self):
        runtime = EmbeddingRuntime(self.directory / "missing")
        self.assertIsNone(runtime._model)
        async with self.client(runtime) as client:
            for payload in ({"text": "   "}, {"text": 123}, {"text": "a" * 4097},
                            {"text": "Budget", "model_path": "anything"}):
                result = await client.post("/api/embeddings", json=payload)
                self.assertEqual(result.status_code, 422)
            self.assertIsNone(runtime._model)
            with patch("core.embeddings._MiniLM", side_effect=FileNotFoundError("private path")):
                result = await client.post("/api/embeddings", json={"text": "Monthly income"})
            self.assertEqual(result.status_code, 503)
            self.assertEqual(result.json()["error"]["code"], "embedding_unavailable")
            self.assertNotIn("private path", result.text)
            self.assertEqual((await client.get("/api/profile")).status_code, 200)

    async def test_overlapping_requests_are_rejected_and_ledger_stays_available(self):
        started, release = Event(), Event()

        class SlowModel:
            def encode(self, text):
                started.set()
                if not release.wait(6):
                    raise RuntimeError("The test did not release the embedding gate.")
                return [1.0] + [0.0] * (DIMENSIONS - 1)

        runtime = EmbeddingRuntime(self.directory)
        with patch("core.embeddings._MiniLM", return_value=SlowModel()) as load_model:
            async with self.client(runtime) as client:
                first = asyncio.create_task(client.post("/api/embeddings", json={"text": "First expense"}))
                try:
                    self.assertTrue(await asyncio.to_thread(started.wait, 4))
                    repeat = await client.post("/api/embeddings", json={"text": "Second expense"})
                    self.assertEqual(repeat.status_code, 429)
                    self.assertEqual(repeat.headers["Retry-After"], "1")
                    self.assertEqual(repeat.json()["error"]["code"], "embedding_busy")
                    profile = await client.get("/api/profile")
                    self.assertEqual(profile.json()["display_name"], "My Finance")
                finally:
                    release.set()
                    response = await first
                self.assertEqual(response.status_code, 200)
                after = await client.post("/api/embeddings", json={"text": "Third expense"})
                self.assertEqual(after.status_code, 200)
                load_model.assert_called_once()
