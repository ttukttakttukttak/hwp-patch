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
python "%~dp0patch.py" --restore %*
echo.
pause
