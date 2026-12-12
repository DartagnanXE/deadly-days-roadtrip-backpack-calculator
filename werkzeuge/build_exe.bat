@echo off
rem Baut dist\RucksackRechner\RucksackRechner.exe (siehe werkzeuge\build_exe.py).
cd /d "%~dp0.."
"C:\Python313\python.exe" werkzeuge\build_exe.py
pause
