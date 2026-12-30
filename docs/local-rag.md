# Local financial chat

Use the [Windows startup instructions](windows-setup.md#daily-startup). FastAPI uses one worker, MiniLM runs on CPU, and the local Ollama client uses `llama3.2:3b-instruct-q4_K_M`. Both models load on demand.

## Request

```powershell
$body = @{ question = 'Do unused monthly budgets roll over?' } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:8000/api/ai/chat' -ContentType 'application/json' -Body $body
```

The question is limited to 600 characters. The optional `conversation_context` array accepts up to four recent `user` or `assistant` turns with at most 500 characters each. For a single-month ledger result, the UI sends the returned `metadata.reporting_month` and `metadata.ledger_question` together on the assistant turn, with a short placeholder in `content`. For example, “And last month?” after January 2090 selects December 2089. Knowledge prompts exclude prior turns identified as ledger reports. The server keeps no chat history.

Responses have `status`, `answer`, `sources`, and `metadata`. The metadata identifies `answer_kind` as `ledger`, `knowledge`, or `clarification`. Ledger responses expose exact `amount_minor` strings and their periods. Knowledge responses can include source IDs, quotes, cosine similarity, and selected source metadata.

- **Personal ledger questions** use FinanceService directly. Ask for monthly income, expenses, net savings, balances, cash flow, overall budgets, spending by category, or the largest expenses. Comparison questions accept two named months or wording such as “Compare my income with last month.” A plain trend uses the current month and the two preceding months. An explicit “last N months” trend uses two to six completed calendar months. The finance service supplies exact recorded amounts as integer paise strings. The user profile is resolved internally and ledger rows stay out of the Ollama prompt.
- **Category and savings definitions.** “Food” uses recorded Groceries and Dining categories, along with a category named Food when present. The response names the categories it used. Net savings means recorded income minus recorded expenses, excluding transfers. Ask for a top list of one to ten active expense entries. The ranking reads up to 2,000 entries for one month and asks you to use Transactions if that cap would prevent an exact result.
- **Knowledge questions** search the existing document collection and filter by cosine similarity. The default threshold is `0.35`. Set `SMART_FINANCE_RAG_MIN_SIMILARITY` on the app process to choose a value between 0 and 1. The retriever expands a small set of recognized phrases and searches once. It combines cosine similarity with term overlap, filters weak matches when a clearly stronger source exists, and removes duplicate passages and sentences before selecting a capped evidence set. The model selects numbered source sentences. The API validates the IDs and renders those sentences and citations from the stored text. Published similarity values come from ChromaDB. Retrieved passages remain attributable to their source documents.
- **Missing support** returns HTTP 200 with `insufficient_context`, or `clarification_required` for unsupported ledger scopes. Empty or irrelevant knowledge results skip inference. The production collection remains available for approved documents through the [knowledge API](local-knowledge.md).

## Resource limits

The knowledge assistant uses a 2,048-token context and up to 180 generated tokens per request. One chat can generate at a time. Knowledge index changes wait until generation finishes. Generation reserves the existing embedding slot, so bulk embedding requests receive HTTP 429 and can retry.

Generation requires at least 2,560 MiB of available system RAM when loading the model and 512 MiB when reusing a resident 2K session. A successful model call reports available memory before and after generation. The model can remain warm for 90 seconds and is unloaded early when measured free memory falls below the warm floor. The Ollama client uses a bounded local request and does not pull models.

HTTP 429 indicates contention. HTTP 502 indicates invalid model output or another generation failure. HTTP 503 indicates an unavailable local service, missing model, or insufficient memory. HTTP 504 indicates a model timeout. The API supports month-level ledger reports and extractive knowledge answers. For unsupported questions and the boundaries of the dashboard reports, see [known limitations](known-limitations.md).
