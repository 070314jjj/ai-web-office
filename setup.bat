@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
title 한솔 웹스튜디오 - 설치

echo ============================================================
echo   한솔 웹스튜디오 - AI 웹 제작 회사 설치
echo ============================================================
echo.

set "PY="
where py >nul 2>nul
if not errorlevel 1 set "PY=py -3"
if not defined PY (
  where python >nul 2>nul
  if not errorlevel 1 set "PY=python"
)
if not defined PY (
  echo [오류] Python 3.11 이상이 필요합니다.
  echo        https://www.python.org/downloads 에서 설치할 때
  echo        "Add python.exe to PATH" 를 꼭 체크하세요.
  pause
  exit /b 1
)
echo [1/5] Python 확인
%PY% --version

echo.
echo [2/5] 가상환경 .venv 만들기...
if not exist ".venv\Scripts\python.exe" (
  %PY% -m venv .venv
  if errorlevel 1 (
    echo [오류] 가상환경 생성에 실패했습니다.
    pause
    exit /b 1
  )
)
set "VPY=.venv\Scripts\python.exe"

echo.
echo [3/5] 패키지 설치... ^(playwright^)
"%VPY%" -m pip install --upgrade pip
"%VPY%" -m pip install -r requirements.txt
if errorlevel 1 (
  echo [오류] 패키지 설치에 실패했습니다. 인터넷 연결을 확인하세요.
  pause
  exit /b 1
)

echo.
echo [4/5] 검수용 Chromium 브라우저 설치... 약 150MB, 1~2분
"%VPY%" -m playwright install chromium
if errorlevel 1 (
  echo [안내] Chromium 설치에 실패했습니다. 인터넷 연결을 확인하세요.
  echo        설치 없이도 정적 검수 모드로 동작합니다.
)

echo.
echo [5/5] 설정 파일 준비...
if not exist ".env" copy ".env.example" ".env" >nul
if not exist "config.json" copy "config.example.json" "config.json" >nul
echo   - .env 파일에 GEMINI_API_KEY / GROQ_API_KEY 를 넣어 주세요.
echo   - config.json 에서 모델과 배포 설정을 바꿀 수 있습니다.

echo.
echo ============================================================
echo   설치 완료! 이제 start.bat 을 더블클릭하면 사장실이 열립니다.
echo ============================================================
pause
