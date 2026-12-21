<#
.SYNOPSIS
    Launch Docuflow from the project's virtual environment.
.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\run.ps1            # no console window
    powershell -ExecutionPolicy Bypass -File .\run.ps1 -Console   # keep a console for log output
#>
[CmdletBinding()]
param([switch]$Console)

$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot

$py  = Join-Path $PSScriptRoot ".venv\Scripts\python.exe"
$pyw = Join-Path $PSScriptRoot ".venv\Scripts\pythonw.exe"
if (-not (Test-Path $py)) {
    Write-Host "The virtual environment is missing. Run setup first:" -ForegroundColor Yellow
    Write-Host "    powershell -ExecutionPolicy Bypass -File .\setup.ps1"
    exit 1
}
$app = Join-Path $PSScriptRoot "app.py"
if ($Console) {
    & $py $app @args
} else {
    Start-Process -FilePath $pyw -ArgumentList "`"$app`"" -WorkingDirectory $PSScriptRoot
}
