# Desktop and Android packages

The two packages have different deployment boundaries:

| Package | Runtime/data | AI and speech |
| --- | --- | --- |
| `dist/SmartFinanceAI.exe` | Starts the existing PC installation. Uses the existing Python environment, Node.js, built UI and Windows ledger. This is a launcher, not a redistributable installer. | Existing local desktop integrations are preserved. |
| `dist/SmartFinanceAI-Android-Offline-Preview.apk` | Bundles the UI and Python ledger engine with Chaquopy. Uses a new phone-private SQLite file. No PC server, forwarding or network is required for included functions. | Deterministic ledger chat and app help. Desktop knowledge AI is not ported. Voice uses Android on-device recognition and offline TTS packs; availability depends on the device. |

## Windows build

```powershell
& 'D:/Smart-Finance-AI/scripts/build-windows-launcher.ps1'
```

Keep the EXE under the existing project or use `SMART_FINANCE_HOME`. It validates dependencies and an existing ledger, reuses healthy servers, and starts missing local services on loopback. It never initializes a replacement desktop ledger. `--validate-only` checks dependencies and returns an exit code. `--no-open` starts services without opening a browser, for testing. The optional installed Ollama service is started without downloading or loading a model.

## Android build

```powershell
& 'D:/Smart-Finance-AI/scripts/build-android.ps1'
```

Build prerequisites are project-local under `runtime/android-build`: portable JDK 17, Gradle 8.9, SDK platform 35/build tools, the Gradle cache, and a persistent local preview signing key. The build downloads pinned dependencies if absent; runtime ledger functions do not use a network. The APK includes Python 3.14, tzdata and only project source/schema; no desktop SQLite data or model weights. Preserve the signing key under `runtime/android-build/keys` for APK updates. Do not include the key in shared artifacts.

The original React sources are reused through Android-only Vite adapters for API/session access and native voice. Desktop API, model integration, UI source and production database are unchanged. Phone requests use a per-process random token exposed only to the private app WebView; a loopback server uses port 56317 so app preferences retain their origin across restarts. External WebView navigation/resources are blocked. CSV output is saved through Android's document picker.

The preview has no Windows import/sync or in-app phone backup/restore. Use sample data until persistence, microphone behavior and updates have been checked on the actual phone. Never uninstall or clear storage when the phone ledger must be retained.

## Verification

```powershell
& ./.venv/Scripts/python.exe -B -m unittest discover -s tests
node.exe packaging/android/verify-mobile-ui.mjs
```

The full Python suite currently has 171 tests, including eight disposable-phone-ledger tests. The Android UI smoke test checks financial forms, exact totals, responsive layout and native voice event handling with a stub bridge. A stub bridge is not a real microphone test. `apksigner verify` validates the output APK signature. Android runtime/device testing is reported separately from these host checks.

Changed entry points: `packaging/windows/SmartFinanceLauncher.cs`, `scripts/build-windows-launcher.ps1`, `packaging/android/`, `scripts/build-android.ps1`, and `tests/test_mobile_backend.py`. Existing desktop feature code is reused, not replaced.

## Android runtime verification completed

The actual APK was installed on a dedicated Android 15 x86_64 emulator with Wi-Fi and mobile data disabled. Native Python/SQLite startup, new income/expense forms, exact dashboard/chat figures (100.50 + 20.25 = 120.75 transaction activity), search, process-restart persistence and CSV saving through Android DocumentsUI passed. The saved CSV contained only the searched expense (-20.25), with no salary row. Native microphone permission denial and missing on-device recognizer handling preserved the typed draft and returned the button to idle. The emulator has no installed offline recognition engine, so actual transcription accuracy, installed voice quality and the reference female voice were not verified. The physical Motorola was disconnected.

Runtime test helpers are `verify-android-runtime.mjs`, `verify-android-permissions.mjs`, and `verify-android-persistence.mjs` under `packaging/android`. They attach only to the dedicated test app WebView through ADB forwarding. They do not use the Windows ledger.
