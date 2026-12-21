<#
.SYNOPSIS
    Prepare Docuflow on this computer: find Python 3.11+, create .venv, install Python
    packages, and detect the external processing engines.

.DESCRIPTION
    - Reuses an existing .venv and existing engine installations; never uninstalls anything.
    - Does not modify PATH. Engines outside PATH are found in their standard folders, or can be
      set in the app under Settings > Processing engines.
    - Downloads only Python packages from PyPI (pip). External engines are installed ONLY if you
      pass -InstallMissing, and each install is confirmed first (uses winget).

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\setup.ps1
    powershell -ExecutionPolicy Bypass -File .\setup.ps1 -Dev            # + pytest, PyInstaller
    powershell -ExecutionPolicy Bypass -File .\setup.ps1 -InstallMissing # offer winget installs
#>
[CmdletBinding()]
param(
    [string]$Python = "",
    [switch]$Dev,
    [switch]$InstallMissing,
    [switch]$Recreate
)

$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot

function Write-Step($text) { Write-Host "`n==> $text" -ForegroundColor Cyan }
function Write-Ok($text)   { Write-Host "    [ok] $text" -ForegroundColor Green }
function Write-Warn2($text){ Write-Host "    [!]  $text" -ForegroundColor Yellow }

function Test-PythonCandidate([string[]]$cmd) {
    try {
        $exe = $cmd[0]; $rest = @(); if ($cmd.Count -gt 1) { $rest = $cmd[1..($cmd.Count - 1)] }
        $out = & $exe @rest -c "import sys; print('%d.%d|%s' % (sys.version_info[0], sys.version_info[1], sys.executable))" 2>$null
        if ($LASTEXITCODE -ne 0 -or -not $out) { return $null }
        $ver, $path = "$out".Trim().Split("|", 2)
        $major, $minor = $ver.Split(".")
        if ([int]$major -eq 3 -and [int]$minor -ge 11) { return @{ Version = $ver; Path = $path } }
    } catch { }
    return $null
}

# ---------------------------------------------------------------- Python
Write-Step "Looking for Python 3.11 or newer"
$found = $null
if ($Python) {
    $found = Test-PythonCandidate @($Python)
    if (-not $found) { throw "The Python given with -Python is not 3.11+: $Python" }
} else {
    foreach ($c in @(@("py", "-3.13"), @("py", "-3.12"), @("py", "-3.11"), @("python"), @("python3"))) {
        $found = Test-PythonCandidate $c
        if ($found) { break }
    }
}
if (-not $found) {
    Write-Warn2 "Python 3.11+ was not found."
    Write-Host  "    Install it from https://www.python.org/downloads/windows/ (tick 'Add python.exe to PATH')"
    Write-Host  "    or run:  winget install Python.Python.3.13"
    exit 1
}
Write-Ok "Python $($found.Version) at $($found.Path)"

# ---------------------------------------------------------------- virtual environment
$venvPy = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
if ($Recreate -and (Test-Path ".venv")) {
    Write-Step "Recreating .venv"
    Remove-Item -Recurse -Force ".venv"
}
if (Test-Path $venvPy) {
    Write-Step "Reusing existing virtual environment (.venv)"
} else {
    Write-Step "Creating virtual environment (.venv)"
    & $found.Path -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw "Could not create the virtual environment." }
}
Write-Ok (& $venvPy --version)

# ---------------------------------------------------------------- packages
Write-Step "Installing Python packages"
& $venvPy -m pip install --disable-pip-version-check --upgrade pip | Out-Null
$req = if ($Dev) { "requirements-dev.txt" } else { "requirements.txt" }
& $venvPy -m pip install --disable-pip-version-check -r $req
if ($LASTEXITCODE -ne 0) { throw "pip install failed." }
Write-Ok "Packages from $req installed"

# ---------------------------------------------------------------- engines
Write-Step "Detecting local processing engines (each executable is run to verify it)"
$json = & $venvPy -c @"
import json, warnings
warnings.filterwarnings('ignore')
from docuflow.core.dependency_manager import deps
deps().scan()
print(json.dumps([dict(key=t.key, name=t.name, ok=t.available, version=t.version, path=t.path,
                       ops=t.operations, hint=t.install_hint, note=t.note) for t in deps().tools()]))
"@
$tools = $json | ConvertFrom-Json
foreach ($t in $tools) {
    if ($t.ok) { Write-Ok ("{0,-22} {1,-18} {2}" -f $t.name, $t.version, $t.path) }
    else       { Write-Warn2 ("{0,-22} not found" -f $t.name) }
}

$byKey = @{}; foreach ($t in $tools) { $byKey[$t.key] = $t }
$officeOk = $byKey["msoffice"].ok -or $byKey["libreoffice"].ok
$missing = @()
if (-not $byKey["ghostscript"].ok) { $missing += @{ Key = "ghostscript"; Id = "ArtifexSoftware.GhostScript"; Why = "Strong PDF compression (falls back to a weaker built-in optimizer)." } }
if (-not $byKey["tesseract"].ok)   { $missing += @{ Key = "tesseract";   Id = "UB-Mannheim.TesseractOCR";    Why = "OCR / searchable PDFs." } }
if (-not $officeOk)                { $missing += @{ Key = "libreoffice"; Id = "TheDocumentFoundation.LibreOffice"; Why = "Word/Excel/PowerPoint/RTF to PDF (or install Microsoft Office)." } }
if (-not $byKey["poppler"].ok)     { $missing += @{ Key = "poppler";     Id = "oschwartz10612.Poppler";      Why = "Optional: layout-preserving PDF to text." } }

if ($missing.Count -eq 0) {
    Write-Step "All processing engines needed by Docuflow are available."
} else {
    Write-Step "Missing engines"
    foreach ($m in $missing) { Write-Warn2 ("{0}: {1}  ->  winget install {2}" -f $m.Key, $m.Why, $m.Id) }
    if ($InstallMissing) {
        if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
            Write-Warn2 "winget is not available; install the tools manually using the commands above."
        } else {
            foreach ($m in $missing) {
                $ans = Read-Host ("Install {0} now with winget? [y/N]" -f $m.Id)
                if ($ans -match '^(y|yes)$') { winget install --id $m.Id -e --accept-package-agreements --accept-source-agreements }
            }
            Write-Host "    Re-run setup.ps1 (or Rescan in the app) to detect newly installed tools."
        }
    } else {
        Write-Host "    Docuflow works without them; the related tools show a clear notice. Re-run with -InstallMissing to install."
    }
}

Write-Step "Done. Start the app with:  powershell -ExecutionPolicy Bypass -File .\run.ps1"
