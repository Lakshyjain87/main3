@echo off
REM ============================================================
REM  Disposition Dashboard - build.bat
REM  Builds DispositionDashboard.exe from the existing source.
REM  No application code is changed by this script.
REM ============================================================

echo Checking Python...
python --version >nul 2>&1
if errorlevel 1 (
    echo Python was not found. Install Python 3.11+ from https://www.python.org/downloads/
    echo and check "Add python.exe to PATH" during install, then re-run this script.
    pause
    exit /b 1
)

echo Installing/upgrading required packages...
python -m pip install --upgrade pip >nul
python -m pip install -r requirements.txt
python -m pip install pyinstaller

echo.
echo Building DispositionDashboard.exe ...
pyinstaller --noconfirm launcher.spec

echo.
if exist dist\DispositionDashboard.exe (
    echo SUCCESS: dist\DispositionDashboard.exe has been created.
    echo Copy DispositionDashboard.exe together with a filled-in .env
    echo file (see .env.example) into one folder before sharing/running.
) else (
    echo Build finished but the exe was not found - check the log above for errors.
)
pause
