# Local knowledge search

Smart Finance AI stores approved knowledge passages in the embedded ChromaDB collection `financial-knowledge` under `D:\Smart-Finance-AI\data\chromadb`. The collection stores document IDs, text, metadata, and MiniLM vectors. Account and ledger data continue to live in the existing SQLite financial database. Keep private transaction notes and audit data outside the knowledge collection.

## Setup

Follow the [Windows setup guide](windows-setup.md). The pinned knowledge requirements include ChromaDB 1.5.9, the embedding runtime, and the core requirements.

The first knowledge request opens the store. Empty searches leave the embedding model unloaded. Use one backend worker so all knowledge operations share the same embedding gate and document-write lock.

## API

| Method and path | Behavior |
| --- | --- |
| `POST /api/knowledge/documents` | Create with `id`, `content`, and optional `metadata`. An existing ID or exact trimmed content returns 409. |
| `GET /api/knowledge/documents/{id}` | Retrieve the stored content and metadata. |
| `PUT /api/knowledge/documents/{id}` | Replace content and metadata. A missing ID returns 404. |
| `DELETE /api/knowledge/documents/{id}` | Delete a document and its vector. A missing ID returns 404. |
| `POST /api/knowledge/search` | Search with `{"query":"monthly budget","limit":5}`. Returns the closest matches first. |

Documents and queries accept up to 4,096 characters. Chunk long documents into short passages so they fit MiniLM's 256-token input. Metadata values can be text, booleans, or finite numbers. Search returns cosine distance and similarity (`1 - distance`). Closer matches have lower distance. An empty store returns `{"results":[]}`, a blank query returns 422, and an occupied embedding slot returns 429 with a retry hint.

### Add and search one approved passage

```powershell
$base = 'http://127.0.0.1:8000/api/knowledge'
$document = @{
    id = 'budget-monthly-reset'
    content = 'Monthly budgets start fresh each month. Unused budget does not carry forward.'
    metadata = @{ title = 'Monthly budget rules'; source = 'Smart Finance AI database design' }
} | ConvertTo-Json -Depth 4
Invoke-RestMethod "$base/documents" -Method Post -ContentType 'application/json' -Body $document

$search = @{ query = 'Do unused monthly budgets roll over?'; limit = 3 } | ConvertTo-Json
Invoke-RestMethod "$base/search" -Method Post -ContentType 'application/json' -Body $search
```

Embedded ChromaDB uses the local `PersistentClient` with telemetry disabled and vectors supplied by MiniLM. Keep the storage directory private and write access limited to the local application user. Ollama stays independent and can remain unloaded during indexing and search. See the [backup guide](backup-restore.md) for storage recovery.
