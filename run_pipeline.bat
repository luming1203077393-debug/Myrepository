@echo off
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
rem Called by Windows Task Scheduler: no window, exits when done.
if not exist "%~dp0logs" mkdir "%~dp0logs"
"%~dp0venv\Scripts\pythonw.exe" "%~dp0wxpipe.py" %* >> "%~dp0logs\scheduler.log" 2>&1
