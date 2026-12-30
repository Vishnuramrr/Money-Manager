# Building the published source

The published source excludes private ledgers, installed tools, model downloads, generated files and signing material. The Windows EXE, Android APK and ZIP on the existing preview release remain unchanged. Build only from a separate checkout when evaluating packages.

## Desktop

Follow [Windows setup](windows-setup.md) for the Python environment, npm dependencies, new-profile initialization and optional local AI/voice assets. Run the tests and `npm.cmd --prefix frontend run build`. On Windows, `scripts/build-windows-launcher.ps1` uses the installed .NET Framework C# compiler to create a launcher in the checkout's `dist` directory. It is not a standalone desktop installer.

## Android build prerequisites

The existing packaging script expects these local tools relative to the checkout:

```text
runtime/android-build/jdk/<JDK 17 directory>/bin/java.exe
runtime/android-build/gradle-8.9/bin/gradle.bat
runtime/android-build/sdk/platforms/android-35/android.jar
runtime/android-build/sdk/build-tools/35.0.0/
runtime/android-build/keys/android-preview.keystore
.venv/Scripts/python.exe
frontend/node_modules/
```

Install/extract JDK 17, Gradle 8.9, Android SDK platform 35 and build-tools 35.0.0 to those locations. Accept the Android SDK licenses using the SDK manager. Initial builds download Gradle/Android/Chaquopy dependencies. The Gradle files pin Android Gradle Plugin 8.7.3, Chaquopy 17.0.0, embedded Python 3.14 and tzdata 2025.3. The desktop Python environment and `npm ci` must be ready first.

The released APK's signing key is deliberately not published. To update that installed APK while retaining its data, its original owner must use the original key. A contributor must create their own development keystore at the expected ignored path with alias `androiddebugkey`, using Java `keytool -genkeypair` and interactive password prompts. A different signing key cannot update the released APK in place. Do not uninstall an app containing important records merely to test a new build; use a disposable emulator instead.

The public Gradle configuration reads signing passwords from the build process environment:

- `SMART_FINANCE_ANDROID_STORE_PASSWORD`
- `SMART_FINANCE_ANDROID_KEY_PASSWORD`

Supply your own keystore passwords through your local build environment or secret manager. Do not put them in source files, shared command transcripts or Git. This environment-based signing configuration is the only privacy-related configuration adjustment in the published application source; the existing local app and release packages were not changed.

Then run from the checkout root:

```powershell
& ./scripts/build-android.ps1
```

The script rebuilds the Android web assets, copies the required canonical `core/` and `database/` sources, and builds/verifies `dist/SmartFinanceAI-Android-Offline-Preview.apk`. These generated copies, package outputs and the keystore remain ignored. Native icons, manifest, Java/Python bridges, Gradle definitions and Vite adapters are checked in.

See [package boundaries](desktop-android-packaging.md) for Android limitations and [device testing](android-testing.md) for microphone constraints. No PC ledger or private knowledge index is bundled.
