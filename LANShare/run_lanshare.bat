@echo off
title LANShare - LAN-Based File Transfer
cd /d "%~dp0"
set "PY=python"
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
if exist "D:\lanshare_venv\Scripts\python.exe" set "PY=D:\lanshare_venv\Scripts\python.exe"
"%PY%" --version >nul 2>&1
if errorlevel 1 (
    echo Python is not installed or not in PATH. Install Python 3.9+ from python.org
    pause & exit /b 1
)
"%PY%" -c "import PySide6, psutil" >nul 2>&1
if errorlevel 1 (
    echo Installing required packages (one time only, needs internet)...
    "%PY%" -m pip install -r requirements.txt
    if errorlevel 1 (
        echo.
        echo Could not install PySide6/psutil. Connect to internet once to install,
        echo or run the built dist\LANShare.exe on offline PCs.
        pause & exit /b 1
    )
)
"%PY%" main.py %*
if errorlevel 1 pause
