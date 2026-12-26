@echo off
title SB Website Research v1.8
cd /d %~dp0
where node >nul 2>nul
if errorlevel 1 (
  echo Node.js was not found. Please install Node.js from https://nodejs.org first, then run START.bat again.
  pause
  exit /b
)
where python >nul 2>nul
if errorlevel 1 (
  echo Python was not found - the PDF Editor needs it.
  echo Please install Python from https://www.python.org/downloads/
  echo During install, tick "Add python.exe to PATH". Then run START.bat again.
  echo Website Research still starts now, but Upload PDF will not work until Python is installed.
) else (
  if not exist pdf-editor\venv\Scripts\python.exe (
    echo First-time PDF Editor setup, please wait...
    python -m venv pdf-editor\venv
    pdf-editor\venv\Scripts\python.exe -m pip install --upgrade pip
    pdf-editor\venv\Scripts\python.exe -m pip install -r pdf-editor\requirements.txt
  )
)
echo Closing any old SB Website Research still running on port 8791...
powershell -NoProfile -Command "Get-NetTCPConnection -LocalPort 8791 -State Listen -ErrorAction SilentlyContinue | ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }"
timeout /t 1 /nobreak >nul
echo SB Website Research v1.8 is starting...
echo Keep this window open while you use the software.
start "" http://127.0.0.1:8791
node server.mjs
pause
