@echo off
rem Rucksack-Rechner starten: Server auf 127.0.0.1:8765 und Plan-Seite im Browser oeffnen.
cd /d "%~dp0"
set "PY=C:\Python313\python.exe"
if not exist "%PY%" (
  echo Python 3.13 nicht gefunden: %PY%
  pause
  exit /b 1
)
start "" cmd /c "timeout /t 2 /nobreak >nul & start "" http://127.0.0.1:8765"
echo Rechner laeuft. Fenster schliessen oder Strg+C beendet ihn.
"%PY%" -m rechner.server
pause
