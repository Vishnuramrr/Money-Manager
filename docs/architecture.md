# Architecture

```mermaid
flowchart TD
  Browser["React and Vite on loopback 5173"] --> API["FastAPI on loopback 8000"]
  API --> Finance["FinanceService and scoped SQLite queries"]
  Finance --> Ledger["SQLite ledger and audit history"]
  API --> Chat["Chat router"]
  Chat --> Finance
  Chat --> Retrieval["Knowledge retrieval and source validation"]
  Retrieval --> MiniLM["MiniLM INT8 ONNX on CPU"]
  Retrieval --> Chroma["Embedded ChromaDB financial-knowledge"]
  Retrieval --> Ollama["Ollama Llama 3.2 3B on loopback 11434"]
```

- **Frontend.** Dashboard, Accounts, Transactions, Budgets, AI Chat, and Settings share the local API client. The dashboard and chat use route-level loading. Chat context stays in React memory and is lost when leaving the page or reloading.
- **Authoritative data.** `api/routes/ledger.py` and `api/routes/dashboard.py` call `core/finance_service.py`. Database modules validate ownership for the internally selected profile and preserve the approved transaction audit behavior. SQLite stores integer paise. Transfers move balances and are excluded from income and expenses. Voided transactions stay in the audit history and are excluded from active calculations. See [database design](database-design.md).
- **Deterministic chat.** `core/finance_chat_query.py` resolves supported questions and periods. `core/ai_finance.py` assembles ledger answers with exact amounts and reporting dates. Those answers bypass embeddings, ChromaDB, and Ollama.
- **Knowledge chat.** `core/rag.py` uses the CPU MiniLM runtime, the embedded Chroma collection, and a fixed local Ollama client. Ollama selects candidate excerpt IDs. The server verifies them and uses the stored text for the answer and references. The model has no ledger write tools. See the [workflow](local-rag.md).
- **Storage and resource isolation.** ChromaDB persists independently under `data/chromadb`. FastAPI starts without loading the index or either model. Run a single backend worker so the embedding slot, indexing gate, and generation lock coordinate within one process.
- **Trust boundary.** The validated setup is one local user on loopback. The API checks browser write origins and validates request fields. An authenticated deployment would need a separate design. General knowledge documents are user-managed through the API and remain untrusted input.

[Setup and configuration](windows-setup.md) · [API reference](api.md) · [Known limitations](known-limitations.md)

## Final validation

The Windows 11 validation used a small disposable ledger and knowledge collection, the built frontend, and a single FastAPI worker. Python and React tests passed (83 and 9). The production build, backend and frontend startup, pinned MiniLM asset checks, and installed dependency checks passed. An offline file-copy drill recovered both disposable stores and verified the restored ledger and a retrieved knowledge source.

| Observation | Result |
| --- | ---: |
| Available RAM before the test servers | 4,532 MiB |
| FastAPI and frontend preview, model runtimes idle | 4,324 MiB free |
| ChromaDB opened before MiniLM loaded | 4,298 MiB free |
| After loading MiniLM | 4,228 MiB free |
| After cold Ollama response | 2,124 MiB free |
| Peak sampled system RAM | 13,824 MiB used, 2,068 MiB free |
| Dashboard API and ledger chat | 15.27 ms and 12.15 ms median |
| First MiniLM embedding and semantic search | 262.91 ms cold and 29.08 ms median, respectively |
| Ollama knowledge response | 8.00 s cold, 2.09 s warm |

RAM figures are system-wide snapshots, so the differences include Windows background activity. HTTP medians use 12 requests. The local model used a 2,048-token context and only one model was resident. Production ledger, schema, FinanceService, and ChromaDB hashes matched before and after validation. See [known limitations](known-limitations.md) for the ChromaDB foreign-key observation.
