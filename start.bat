@echo off
rem Start Docuflow (no console window). Double-click or run from a terminal.
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\pythonw.exe" (
    echo The virtual environment is missing. Run setup first:
    echo     powershell -ExecutionPolicy Bypass -File setup.ps1
    pause
    exit /b 1
)

rem Already running? (matches only this project's app.py)
powershell -NoProfile -Command "$p = Get-CimInstance Win32_Process -Filter \"Name='pythonw.exe' OR Name='python.exe'\" | Where-Object { $_.CommandLine -like '*%~dp0app.py*' }; if ($p) { exit 1 } else { exit 0 }"
if errorlevel 1 (
    echo Docuflow is already running.
    ping -n 3 127.0.0.1 >nul
    exit /b 0
)

start "" ".venv\Scripts\pythonw.exe" "%~dp0app.py"
echo Docuflow started.
ping -n 2 127.0.0.1 >nul
