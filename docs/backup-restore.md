# Backup and recovery

Back up the ledger and the entire ChromaDB directory together after a clean shutdown. Include the ledger's transaction audit history by copying the whole database file. ChromaDB stores both its SQLite metadata and vector files under `data\chromadb`, so copy the full directory.

## Shut down safely

1. Finish any open transaction edits, chat requests, and document indexing.
2. Close the app browser tab. Stop Vite and FastAPI with **Ctrl+C** in their respective windows. Stop any test server and close any SQLite or Chroma tools. The embedded Chroma client stops with FastAPI.
3. If you want to release model memory, run `ollama stop llama3.2:3b-instruct-q4_K_M` in an Ollama shell. You can also quit the tray application or stop its dedicated server. Ollama does not write the ledger or ChromaDB.
4. Confirm the active ledger path. The examples use the default. If `SMART_FINANCE_DATABASE` pointed elsewhere, substitute that exact location. If the ledger or ChromaDB SQLite file still has a `-wal`, `-shm`, or `-journal` sidecar after shutdown, pause. Preserve the files together and resolve the active writer or recovery state before making a file-only snapshot. [SQLite copying and journal rules](https://www.sqlite.org/howtocorrupt.html#backup_or_restore_while_a_transaction_is_active)

## Make a dated backup

Run this in PowerShell after shutdown. The backup directory is new and no existing file is overwritten.

```powershell
Set-Location 'D:\Smart-Finance-AI'
$ErrorActionPreference = 'Stop'
$ledger = 'D:\Smart-Finance-AI\database\smart_finance.sqlite3'
$knowledge = 'D:\Smart-Finance-AI\data\chromadb'
$chromaSqlite = Join-Path $knowledge 'chroma.sqlite3'
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$backupRoot = 'D:\Smart-Finance-AI\backups'
$backup = Join-Path $backupRoot $stamp
if (-not (Test-Path -LiteralPath $ledger -PathType Leaf)) { throw 'The active ledger is missing.' }
foreach ($storeFile in @($ledger, $chromaSqlite)) {
    foreach ($suffix in @('-wal', '-shm', '-journal')) {
        if (Test-Path -LiteralPath ($storeFile + $suffix)) { throw "SQLite sidecar present for $storeFile ($suffix)." }
    }
}
$hasKnowledge = Test-Path -LiteralPath $chromaSqlite -PathType Leaf
if (-not $hasKnowledge -and (Test-Path -LiteralPath $knowledge) -and
    (Get-ChildItem -LiteralPath $knowledge -Force | Select-Object -First 1)) {
    throw 'ChromaDB files were found without chroma.sqlite3. Verify the knowledge path before backing it up.'
}
New-Item -ItemType Directory -Path $backupRoot -Force | Out-Null
New-Item -ItemType Directory -Path $backup | Out-Null
Copy-Item -LiteralPath $ledger -Destination (Join-Path $backup 'smart_finance.sqlite3')
if ($hasKnowledge) {
    Copy-Item -LiteralPath $knowledge -Destination (Join-Path $backup 'chromadb') -Recurse
} else {
    Set-Content -LiteralPath (Join-Path $backup 'knowledge-status.txt') -Value 'No ChromaDB index existed at backup time.'
}
if (Test-Path -LiteralPath '.\frontend\.env.local') {
    Copy-Item -LiteralPath '.\frontend\.env.local' -Destination (Join-Path $backup 'frontend.env.local')
}
$hashes = Get-ChildItem -LiteralPath $backup -File -Recurse -Force | ForEach-Object {
    [pscustomobject]@{
        Path = $_.FullName.Substring($backup.Length + 1)
        SHA256 = (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash
    }
}
$hashes | Export-Csv -LiteralPath (Join-Path $backup 'sha256.csv') -NoTypeInformation
```

If ChromaDB has never opened and its directory does not exist, record that the backup has no knowledge index. Save any custom backend and Ollama settings with the backup, including the ledger override, RAG threshold, MiniLM location, and Ollama model-store location. Keep a copy of the matching source and pinned requirements when upgrading. Model assets can be recovered separately from existing verified stores. Treat the backup and any configuration as private financial data. A second protected copy on another device covers failure of the D drive.

## Verify a backup

Use the dated backup path below. The current manifest stores paths relative to the backup directory, so verification also works after copying the backup to a new location. For older manifests with absolute paths, match each recorded hash against the corresponding file in the selected backup.

```powershell
$ErrorActionPreference = 'Stop'
$backup = (Get-Item -LiteralPath 'D:\Smart-Finance-AI\backups\20261211-140000').FullName
$root = $backup.TrimEnd('\') + '\'
$rows = @(Import-Csv -LiteralPath (Join-Path $backup 'sha256.csv'))
if ($rows.Count -eq 0 -or 'smart_finance.sqlite3' -notin $rows.Path) {
    throw 'The backup manifest does not identify the ledger.'
}
foreach ($row in $rows) {
    $file = [IO.Path]::GetFullPath((Join-Path $backup $row.Path))
    if (-not $file.StartsWith($root, [StringComparison]::OrdinalIgnoreCase)) {
        throw "Invalid manifest path: $($row.Path)"
    }
    if ((Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash -ne $row.SHA256) {
        throw "SHA-256 mismatch: $($row.Path)"
    }
}
'Backup manifest verified.'
```

## Restore with a rollback copy

1. Close the app and all writers as above. Pick and verify the backup before touching live data. Match the stored SHA-256 hashes and retain the backup as a separate copy.
2. Test the backed-up ledger in a separate D-drive staging directory. Open a **staged copy** with Python's `sqlite3` using SQLite URI mode `ro`. Run `PRAGMA integrity_check`, which should return `ok`, and `PRAGMA foreign_key_check`, which should return zero rows for the finance ledger. Example using an adjusted date and path:

   ```powershell
   Set-Location 'D:\Smart-Finance-AI'
   $env:SMART_FINANCE_CHECK_DB = 'D:\Smart-Finance-AI\restore-test\smart_finance.sqlite3'
   @'
   from contextlib import closing
   from os import environ
   from pathlib import Path
   import sqlite3

   path = Path(environ["SMART_FINANCE_CHECK_DB"]).resolve()
   with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
       assert db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
       assert db.execute("PRAGMA foreign_key_check").fetchall() == []
   print("Ledger check passed.")
   '@ | & .\.venv\Scripts\python.exe -B -
   ```

3. Make a fresh pre-restore backup of the current stores. Keep that rollback copy. With all writers stopped, rename the existing ledger and entire existing ChromaDB directory to unique names. If ledger sidecars are present, pause as in the shutdown checklist. Make no direct edits to ChromaDB's internal SQLite file.
4. Copy the verified ledger to the configured ledger path. If the backup contains a ChromaDB index, copy its entire directory to `D:\Smart-Finance-AI\data\chromadb` as a new directory. Restore any saved `frontend\.env.local` or shell settings you need.
5. Start the app with the matching dependency versions. Check the expected profile, month totals, an account balance, and a known transaction. Verify a known date-range total in AI Chat and use a follow-up to confirm that the dates carry across turns. If the backup contains a known knowledge passage, search for it and check its citation in chat. If the backup records no index, keep the previously active directory in the rollback copy. FastAPI can create an empty collection on first knowledge use. Chat conversations are held in the open browser view and do not form part of either backup.
6. If verification fails, stop the servers. Rename the failed restored files out of the active paths, then return the pre-restore copies to their original locations. Keep both backup generations until you are satisfied with the result.


## Ledger download and verified offline restore

In **Accounts → Backup & restore**, choose **Download ledger backup** and save the ZIP under `D:\Smart-Finance-AI\backups`. The server uses SQLite's online backup API to create one consistent in-memory snapshot. The live ledger is not overwritten. The ZIP contains `ledger.sqlite3` and `manifest.json` with the snapshot SHA-256, byte count, format and UTC creation time. Integrity and foreign-key checks run before download. Keep the ZIP private: it is not encrypted. One backup runs at a time, with a 10-second backup deadline and a 64 MB ledger limit. For larger ledgers, use the existing shutdown-and-copy procedure above.

This download covers the **financial ledger only**, including audit history. It does not include ChromaDB, embeddings, voice models or environment settings. Continue using the full-directory procedure above for those assets.

Restore is intentionally an offline command, not a button that can replace data during active use:

1. Stop **all** backend processes, scripts and database tools that access the target ledger. Close the browser tab. Confirm the configured `SMART_FINANCE_DATABASE` path; supply `--database` if it differs from the default.
2. Verify without writing anything:

```powershell
Set-Location 'D:\Smart-Finance-AI'
.\.venv\Scripts\python.exe -B scripts/restore-ledger.py 'D:/Smart-Finance-AI/backups/YOUR-BACKUP.zip' --verify-only
```

3. Once verified, restore the entire ledger:

```powershell
.\.venv\Scripts\python.exe -B scripts/restore-ledger.py 'D:/Smart-Finance-AI/backups/YOUR-BACKUP.zip' --confirm RESTORE
```

The command refuses a listening backend on port 8000 (use `--port` for a custom backend port), checks the manifest hash, database integrity, foreign keys and exact installed schema, and retains a verified `before-restore-*.zip` under `D:\Smart-Finance-AI\backups` before replacement. It does not migrate schemas, merge records, restore ChromaDB or create a new ledger. A matching schema and an existing target ledger are required. A port check cannot detect independent SQLite tools or differently configured servers; stop them explicitly first.

4. Restart FastAPI and React, refresh the app and verify balances and transaction history. The download restores the entire snapshot, so changes made after that snapshot are replaced. To undo a restore, stop the backend and apply the retained `before-restore-*.zip` with the same verification procedure. Never delete your rollback backup until you have confirmed recovery.
