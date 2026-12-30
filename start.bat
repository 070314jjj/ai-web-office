@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
title 한솔 웹스튜디오 - 사장실 서버
set "PYTHONUTF8=1"

set "VPY="
if exist ".venv\Scripts\python.exe" set "VPY=.venv\Scripts\python.exe"
if not defined VPY (
  where py >nul 2>nul
  if not errorlevel 1 set "VPY=py -3"
)
if not defined VPY (
  where python >nul 2>nul
  if not errorlevel 1 set "VPY=python"
)
if not defined VPY (
  echo [오류] Python 이 없습니다. setup.bat 을 먼저 실행하세요.
  pause
  exit /b 1
)

if not exist ".env" copy ".env.example" ".env" >nul
if not exist "config.json" copy "config.example.json" "config.json" >nul

echo.
echo   한솔 웹스튜디오 사장실 서버를 시작합니다...
echo   브라우저가 자동으로 http://localhost:8765 를 엽니다.
echo   종료하려면 이 창에서 Ctrl+C 를 누르세요.
echo.
%VPY% server.py --open %*
if errorlevel 1 (
  echo.
  echo [오류] 서버가 비정상 종료되었습니다. setup.bat 을 먼저 실행했는지 확인하세요.
  pause
)
