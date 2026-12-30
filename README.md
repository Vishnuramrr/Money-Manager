# Money Manager — Smart Finance AI

A smart and simple Money Manager app to track income, expenses, savings, and manage personal finances with ease. Available for Windows and Android with offline support.

The downloadable app is named **Smart Finance AI**. It manages income, expenses, transfers, accounts and monthly budgets in INR, with exact ledger-backed chat reports.

This is the **download/distribution repository** for the existing Windows launcher and a standalone Android offline preview. The repository does not include the desktop application source, Python environment, databases, AI model weights or signing keys.

## Downloads

[Open the release and all assets](https://github.com/Vishnuramrr/Money-Manager/releases/tag/v0.1.0-preview)

| Package | Download | Purpose |
| --- | --- | --- |
| Windows EXE | [SmartFinanceAI.exe](https://github.com/Vishnuramrr/Money-Manager/releases/download/v0.1.0-preview/SmartFinanceAI.exe) | Starts an **existing Smart Finance AI PC installation**. This is a launcher, not a standalone installer. |
| Android APK | [SmartFinanceAI-Android-Offline-Preview.apk](https://github.com/Vishnuramrr/Money-Manager/releases/download/v0.1.0-preview/SmartFinanceAI-Android-Offline-Preview.apk) | Standalone offline preview for Android 12+ on ARM64 phones or x86_64 test devices. |
| ZIP bundle | [SmartFinanceAI-Packages.zip](https://github.com/Vishnuramrr/Money-Manager/releases/download/v0.1.0-preview/SmartFinanceAI-Packages.zip) | Both packages, platform instructions and package checksums. |

Use these named release assets. GitHub's automatically generated **Source code** archives contain this distribution repository, not the complete desktop app or its runtime.

## Included features

- Responsive dashboard with income, expense, category and monthly charts.
- Accounts, overall/category budgets and transaction history.
- Income, expense and internal-transfer entries with exact integer-paise calculations.
- Search, filters and date-selective CSV export of all matching transactions, including later pages.
- Scheduled future transactions kept out of actual balances, spending and chat totals until their date.
- Delete actions that preserve transaction/audit history.
- Calculator and read-only ledger chat with supported typo and follow-up handling.

Feature/runtime differences between Windows and Android are described below.

## Windows installation and use

**The EXE depends on the existing PC project. Downloading the EXE or ZIP alone does not install Smart Finance on a new computer.**

1. Keep the existing project at `D:/Smart-Finance-AI`, or set `SMART_FINANCE_HOME` to its actual folder.
2. The project must already have its Python virtual environment, installed frontend dependencies, built frontend and initialized ledger. Node.js must be installed. Do not create or replace a ledger to resolve a launcher error.
3. Download `SmartFinanceAI.exe` and place it in the project's `dist` folder. Double-click it to start the local application and open it in your browser.
4. The launcher reuses healthy local services. The frontend uses `http://127.0.0.1:5173` and the API uses `http://127.0.0.1:8000`.
5. Desktop knowledge AI and speech require the corresponding already-installed local models/services. No database or AI models are bundled in this EXE.

Closing the browser leaves the local services running. The launcher never creates a replacement desktop ledger. The executable is a locally built Windows launcher without a publisher code-signing certificate.

## Android installation and use

1. Download the APK onto an **Android 12 or newer** ARM64 phone. Open it from Files or your browser. If Android requests permission to install from that app, review the source and permit it to install this package.
2. Launch **Smart Finance AI** and read the standalone-preview notice.
3. The app creates a **new, empty phone ledger**, with starter accounts and categories. Add sample income and expense entries to test it.
4. Ask a question such as **What is my total transaction amount this month?** Figures are computed from the phone's own ledger.
5. For microphone input, install offline English recognition and text-to-speech packs in Android settings if your phone does not already have them. Tap the microphone, grant permission, speak, then tap again to stop. Review the transcript before sending.

The included Android features run on the phone without a PC backend, USB forwarding, Wi-Fi or Ollama. The app does **not** synchronize with or automatically copy the Windows ledger.

## Android preview limitations

- This is a development-signed **offline preview**, not a Play Store release or full AI parity with Windows.
- The desktop Ollama general-knowledge model and knowledge-document index are **not included**. This build answers supported phone-ledger questions and app-help questions; unsupported knowledge questions are identified rather than invented.
- Android speech uses on-device recognition and installed offline TTS voices. Windows SAPI, desktop Whisper, Chatterbox/reference voice cloning and the reference female voice are **not bundled**.
- Offline speech availability and quality depend on the phone and its installed speech packs. Typed chat stays usable if speech is unavailable. There is no cloud recognition fallback.
- **Lower tone / Higher tone** are pitch profiles of an installed Android voice, not guaranteed male/female voices.
- There is no Windows-ledger import/sync and no in-app phone-ledger backup/restore in this preview. Keep another copy of important financial records.
- Clearing app storage or uninstalling removes the phone ledger. APK updates require the same app ID/signing key to retain app data.
- Actual microphone transcription and voice quality still need testing on a physical phone with offline packs installed.

## Verification completed for these packages

- 171 Python tests passed, using disposable test ledgers.
- Windows launcher dependency validation, startup and repeat-launch checks passed; the existing ledger file remained unchanged.
- The Android-specific responsive UI bundle passed browser workflow checks.
- The APK compiled successfully and its APK signature verified.
- The actual APK passed Android 15 emulator checks with Wi-Fi and mobile data disabled: startup, income/expense entry, exact dashboard/chat totals, search persistence, persistence after force-stop/restart, native filtered CSV saving, microphone denial and missing-recognizer handling.
- The Android emulator's sample activity was INR 100.50 income and INR 20.25 expenses; chat correctly reported INR 120.75 transaction activity.

These checks do not establish real-device transcription accuracy or voice quality.

## SHA-256 checksums

Compare downloaded files with the following SHA-256 values:

```text
283aee14669f81e6916dc82aefd671918006ffca533d7bc7db8f96d3972ca14c  SmartFinanceAI.exe
dc1a78d99f49fd9997e25c65bc13ee25741865a05107a37b8fcee87fed8bf8e5  SmartFinanceAI-Android-Offline-Preview.apk
f185ffec6b74285976e7b6df30412d48f0556859c3c04781ca2a8cbb1dbda66a  SmartFinanceAI-Packages.zip
```

The ZIP also contains a checksum file for its EXE and APK. No personal ledger, signing key, reference audio or desktop model files are included in these release packages.
