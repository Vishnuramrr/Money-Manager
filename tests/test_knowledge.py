"""Exercise embedded Chroma storage and the local knowledge HTTP API."""

from importlib.util import find_spec
from math import isfinite
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase, TestCase, skipUnless

from httpx import ASGITransport, AsyncClient

from api.main import create_app
from core.embedding_assets import ASSETS, model_directory
from core.embeddings import EmbeddingBusy, EmbeddingRuntime
from core.finance_service import FinanceService
from core.knowledge import CONTENT_HASH, KnowledgeStore
from database.initialize import initialize

CHROMA_INSTALLED = find_spec("chromadb") is not None
MODEL_INSTALLED = all((model_directory() / name).is_file() for name in ASSETS)


def fake_embed(_):
    return [1.0, 0.0]


@skipUnless(CHROMA_INSTALLED, "Install requirements-knowledge.txt for Chroma tests.")
class KnowledgeStoreTests(TestCase):
    def test_initialization_is_lazy_and_does_not_embed_for_empty_index(self):
        with TemporaryDirectory(ignore_cleanup_errors=True) as directory:
            path = Path(directory) / "index"
            store = KnowledgeStore(path)
            self.assertFalse(path.exists())

            def fail(_):
                self.fail("An empty collection must not load the embedder.")

            self.assertEqual(store.search("budget", 5, fail), [])
            self.assertTrue((path / "chroma.sqlite3").is_file())
            self.assertIsNone(store._collection.configuration["embedding_function"])
            self.assertEqual(store._collection.configuration["hnsw"]["space"], "cosine")

    def test_persists_after_writing_process_exits_and_reopening(self):
        with TemporaryDirectory(ignore_cleanup_errors=True) as directory:
            path = Path(directory) / "restart"
            writer = """
from pathlib import Path
from sys import argv
from core.knowledge import KnowledgeStore

def vector(_):
    return [1.0, 0.0]

store = KnowledgeStore(Path(argv[1]))
store.add("spending", "Track purchases weekly.", {"source": "help"}, vector)
store.add("archive", "Archive inactive accounts.", {}, vector)
store.update("spending", "Track purchases monthly.", {"source": "guide"}, vector)
store.delete("archive")
"""
            subprocess.run([sys.executable, "-B", "-c", writer, str(path)], check=True,
                           cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True, timeout=30)
            store = KnowledgeStore(path)
            self.assertEqual(store.get("spending")["metadata"], {"source": "guide"})
            results = store.search("spending", 10, fake_embed)
            self.assertEqual([(row["id"], row["content"]) for row in results],
                             [("spending", "Track purchases monthly.")])


