# Local API reference

Base URL `http://127.0.0.1:8000/api`. FastAPI provides the complete request and response schemas at [Swagger UI](http://127.0.0.1:8000/docs) and [OpenAPI JSON](http://127.0.0.1:8000/openapi.json).

| Area | Endpoints relative to the base URL |
| --- | --- |
| Profile | `GET /profile` |
| Dashboard | `GET /dashboard` and `GET /dashboard/{view}` for `cash-flow`, `balances`, `categories`, `recent-transactions`, and `budget-status` |
| Accounts | `GET /accounts`, `POST /accounts`, `GET /accounts/{id}`, `PATCH /accounts/{id}`, `POST /accounts/{id}/archive` |
| Categories | `GET /categories/{kind}` with `income` or `expense` |
| Transactions | `GET /transactions`, `GET /transactions/{id}`, `POST /transactions/income`, `POST /transactions/expense`, `POST /transactions/transfer`, `PUT /transactions/{id}`, `POST /transactions/{id}/void` |
| Budgets | `GET /budgets`, `GET /budgets/summary`, `POST /budgets`, `PATCH /budgets/{id}`, `POST /budgets/{id}/archive` |
| Local embeddings and knowledge | `POST /embeddings`, `POST /knowledge/documents`, `GET·PUT·DELETE /knowledge/documents/{id}`, `POST /knowledge/search` |
| Financial AI Chat | `POST /ai/chat` |

## Financial conventions

- Send rupees as decimal JSON strings such as `"12.50"`. Response amounts ending in `_minor` are integer paise encoded as strings or `null` when unset. Use `YYYY-MM-01` for reporting months and `YYYY-MM-DD` for transaction dates.
- Transaction history supports `start`, `end`, `kind`, `account_id`, `category_id`, `void_status`, `search`, `sort`, `limit`, and `cursor`. Search matches descriptions, notes, account names, and category names. Reuse `next_cursor` with the same filters and sort.
- Transaction corrections and voiding require the last known revision. Transaction creation accepts an optional `Idempotency-Key` header.
- The server selects the local profile. Requests do not carry an acting user ID.
- Errors return `error.code` and `error.message`. Validation errors may include `error.fields`. Empty chat evidence is a successful HTTP response with `status: "insufficient_context"`. See [AI chat statuses and context](local-rag.md#request).

## AI Chat

Send `POST /api/ai/chat` with a nonblank `question` of up to 600 characters. Ledger questions can use a reporting month, a specific date, an inclusive date range of up to 366 days, or relative periods such as today, last week, and month-to-date. Relative periods use the profile’s local date. Budgets and month-over-month comparisons use reporting months. A dated balance uses one as-of date. Internal transfer totals are separate from income and expenses.

- Responses contain `status`, `answer`, `sources`, and `metadata`. A ledger answer identifies `metadata.answer_kind` as `ledger` and returns exact integer paise strings in `metadata.ledger_facts[].amount_minor`. For a date range, the answer text contains the full range. `reporting_month` gives a month anchor and should not be used as the range end date.
- To preserve a ledger range or month across turns, send up to four prior `conversation_context` turns. Each has `role` (`user` or `assistant`) and `content` of up to 500 characters. When the preceding ledger answer includes both `metadata.ledger_question` and `metadata.reporting_month`, copy those fields onto its assistant turn. A short neutral placeholder is sufficient for assistant `content`. Multi-month comparisons can require an explicit date in the next question.
- A knowledge answer can include source IDs, verified quotations, cosine similarity, and source metadata. Ledger answers have no knowledge citations and do not call Ollama.
- HTTP 200 may carry `ok`, `insufficient_context`, or `clarification_required`. Inspect the status before rendering figures or sources. Invalid request fields return 422. A busy model or embedding slot can return 429. An unusable generation can return 502, an unavailable service or low memory 503, and an Ollama timeout 504.

### Date-range and follow-up example

```powershell
$chat = 'http://127.0.0.1:8000/api/ai/chat'
$question = 'How much did I spend from 2026-12-01 to 2026-12-10?'
$first = Invoke-RestMethod $chat -Method Post -ContentType 'application/json' -Body (
    @{ question = $question } | ConvertTo-Json
)
if ($first.status -eq 'ok' -and $first.metadata.ledger_question -and $first.metadata.reporting_month) {
    $followup = @{
        question = 'What about groceries?'
        conversation_context = @(
            @{
                role = 'user'
                content = $question
            }
            @{
                role = 'assistant'
                content = 'A ledger report was shown.'
                ledger_question = $first.metadata.ledger_question
                reporting_month = $first.metadata.reporting_month
            }
        )
    }
    Invoke-RestMethod $chat -Method Post -ContentType 'application/json' -Body (
        $followup | ConvertTo-Json -Depth 5
    )
}
```

## Examples

```powershell
Invoke-RestMethod 'http://127.0.0.1:8000/api/profile'
Invoke-RestMethod 'http://127.0.0.1:8000/api/dashboard?month=2026-12-01'
$body = @{ question = 'What is my total income this month?' } | ConvertTo-Json
Invoke-RestMethod 'http://127.0.0.1:8000/api/ai/chat' -Method Post -ContentType 'application/json' -Body $body
```

See the [embedding contract](local-embeddings.md#generate-an-embedding) and [document CRUD and search examples](local-knowledge.md#api).


## Read-only insights and ledger backup

- `GET /api/insights?month=YYYY-MM-01` returns up to six calendar months ending in the selected month, exact income/expense totals, month-over-month spending change, optional percentage change, budget threshold alerts and expense review flags. All `*_minor` money values are decimal **strings of integer paise**, following the existing API convention. The current month is marked partial; comparisons use the full previous month. A zero previous month yields `change_percent: null`, never an invented percentage. Scheduled and voided entries are excluded. All aggregates use the existing SQL-backed FinanceService; no AI model is used.
- Expense review considers up to 5,000 most recent expenses within that six-month window. Duplicates match date/account/amount/normalized description. An unusually large expense exceeds both three times the median and median plus three median absolute deviations of at least five earlier expenses in the same category. These are review suggestions, not confirmed errors or financial advice. Up to 50 flags are returned; `review_truncated` explicitly reports either bound. Complete monthly totals are never truncated.
- Budget warning starts at exactly 80% of a positive limit; spending above the limit is an over-budget alert. No limit means no warning. A zero limit with positive spending is over budget.
- `GET /api/data/backup` returns a verified ledger ZIP with `Cache-Control: no-store`. No request body or filesystem path is accepted. It uses the application's configured ledger. Hash/integrity/foreign-key checks run before responding. Concurrent backups are rejected with the existing busy response; ledgers above 64 MB require offline backup. No restore HTTP endpoint is exposed. See `docs/backup-restore.md` for the explicit offline restore command and required shutdown.


### Category breakdown

`GET /api/dashboard/categories?month=YYYY-MM-01` keeps its existing expense breakdown response. The optional `kind=income` query returns actual income grouped by recorded category through the reporting cutoff, using the existing FinanceService range query. Zero-value categories are omitted, with descending amount and category-ID tie ordering. Scheduled, deleted and other-profile transactions are excluded using existing ledger rules. `spent_minor` remains the response field for compatibility and contains exact string paise for the selected type. Income is fetched only when its chart tab is opened; no model, embedding or knowledge-search request is needed.


### Spending trend periods

`GET /api/insights?month=YYYY-MM-01&months=6` accepts `months=1`, `3`, `6` or `12` (default `6`). The selected reporting month is the final point. Existing response fields and string-paise amounts are preserved. Monthly totals continue using the existing ledger calculation; even the one-month view retains its comparison with the preceding month. Expense-review bounds remain six months and 5,000 records independently of chart selection. The dashboard renders a daily spending area chart, with the range selector at the top right. Long ranges can be scrolled horizontally on narrow screens; selecting a point exposes exact INR figures.

The insights response also includes complete `daily_series` date/expense_minor entries for every actual date in the selected range, including zero-spend days. It excludes future and voided transactions. The dashboard defaults to one month and renders daily coloured spending peaks; the range selector retains 1/3/6/12 months. Daily totals include the first days of each month.

Daily series also includes exact `income_minor` values. The daily graph shows Income in green (#10B981, dashed line) and Expenses in red (#F43F5E, solid line), with exact totals in the legend and selected-day details. Transfers are excluded from both series.

The dashboard now uses the existing monthly `series` as grouped bars: green Income and red Expenses, with one label per month. The period selector and exact monthly totals are preserved; daily data remains available in the response.

### Knowledge answers under low memory

The Ollama RAM floors and configured model remain unchanged. If Ollama raises `InsufficientMemory`, the existing RAG endpoint can return exact excerpts from its retrieved local evidence instead. Required mechanism, privacy and numerical excerpt groups are preserved; fallback quotes also pass the existing topical/semantic validator. Missing, incomplete or irrelevant evidence still returns `insufficient_context`. Network, timeout and other generation errors retain their existing handling.

Such responses set `metadata.generation_method` to `retrieval` and `metadata.memory_limited` to `true`; Chat labels them as low-memory mode. No model-generation claim is made. Successful model selections use `generation_method: ollama`. Ledger routing runs first and remains independent of retrieval and model availability. This mode reduces the need to load the larger generative model; it does not add or change knowledge passages, embeddings, financial records or memory protection thresholds.
