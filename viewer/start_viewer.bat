@echo off
setlocal
title viewer - crypto_asset_auto_trader
cd /d "%~dp0"

echo ============================================
echo   viewer  -  datalake 캔들 + 실험 산출물
echo ============================================
echo.

where node >nul 2>nul
if errorlevel 1 (
    echo [오류] Node.js 가 없습니다. https://nodejs.org 에서 24.x LTS 를 설치한 뒤 다시 실행하세요.
    echo.
    pause
    exit /b 1
)
for /f "tokens=*" %%v in ('node --version') do echo Node %%v

if not exist "node_modules\duckdb" (
    echo.
    echo 의존성이 없습니다. npm ci 로 설치합니다. 처음 한 번만, 1~3분 걸립니다.
    echo.
    call npm ci
    if errorlevel 1 (
        echo.
        echo [오류] npm ci 실패. 인터넷 연결과 Node 버전을 확인하세요.
        echo.
        pause
        exit /b 1
    )
)

if not exist "..\datalake\raw\binance_um\klines\symbol=BTCUSDT" (
    echo.
    echo [경고] datalake 에 BTCUSDT 캔들이 없습니다. 뷰어는 뜨지만 차트가 비어 있습니다.
    echo         수집: python platform/data/fetch_archive.py --symbol BTCUSDT --kind klines --interval 1m --start 2020-12-01 --end 2023-07-01
    echo.
)

set "PORT=3000"
netstat -ano | findstr ":3000 " | findstr "LISTENING" >nul 2>nul
if not errorlevel 1 (
    echo 포트 3000 이 이미 사용 중입니다. 3001 로 띄웁니다.
    echo   ^(이미 뷰어가 떠 있다면 이 창을 닫고 http://localhost:3000 을 여세요^)
    set "PORT=3001"
)

echo.
echo 서버를 시작합니다.  http://localhost:%PORT%
echo 이 창을 닫으면 서버가 멈춥니다. (Ctrl+C 로도 멈춥니다)
echo.

start "" "http://localhost:%PORT%"
node server.js

echo.
echo 서버가 종료되었습니다.
pause
