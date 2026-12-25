@echo off
net session >nul 2>&1
if %errorlevel% neq 0 (
    powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    if errorlevel 1 (
        echo [ERROR] Administrator elevation failed. Right-click and run as administrator.
        pause
    )
    exit /b
)

chcp 65001 >nul
echo.
echo [주의] 한글(Hwp.exe)이 실행 중이면 먼저 닫아주세요.
echo.
python "%~dp0patch.py" %*
echo.
pause
