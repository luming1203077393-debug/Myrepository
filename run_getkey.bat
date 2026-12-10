@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8
"%~dp0venv\Scripts\python.exe" "%~dp0step2_extract.py"
echo.
echo --------------------------------------------------
echo If you saw ACCESS DENIED / FAIL err=5:
echo   close this window, right-click run_getkey.bat
echo   and choose "Run as administrator".
echo --------------------------------------------------
pause
