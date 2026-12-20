@echo off
rem Double-click to open the demo window using the repo's Python environment.
cd /d "%~dp0.."
.venv\Scripts\python.exe demo\try_method.py %*
if errorlevel 1 pause
