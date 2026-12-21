<#
.SYNOPSIS
    Build a distributable Windows application folder with PyInstaller:  dist\Docuflow\Docuflow.exe

.DESCRIPTION
    The output folder contains Python, Qt and all Python libraries - the target computer does NOT
    need Python. External engines are separate programs:

      -BundleTools   copies the locally detected Ghostscript, Tesseract (incl. tessdata) and Poppler
                     into dist\Docuflow\vendor\ so the build works on machines without them.
                     Check their licences before redistributing (Ghostscript: AGPL, Poppler: GPL,
                     Tesseract: Apache-2.0).
      Microsoft Office / LibreOffice can never be bundled; Office-to-PDF needs one of them installed
      on the target machine.

      -Zip           also writes dist\Docuflow-<version>-windows-x64-portable.zip
      -Installer     also writes dist\Docuflow-<version>-windows-x64-setup.exe (needs Inno Setup 6:
                     winget install JRSoftware.InnoSetup - it is preinstalled on GitHub's Windows runners)
      -PackageOnly   skip PyInstaller and package the existing dist\Docuflow (used by the release workflow
                     to sign Docuflow.exe between building and packaging)

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\build.ps1
    powershell -ExecutionPolicy Bypass -File .\build.ps1 -Zip -Installer
#>
[CmdletBinding()]
param(
    [switch]$BundleTools,
    [switch]$Zip,
    [switch]$Installer,
    [switch]$PackageOnly,
    [string]$RepoUrl = ""   # optional, shown in "Apps & features" (e.g. https://github.com/<owner>/<repo>)
)

$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot
$py = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) { throw "Run setup.ps1 -Dev first (creates .venv with PyInstaller)." }

# One version source: docuflow/__init__.py (validated as semantic version).
$version = (& $py scripts\release_assets.py version).Trim()
if ($LASTEXITCODE -ne 0) { throw "Invalid __version__ in docuflow/__init__.py." }
$numericVersion = (& $py scripts\release_assets.py version --format numeric).Trim()

function Find-Iscc {
    if ($env:ISCC -and (Test-Path $env:ISCC)) { return $env:ISCC }
    $cmd = Get-Command iscc.exe -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    foreach ($dir in @(${env:ProgramFiles(x86)}, $env:ProgramFiles, (Join-Path $env:LOCALAPPDATA "Programs"))) {
        if (-not $dir) { continue }
        $candidate = Join-Path $dir "Inno Setup 6\ISCC.exe"
        if (Test-Path $candidate) { return $candidate }
    }
    return $null
}
if ($Installer) {
    $iscc = Find-Iscc
    if (-not $iscc) { throw "Inno Setup 6 not found (needed for -Installer). Install it: winget install JRSoftware.InnoSetup" }
}

$dist = Join-Path $PSScriptRoot "dist\Docuflow"
if ($PackageOnly) {
    if (-not (Test-Path (Join-Path $dist "Docuflow.exe"))) { throw "-PackageOnly needs an existing build in dist\Docuflow." }
    if ($BundleTools) { throw "-BundleTools cannot be combined with -PackageOnly." }
} else {
    Write-Host "==> Ensuring build dependencies" -ForegroundColor Cyan
    & $py -m pip install --disable-pip-version-check -q -r requirements-dev.txt
    if ($LASTEXITCODE -ne 0) { throw "pip install failed." }

    Write-Host "==> Rendering application icon" -ForegroundColor Cyan
    & $py scripts\make_icon.py
    if ($LASTEXITCODE -ne 0) { throw "Icon generation failed." }

    Write-Host "==> Running PyInstaller" -ForegroundColor Cyan
    & $py -m PyInstaller --noconfirm --clean docuflow.spec
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed." }
}

if ($BundleTools) {
    Write-Host "==> Bundling detected engines into vendor\" -ForegroundColor Cyan
    $json = & $py -c "import json,warnings;warnings.filterwarnings('ignore');from docuflow.core.dependency_manager import deps;deps().scan();print(json.dumps({t.key:t.path for t in deps().tools() if t.available}))"
    $paths = $json | ConvertFrom-Json
    $vendor = Join-Path $dist "vendor"
    New-Item -ItemType Directory -Force -Path $vendor | Out-Null
    if ($paths.ghostscript) {
        $gsRoot = Split-Path (Split-Path $paths.ghostscript)    # ...\gs10.x\
        Copy-Item -Recurse -Force (Join-Path $gsRoot "bin") (Join-Path $vendor "ghostscript\bin")
        if (Test-Path (Join-Path $gsRoot "lib")) { Copy-Item -Recurse -Force (Join-Path $gsRoot "lib") (Join-Path $vendor "ghostscript\lib") }
        Write-Host "    Ghostscript bundled"
    }
    if ($paths.tesseract) {
        Copy-Item -Recurse -Force (Split-Path $paths.tesseract) (Join-Path $vendor "tesseract")
        Write-Host "    Tesseract bundled (with installed language packs)"
    }
    if ($paths.poppler) {
        Copy-Item -Recurse -Force (Split-Path $paths.poppler) (Join-Path $vendor "poppler")
        Write-Host "    Poppler bundled"
    }
}

Write-Host "==> Verifying the build" -ForegroundColor Cyan
$exe = Join-Path $dist "Docuflow.exe"
$p = Start-Process -FilePath $exe -ArgumentList "--selftest" -Wait -PassThru -NoNewWindow -RedirectStandardOutput (Join-Path $env:TEMP "docuflow-selftest.txt")
Get-Content (Join-Path $env:TEMP "docuflow-selftest.txt") | Select-Object -First 3 | ForEach-Object { "    $_" }
if ($p.ExitCode -ne 0) { throw "Self-test of the built executable failed." }

if ($Zip) {
    $zipPath = Join-Path $PSScriptRoot "dist\Docuflow-$version-windows-x64-portable.zip"
    if (Test-Path $zipPath) { Remove-Item $zipPath }
    Compress-Archive -Path $dist -DestinationPath $zipPath
    Write-Host "==> Archive: $zipPath" -ForegroundColor Green
}
if ($Installer) {
    Write-Host "==> Building the installer (Inno Setup)" -ForegroundColor Cyan
    $isccArgs = @("/Q", "/DAppVersion=$version", "/DNumericVersion=$numericVersion")
    if ($RepoUrl) { $isccArgs += "/DRepoUrl=$RepoUrl" }
    & $iscc @isccArgs (Join-Path $PSScriptRoot "packaging\windows\docuflow.iss")
    if ($LASTEXITCODE -ne 0) { throw "Inno Setup failed." }
    Write-Host "==> Installer: $(Join-Path $PSScriptRoot "dist\Docuflow-$version-windows-x64-setup.exe")" -ForegroundColor Green
}
Write-Host "==> Built: $exe" -ForegroundColor Green
