# Windows setup and daily operation

The validated environment was Windows 11 x64, Python 3.14.7, Node.js 24.19.0, npm 11.17.0, Microsoft Edge, and Ollama 0.40.21. Use `D:\Smart-Finance-AI` as the project root. Keep the web servers on `127.0.0.1` and run FastAPI with one worker.

## First installation

Open PowerShell. Create the virtual environment only if it is missing. Activation is optional when using its Python executable directly. If the PowerShell execution policy blocks activation, use the explicit interpreter in the commands below.

```powershell
Set-Location 'D:\Smart-Finance-AI'
if (-not (Test-Path .\.venv\Scripts\python.exe)) {
    py -3.14 -m venv .venv
}
. .\.venv\Scripts\Activate.ps1
```

Install the existing pinned stack with project caches and temporary downloads on D. The knowledge requirements include the core and embedding requirements.

```powershell
Set-Location 'D:\Smart-Finance-AI'
$env:TEMP = Join-Path $PWD '.venv'
$env:TMP = $env:TEMP
$env:npm_config_cache = Join-Path $PWD '.venv\npm-cache'
& .\.venv\Scripts\python.exe -B -m pip install --no-cache-dir --only-binary=:all: -r requirements-knowledge.txt
npm.cmd --prefix frontend ci
```

On a new installation, initialize the ledger only if you want a new profile and the ledger is missing. When recovering existing records, follow the [restore guide](backup-restore.md) before starting the API. An empty ledger has the starter profile, accounts, and categories.

```powershell
if (-not (Test-Path 'D:\Smart-Finance-AI\database\smart_finance.sqlite3')) {
    & .\.venv\Scripts\python.exe -B -m database.initialize
}
```

### MiniLM on D for new setups

The current runtime builds the asset path from `LOCALAPPDATA`. Set it only in a dedicated backend PowerShell window to place fresh project assets under `D:\Smart-Finance-AI\runtime\SmartFinanceAI\models\all-MiniLM-L6-v2\1110a243fdf4706b3f48f1d95db1a4f5529b4d41`. Run the downloader in that same window. The pinned ONNX graph and tokenizer are checked on download and before use. Keep the same process-local setting in subsequent backend windows. Close the dedicated window when finished.

```powershell
Set-Location 'D:\Smart-Finance-AI'
$env:LOCALAPPDATA = 'D:\Smart-Finance-AI\runtime'
& .\.venv\Scripts\python.exe -B -m scripts.fetch_embedding_model
```

For the validated existing install, leave `LOCALAPPDATA` at its normal Windows value to reuse the two previously verified assets under `%LOCALAPPDATA%\SmartFinanceAI\models`. This release has no dedicated MiniLM path setting.

### Ollama on D for new setups

