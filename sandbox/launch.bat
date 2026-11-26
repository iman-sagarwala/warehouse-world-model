@echo off
rem Double-click to open the sandbox locally (serves it at http://127.0.0.1:8734/ and runs races on demand).
cd /d "%~dp0.."
.venv\Scripts\python.exe sandbox\server.py
if errorlevel 1 pause
