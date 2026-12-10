@echo off
rem Mesh Console: start it in the background if it is not already running, then open the page.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0start-hidden.ps1"
timeout /t 2 /nobreak >nul
start "" http://127.0.0.1:8791/
