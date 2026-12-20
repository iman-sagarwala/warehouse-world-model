@echo off
rem Double-click to try the method using the repo's Python environment.
cd /d "%~dp0.."
.venv\Scripts\python.exe demo\try_method.py %*
pause
