@echo off
rem Stop Docuflow: asks the window to close (so running jobs are cancelled cleanly),
rem then force-stops it after 10 seconds if it is still open.
rem Only processes running this project's app.py are touched.
setlocal
cd /d "%~dp0"

powershell -NoProfile -Command ^
  "$procs = Get-CimInstance Win32_Process -Filter \"Name='pythonw.exe' OR Name='python.exe'\" | Where-Object { $_.CommandLine -like '*%~dp0app.py*' };" ^
  "if (-not $procs) { Write-Host 'Docuflow is not running.'; exit 0 };" ^
  "foreach ($p in $procs) { $gp = Get-Process -Id $p.ProcessId -ErrorAction SilentlyContinue; if ($gp) { [void]$gp.CloseMainWindow() } };" ^
  "$deadline = (Get-Date).AddSeconds(10);" ^
  "while ((Get-Date) -lt $deadline -and ($procs | Where-Object { Get-Process -Id $_.ProcessId -ErrorAction SilentlyContinue })) { Start-Sleep -Milliseconds 300 };" ^
  "foreach ($p in $procs) { if (Get-Process -Id $p.ProcessId -ErrorAction SilentlyContinue) { & taskkill /PID $p.ProcessId /T /F | Out-Null } };" ^
  "Write-Host 'Docuflow stopped.'"

ping -n 2 127.0.0.1 >nul
