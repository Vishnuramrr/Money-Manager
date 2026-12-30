# Local embeddings

The finance API can generate 384-dimensional embeddings for individual pieces of text. It loads a CPU-only ONNX model on demand. The embedding endpoint does not read the finance database, call Ollama, or contact a remote service. Ollama remains a separate local service for text generation.

## Setup and model assets

Follow [Windows setup](windows-setup.md#minilm-on-d-for-new-setups) to install the runtime and download the assets if needed. The [official model repository](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2/tree/1110a243fdf4706b3f48f1d95db1a4f5529b4d41) is pinned to `1110a243fdf4706b3f48f1d95db1a4f5529b4d41`. Asset verification uses the published SHA-256 for `model_quint8_avx2.onnx` and Git blob ID for `tokenizer.json`. The API verifies them again before loading.

Keep FastAPI at one worker. The embedding service keeps one session in memory and allows one request in that worker at a time. A second request receives HTTP 429 with a one-second retry hint. The session uses CPU execution and at most two ONNX intra-operation threads. The runtime defaults OpenBLAS to one thread before importing NumPy unless the host has set its own value.

## Generate an embedding

```powershell
$body = @{ text = 'Monthly grocery spending was INR 2480.75.' } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:8000/api/embeddings' -ContentType 'application/json' -Body $body |
    Select-Object model, dimensions, provider
```

One request accepts up to 4,096 characters. The tokenizer caps inputs at 256 tokens including special tokens. For documents, split text into shorter passages before embedding. The API applies attention-mask mean pooling and L2 normalization to the model's token outputs.

## Prepare a document index

Save approved document passages in UTF-8 JSON Lines format. Each line contains an ID and a single passage.

```json
{"id":"help-budget-1","text":"Overall budgets reset at the beginning of every month."}
{"id":"help-transfer-1","text":"Transfers move money between accounts without counting as spending."}
```

For bulk processing, unload the Llama model and run the following command with FastAPI active. Each line is sent to the local endpoint sequentially and the resulting vector is written to standard output. This exports vectors for inspection. Use the document API to populate the actual ChromaDB collection.

```powershell
ollama stop llama3.2:3b-instruct-q4_K_M
& .\.venv\Scripts\python.exe -B -m scripts.embed_documents 'D:\Smart-Finance-AI\passages.jsonl' > 'D:\Smart-Finance-AI\vectors.jsonl'
```

Keep private transaction notes and audit records outside document inputs. See the [knowledge guide](local-knowledge.md) for persistence and semantic search.
