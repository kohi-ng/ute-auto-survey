@echo off
chcp 65001 >nul
cd /d "%~dp0"

echo ==============================================
echo   HCMUTE Auto Khao Sat - Khoi dong nhanh
echo ==============================================

if not exist ".venv\Scripts\python.exe" (
    echo [1/3] Dang tao moi truong Python (.venv)...
    python -m venv .venv
    if errorlevel 1 (
        echo LOI: Khong tim thay Python. Hay cai Python 3.10+ tu https://python.org
        pause
        exit /b 1
    )
    echo [2/3] Dang cai dat Playwright...
    .venv\Scripts\pip.exe install --upgrade pip
    .venv\Scripts\pip.exe install -r requirements.txt
)

echo [3/3] Dang mo giao dien HCMUTE Auto Khao Sat...
.venv\Scripts\python.exe app.py
pause
