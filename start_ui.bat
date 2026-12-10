@echo off
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8

rem --- open browser first ---
start "" "http://127.0.0.1:8765"

rem --- keep this window open so you can see errors / stop with Ctrl+C ---
"%~dp0venv\Scripts\python.exe" "%~dp0server.py"
pause
