param([string]$Serial)
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$adbPath = Join-Path $projectRoot 'runtime/android-usb/platform-tools/adb.exe'
if (-not (Test-Path -LiteralPath $adbPath)) {
    throw 'Android Platform Tools are missing from runtime/android-usb/platform-tools.'
}
$deviceLines = @(& $adbPath devices)
if ($LASTEXITCODE -ne 0) { throw 'Could not list Android devices.' }
$connected = @($deviceLines | Where-Object { $_ -match '^\S+\s+device$' } | ForEach-Object { ($_ -split '\s+')[0] })
if (-not $Serial) {
    if ($connected.Count -eq 0) {
        Write-Host 'Connect Android with a USB data cable, enable USB debugging, and accept Allow USB debugging on the phone.'
        Write-Host 'Then run this script again.'
        exit 2
    }
    if ($connected.Count -gt 1) { throw 'More than one device is connected. Run with -Serial DEVICE_SERIAL.' }
    $Serial = $connected[0]
}
if ($Serial -notin $connected) { throw 'The selected Android device is not connected and authorized.' }
foreach ($url in @('http://127.0.0.1:5173', 'http://127.0.0.1:8000/api/profile')) {
    $null = Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 10
}
foreach ($port in @(5173, 8000)) {
    & $adbPath -s $Serial reverse "tcp:$port" "tcp:$port"
    if ($LASTEXITCODE -ne 0) { throw "Could not forward port $port." }
}
& $adbPath -s $Serial reverse --list
if ($LASTEXITCODE -ne 0) { throw 'Could not verify USB forwarding.' }
Write-Host ''
Write-Host 'Ready: open http://127.0.0.1:5173/#chat in Chrome on Android.'
Write-Host 'Keep the USB cable connected. Tap the microphone, allow access, and tap again to stop.'
