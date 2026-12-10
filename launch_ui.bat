@echo off
cd /d "%~dp0"
set PYTHONIOENCODING=utf-8

rem --- if the server is already listening, just open the window ---
netstat -ano | findstr ":8765" | findstr "LISTENING" >nul
if %errorlevel%==0 goto open

rem --- start the server in background (pythonw = no console window) ---
start "" "%~dp0venv\Scripts\pythonw.exe" "%~dp0server.py"

rem --- wait for the port, up to ~12 seconds (ping as sleep: works without console) ---
for /L %%i in (1,1,24) do (
  netstat -ano | findstr ":8765" | findstr "LISTENING" >nul && goto open
  ping -n 2 127.0.0.1 >nul 2>&1
)

echo.
echo   [!] Server did not start.
echo       Double-click start_ui.bat to see the error.
echo.
pause
exit /b 1

:open
if /i "%~1"=="nobrowser" exit /b 0
set "EDGE=C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
if exist "%EDGE%" (
  start "" "%EDGE%" --app=http://127.0.0.1:8765 --window-size=1420,980
) else (
  start "" "http://127.0.0.1:8765"
)
exit /b 0
