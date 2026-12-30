$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$csc = Join-Path $env:WINDIR 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
if (-not (Test-Path -LiteralPath $csc)) { throw 'The Windows .NET Framework C# compiler is unavailable.' }
Push-Location $projectRoot
try {
    npm.cmd --prefix frontend run build
    if ($LASTEXITCODE -ne 0) { throw 'Frontend build failed.' }
    New-Item -ItemType Directory -Path dist -Force | Out-Null
    $outputFile = Join-Path $projectRoot 'dist/SmartFinanceAI.exe'
    $sourceFile = Join-Path $projectRoot 'packaging/windows/SmartFinanceLauncher.cs'
    & $csc /nologo /target:winexe /optimize+ /platform:anycpu /reference:System.Windows.Forms.dll /reference:System.Drawing.dll /reference:System.Core.dll "/out:$outputFile" $sourceFile
    if ($LASTEXITCODE -ne 0) { throw 'Windows launcher compilation failed.' }
    Write-Output (Join-Path $projectRoot 'dist/SmartFinanceAI.exe')
} finally { Pop-Location }
