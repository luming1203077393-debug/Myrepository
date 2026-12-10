@echo off
cd /d "%~dp0"
echo.
echo   ============================================
echo     WxAssistant - environment setup
echo   ============================================
echo.

rem ---- find python ----
set PY=
py -3.10 --version >nul 2>&1 && set PY=py -3.10
if not defined PY (py -3 --version >nul 2>&1 && set PY=py -3)
if not defined PY (python --version >nul 2>&1 && set PY=python)
if not defined PY (
  echo   [X] Python not found.
  echo       Install Python 3.10 from https://www.python.org/downloads/
  echo       and tick "Add Python to PATH" during setup.
  echo.
  pause
  exit /b 1
)
echo   [1/4] Using: %PY%
%PY% --version

rem ---- venv ----
if not exist "venv\Scripts\python.exe" (
  echo   [2/4] Creating venv ...
  %PY% -m venv venv
  if errorlevel 1 goto fail
) else (
  echo   [2/4] venv already exists, skip.
)
set VP=venv\Scripts\python.exe

echo   [3/4] Installing dependencies (a few minutes) ...
"%VP%" -m pip install --upgrade pip -i https://pypi.tuna.tsinghua.edu.cn/simple --quiet
"%VP%" -m pip install --no-cache-dir -i https://pypi.tuna.tsinghua.edu.cn/simple --no-deps pywxdump pymem psutil pycryptodomex lz4 blackboxprotobuf six
if errorlevel 1 goto fail
"%VP%" -m pip install --no-cache-dir -i https://pypi.tuna.tsinghua.edu.cn/simple pywin32 requests
if errorlevel 1 goto fail
"%VP%" -m pip install --no-cache-dir -i https://pypi.tuna.tsinghua.edu.cn/simple --no-deps lxml pyahocorasick python-dotenv silk-python pyaudio dbutils
if errorlevel 1 goto fail
"%VP%" -m pip install --no-cache-dir -i https://pypi.tuna.tsinghua.edu.cn/simple --no-deps protobuf==3.10.0
if errorlevel 1 goto fail
"%VP%" -m pip install --no-cache-dir -i https://pypi.tuna.tsinghua.edu.cn/simple fastapi uvicorn
if errorlevel 1 goto fail

echo   [4/4] Checking imports ...
"%VP%" -c "import pywxdump, sqlite3, Cryptodome; print('OK', pywxdump.__version__)"
if errorlevel 1 goto fail

echo.
echo   ============================================
echo     All dependencies installed.
echo.
echo     Next: right-click run_getkey.bat
echo           and choose "Run as administrator"
echo   ============================================
echo.
pause
exit /b 0

:fail
echo.
echo   [X] Setup failed. Check the messages above.
echo.
pause
exit /b 1
