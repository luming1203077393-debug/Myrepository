@echo off
setlocal enabledelayedexpansion
set FOUND=0
for /f "tokens=5" %%p in ('netstat -ano ^| findstr ":8765" ^| findstr "LISTENING"') do (
  taskkill /f /pid %%p >nul 2>&1
  set FOUND=1
)
if "!FOUND!"=="1" (echo Wx assistant stopped.) else (echo Not running.)
timeout /t 2 /nobreak >nul
