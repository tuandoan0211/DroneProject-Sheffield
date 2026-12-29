@echo off
setlocal
chcp 65001 >nul
title Sheffield WebGIS
cd /d "%~dp0"

set "PY=C:\venv\sheffield\Scripts\python.exe"
if not "%SHEFFIELD_PY%"=="" set "PY=%SHEFFIELD_PY%"
if not exist "%PY%" (
    echo Khong thay Python tai %PY%. Xem README.md de tao moi truong,
    echo hoac dat bien SHEFFIELD_PY tro toi python.exe.
    pause
    exit /b 1
)
if "%SHEFFIELD_DATA%"=="" (set "DATA=%CD%\data") else (set "DATA=%SHEFFIELD_DATA%")

rem Dang chay roi thi chi mo lai trinh duyet, khong chay hai ban
curl -s -m 3 http://127.0.0.1:5510/api/trang-thai | findstr /c:"khu_bay" >nul
if not errorlevel 1 (
    echo Web dang chay san tai http://localhost:5510
    if "%KHONG_MO_TRINH_DUYET%"=="" start "" http://localhost:5510
    exit /b 0
)

echo [1/3] Tim cong trong
for /f "tokens=1,2" %%a in ('call "%PY%" scripts\chon_cong.py') do (
    set "CONG_WEB=%%a"
    set "SHEFFIELD_CONG_TITILER=%%b"
)
if "%CONG_WEB%"=="" (
    echo Khong tim duoc cong trong.
    pause
    exit /b 1
)

echo [2/3] TiTiler
docker info >nul 2>&1
if errorlevel 1 (
    echo Docker chua chay. Web van mo duoc nhung khong co lop anh. Mo Docker Desktop roi chay lai file nay.
    goto web
)
rem Chi dung toi container ten sheffield-titiler, khong dung container cua project khac
docker rm -f sheffield-titiler >nul 2>&1
docker run -d --name sheffield-titiler --memory 1g -p 127.0.0.1:%SHEFFIELD_CONG_TITILER%:8000 ^
 -v "%DATA%\processed:/data/processed:ro" -v "%DATA%\analysis:/data/analysis:ro" ^
 ghcr.io/developmentseed/titiler:latest ^
 uvicorn titiler.application.main:app --host 0.0.0.0 --port 8000 --workers 1 >nul
if errorlevel 1 (
    echo TiTiler khong khoi dong duoc. Cong %SHEFFIELD_CONG_TITILER% co the dang ban:
    docker ps --filter "publish=%SHEFFIELD_CONG_TITILER%"
    echo Web van mo, muc Nguon du lieu se bao loi TiTiler.
)

:web
echo [3/3] May chu web: http://localhost:%CONG_WEB%
if "%KHONG_MO_TRINH_DUYET%"=="" start "" http://localhost:%CONG_WEB%
echo Giu cua so nay mo khi dung ban do. Nhan Ctrl+C de dung.
"%PY%" server.py --cong %CONG_WEB%
pause
