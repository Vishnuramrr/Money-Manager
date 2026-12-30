$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$toolRoot = Join-Path $projectRoot 'runtime/android-build'
$jdk = Get-ChildItem -LiteralPath (Join-Path $toolRoot 'jdk') -Directory | Select-Object -First 1
if (-not $jdk) { throw 'Portable JDK is missing from runtime/android-build/jdk.' }
$env:JAVA_HOME = $jdk.FullName
$env:ANDROID_HOME = Join-Path $toolRoot 'sdk'
$env:ANDROID_SDK_ROOT = $env:ANDROID_HOME
$env:ANDROID_USER_HOME = Join-Path $toolRoot 'android-user'
$env:ANDROID_AVD_HOME = Join-Path $toolRoot 'avd'
$env:GRADLE_USER_HOME = Join-Path $toolRoot 'gradle-cache'
$env:TEMP = Join-Path $projectRoot 'runtime'
$env:TMP = $env:TEMP
$gradle = Join-Path $toolRoot 'gradle-8.9/bin/gradle.bat'
if (-not (Test-Path -LiteralPath $gradle)) { throw 'Portable Gradle 8.9 is missing.' }
if (-not (Test-Path -LiteralPath (Join-Path $env:ANDROID_HOME 'platforms/android-35/android.jar'))) { throw 'Android SDK platform 35 is missing.' }
$keyFile = Join-Path $toolRoot 'keys/android-preview.keystore'
if (-not (Test-Path -LiteralPath $keyFile)) { throw 'The Android preview signing key is missing. Restore the key before producing an update.' }
Push-Location $projectRoot
try {
    & node.exe frontend/node_modules/vite/bin/vite.js build --config packaging/android/web/vite.config.mjs
    if ($LASTEXITCODE -ne 0) { throw 'Android UI build failed.' }
    $stage = Join-Path $projectRoot 'packaging/android/app/src/main/python'
    $coreFiles = @('ai_finance.py','finance_chat_query.py','finance_service.py','insights.py','errors.py','ledger_backup.py')
    foreach ($package in @('core','database')) {
        $target = Join-Path $stage $package
        New-Item -ItemType Directory -Path $target -Force | Out-Null
        if ($package -eq 'core') { $sources = $coreFiles | ForEach-Object { Get-Item -LiteralPath (Join-Path $projectRoot "core/$_") } }
        else { $sources = Get-ChildItem -LiteralPath (Join-Path $projectRoot 'database') -Filter '*.py' }
        foreach ($source in $sources) { Copy-Item -LiteralPath $source.FullName -Destination (Join-Path $target $source.Name) -Force }
        if (-not (Test-Path -LiteralPath (Join-Path $target '__init__.py'))) { New-Item -ItemType File -Path (Join-Path $target '__init__.py') | Out-Null }
    }
    Copy-Item -LiteralPath database/schema.sql -Destination (Join-Path $stage 'database/schema.sql') -Force
    if (Get-ChildItem -LiteralPath $stage -Recurse -Filter '*.sqlite3') { throw 'Refusing to package a personal ledger.' }
    & $gradle -p packaging/android --no-daemon assembleDebug
    if ($LASTEXITCODE -ne 0) { throw 'Android APK compilation failed.' }
    New-Item -ItemType Directory -Path dist -Force | Out-Null
    $output = Join-Path $projectRoot 'dist/SmartFinanceAI-Android-Offline-Preview.apk'
    Copy-Item -LiteralPath packaging/android/app/build/outputs/apk/debug/app-debug.apk -Destination $output -Force
    & (Join-Path $env:ANDROID_HOME 'build-tools/35.0.0/apksigner.bat') verify --verbose $output
    if ($LASTEXITCODE -ne 0) { throw 'APK signature verification failed.' }
    Write-Output $output
} finally { Pop-Location }