@skipUnless(CHROMA_INSTALLED, "Install requirements-knowledge.txt for Chroma tests.")
class KnowledgeAPITests(IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temp = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(temp.cleanup)
        directory = Path(temp.name)
        ledger = directory / "finance.sqlite3"
        initialize(ledger)
        self.store = KnowledgeStore(directory / "index")
        self.ledger = FinanceService(ledger)

    def client(self, embedder):
        app = create_app(self.ledger, embedding_runtime=embedder, knowledge_store=self.store)
        return AsyncClient(transport=ASGITransport(app=app), base_url="http://127.0.0.1/api/knowledge/")

    async def test_document_lifecycle_and_duplicate_rejection(self):
        class Fake:
            embed = staticmethod(fake_embed)

        async with self.client(Fake()) as client:
            first = {"id": "budgets", "content": "Monthly budgets reset.", "metadata": {"source": "rules", "retired": True}}
            other = {"id": "cash", "content": "Cash account guide"}
            self.assertEqual((await client.post("documents", json=first)).status_code, 201)
            self.assertEqual((await client.post("documents", json=other)).status_code, 201)
            for duplicate in ({**first, "content": "Different text"}, {**first, "id": "duplicate", "content": " Monthly budgets reset. "}):
                response = await client.post("documents", json=duplicate)
                self.assertEqual(response.status_code, 409)
                self.assertEqual(response.json()["error"]["code"], "document_conflict")
            self.assertEqual((await client.put("documents/budgets", json={"content": other["content"]})).status_code, 409)
            updated = {"content": "Category budgets reset monthly.", "metadata": {"revision": 2, "current": True}}
            self.assertEqual((await client.put("documents/budgets", json=updated)).status_code, 200)
            current = await client.get("documents/budgets")
            self.assertEqual(current.json(), {"id": "budgets", **updated})
            self.assertEqual((await client.delete("documents/budgets")).status_code, 204)
            self.assertEqual((await client.get("documents/budgets")).status_code, 404)
            self.assertEqual((await client.delete("documents/budgets")).status_code, 404)
            self.assertEqual((await client.put("documents/missing", json=updated)).status_code, 404)
            self.assertEqual((await client.post("documents", json={"id": "fresh", **updated})).status_code, 201)

    async def test_invalid_payloads_and_empty_collection(self):
        class NoEmbedding:
            def embed(self, _):
                raise AssertionError("Validation must not start inference.")

        async with self.client(NoEmbedding()) as client:
            for body in ({"query": " "}, {"query": 5}, {"query": "x" * 4097},
                         {"query": "budget", "limit": 0}, {"query": "budget", "limit": 21},
                         {"query": "budget", "model": "untrusted"}):
                answer = await client.post("search", json=body)
                self.assertEqual(answer.status_code, 422, answer.text)
            for metadata in ({CONTENT_HASH: "overridden"}, {"a": {"nested": True}}):
                answer = await client.post("documents", json={"id": "blocked", "content": "Text", "metadata": metadata})
                self.assertEqual(answer.status_code, 422, answer.text)
            result = await client.post("search", json={"query": "grocery budget"})
            self.assertEqual(result.status_code, 200)
            self.assertEqual(result.json(), {"results": []})

    async def test_existing_embedding_contention_is_respected(self):
        class Busy:
            def embed(self, _):
                raise EmbeddingBusy("An embedding request is already running.")

        self.store.add("cash", "Cash and bank transfers", {}, fake_embed)
        async with self.client(Busy()) as client:
            result = await client.post("search", json={"query": "transfers"})
            self.assertEqual(result.status_code, 429)
            self.assertEqual(result.headers["retry-after"], "1")
            self.assertEqual(result.json()["error"]["code"], "embedding_busy")
            result = await client.post("documents", json={"id": "busy", "content": "Another document"})
            self.assertEqual(result.status_code, 429)
            self.assertEqual((await client.get("documents/busy")).status_code, 404)

    @skipUnless(MODEL_INSTALLED, "Install the verified MiniLM model for real semantic search.")
    async def test_real_minilm_semantic_search_and_response_contract(self):
        documents = [
            {"id": "food", "content": "Track grocery purchases and review the monthly food budget.", "metadata": {"source": "help"}},
            {"id": "transfer", "content": "Move money from a bank account into cash using an account transfer."},
            {"id": "backup", "content": "Export a backup copy and keep it in safe storage."},
        ]
        async with self.client(EmbeddingRuntime()) as client:
            for document in documents:
                response = await client.post("documents", json=document)
                self.assertEqual(response.status_code, 201, response.text)
            response = await client.post("search", json={"query": "How much should I budget for groceries?", "limit": 2})
            self.assertEqual(response.status_code, 200, response.text)
            results = response.json()["results"]
            self.assertEqual(len(results), 2)
            self.assertEqual(results[0]["id"], "food")
            self.assertEqual(results[0]["metadata"], {"source": "help"})
            self.assertEqual(set(results[0]), {"id", "content", "metadata", "distance", "similarity"})
            self.assertLessEqual(results[0]["distance"], results[1]["distance"])
            for row in results:
                self.assertTrue(isfinite(row["distance"]))
                self.assertAlmostEqual(row["similarity"], 1.0 - row["distance"])