Use the official [Ollama Windows installer](https://ollama.com/download/windows). To choose a D-drive install location, place the installer on D and use the official `/DIR` option. Existing installations can keep their current executable and model store. If `ollama` is unavailable in the current shell, reopen PowerShell or invoke the executable by its full path.

```powershell
& 'D:\Smart-Finance-AI\OllamaSetup.exe' '/DIR=D:\Smart-Finance-AI\tools\Ollama'
```

For a new D-drive model store, quit any Ollama tray instance first. In a dedicated PowerShell window, set the server variables below and start Ollama. Keeping the server in that window makes the configuration process-local. Use the existing Ollama executable path instead if it was installed elsewhere. [Ollama Windows paths](https://docs.ollama.com/windows) · [Local-only mode](https://docs.ollama.com/faq#how-do-i-disable-ollamas-cloud-features)

```powershell
$env:OLLAMA_HOST = '127.0.0.1:11434'
$env:OLLAMA_MODELS = 'D:\Smart-Finance-AI\runtime\ollama-models'
$env:OLLAMA_NO_CLOUD = '1'
$env:TEMP = 'D:\Smart-Finance-AI\.venv'
$env:TMP = $env:TEMP
& 'D:\Smart-Finance-AI\tools\Ollama\ollama.exe' serve
```

From a second window, check the existing inventory. Only pull the exact model if missing. For Ollama already installed with models, keep its current storage configuration so this check can find them.

```powershell
$ollama = 'D:\Smart-Finance-AI\tools\Ollama\ollama.exe'
$tag = 'llama3.2:3b-instruct-q4_K_M'
$inventory = Invoke-RestMethod 'http://127.0.0.1:11434/api/tags'
if ($tag -notin $inventory.models.name) { & $ollama pull $tag }
Invoke-RestMethod 'http://127.0.0.1:11434/api/version'
```

## Daily startup

1. **Ollama.** Start the local server if you want general knowledge answers. Check `http://127.0.0.1:11434/api/tags` for the required model. If using the dedicated D-drive setup, start Ollama with the same variables.
2. **FastAPI.** Open a backend PowerShell window. If MiniLM was installed in the dedicated D-drive location, set `LOCALAPPDATA` as shown earlier in this same window. The startup command disables Uvicorn's access log so transaction search terms in query strings stay out of it.

```powershell
Set-Location 'D:\Smart-Finance-AI'
& .\.venv\Scripts\python.exe -B -m uvicorn api.main:app --host 127.0.0.1 --port 8000 --workers 1 --no-access-log
```

3. **React.** Open a different PowerShell window.

```powershell
Set-Location 'D:\Smart-Finance-AI'
npm.cmd --prefix frontend run dev
```

Open [the app](http://127.0.0.1:5173) and [the API docs](http://127.0.0.1:8000/docs). ChromaDB opens on the first knowledge request and persists under `D:\Smart-Finance-AI\data\chromadb`. The collection starts empty on a fresh setup. Index approved text with the [knowledge API](local-knowledge.md).

### Check the updated chat

1. Ask **“How much did I spend from 2026-12-01 to 2026-12-10?”** in AI Chat. Choose dates with activity in your own ledger. Both dates are included in the total.
2. Follow with **“What about groceries?”** to keep the same dates and narrow to that expense category. A follow-up like **“And last month?”** after a single-month report uses that report’s month as its reference.
3. Ask a general question covered by an approved indexed document. Confirm the answer displays the source title, reference, and excerpt. Start Ollama for this check. Ledger figures come from SQLite and are available with Ollama unloaded.
4. Keep the installed app on loopback. To test failure or recovery behavior, use [disposable test data](#test-and-build) and a separate knowledge collection. See the [chat API contract](api.md#ai-chat).

### Configuration

| Setting | Scope and default |
| --- | --- |
| `SMART_FINANCE_DATABASE` | Optional absolute path to an already initialized SQLite ledger. Default is `database\smart_finance.sqlite3` under the project root. |
| `SMART_FINANCE_RAG_MIN_SIMILARITY` | Optional backend value from 0 to 1. Default `0.35`. |
| `frontend\.env.local` | Copy `frontend\.env.example` if needed. `VITE_API_URL` defaults to `http://127.0.0.1:8000/api`. Restart Vite after changes. Rebuild to change the value in a production bundle. |
| `LOCALAPPDATA` | MiniLM asset base. Change only in the dedicated D-drive backend shell if following that setup. |
| `OLLAMA_HOST`, `OLLAMA_MODELS`, `OLLAMA_NO_CLOUD` | Ollama server settings. FastAPI talks to `127.0.0.1:11434`. |
 
The API permits the React origins `http://127.0.0.1:5173` and `http://localhost:5173`. Use one of those exact frontend origins even if you change the API port.

## Test and build

From the root, install the pinned test requirements when setting up testing for the first time. Browser tests use the installed Edge browser. Stop your regular Vite server before running the verification commands in the [README](../README.md#verification).

```powershell
& .\.venv\Scripts\python.exe -B -m pip install --no-cache-dir --only-binary=:all: -r requirements-test.txt
```

The Python and browser suites create disposable SQLite ledgers. Knowledge integration tests use a separate ChromaDB directory. Reuse the installed Edge browser. To preview the production build, start FastAPI as above, build the frontend, then run the following with the development frontend stopped.

```powershell
npm.cmd --prefix frontend exec -- vite preview --host 127.0.0.1 --port 5173 --strictPort
```

## Troubleshooting

| Symptom | Check |
| --- | --- |
| Browser cannot reach the API | Confirm `/api/profile` responds at `http://127.0.0.1:8000`. Check the requested API origin and `VITE_API_URL`. |
| API reports the ledger is unavailable | Check the file and `SMART_FINANCE_DATABASE`. If the missing file held existing records, restore it before startup. |
| Ollama command unavailable or API offline | Use its full executable path. Check the tray or server window and `/api/version` on port 11434. Quit an existing instance before starting one with different settings. |
| MiniLM unavailable | Verify the backend shell's `LOCALAPPDATA` and the two pinned files at that path. The downloader validates existing files. |
| No knowledge answer or source | Check that approved passages were indexed, then test semantic search. An empty collection and questions without supporting passages return insufficient context. |
| Chat asks for clarification | Use ordered ISO dates for ranges of up to 366 days. Choose a single reporting month for a budget and an exact recorded category or account name when needed. |
| Follow-up lost its period | Ask the earlier question in the same open chat, or repeat the dates. Reloading or leaving AI Chat clears the view’s conversation context. |
| Busy or low-memory response | Wait for indexing or generation to finish. Stop a resident model with `ollama stop llama3.2:3b-instruct-q4_K_M` if you need RAM for bulk indexing. Close unnecessary memory-heavy applications before a cold AI request. |
| Port already in use | Stop the previous development, preview, or test server in its own window before launching another. |
