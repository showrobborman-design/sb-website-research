@echo off
title SB Website Research v1.9
cd /d %~dp0
where node >nul 2>nul
if errorlevel 1 (
  echo Node.js was not found. Please install Node.js from https://nodejs.org first, then run START.bat again.
  pause
  exit /b
)
echo Closing any old SB Website Research still running on port 8791...
powershell -NoProfile -Command "Get-NetTCPConnection -LocalPort 8791 -State Listen -ErrorAction SilentlyContinue | ForEach-Object { Stop-Process -Id $_.OwningProcess -Force -ErrorAction SilentlyContinue }"
timeout /t 1 /nobreak >nul
echo SB Website Research v1.9 is starting...
echo Keep this window open while you use the software.
start "" http://127.0.0.1:8791
node server.mjs
pause
