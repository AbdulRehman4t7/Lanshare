@echo off
:: Builds a single-file LANShare.exe with PyInstaller  ->  dist\LANShare.exe
title LANShare - build .exe
cd /d "%~dp0"
set "PY=python"
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
if exist "D:\lanshare_venv\Scripts\python.exe" set "PY=D:\lanshare_venv\Scripts\python.exe"
"%PY%" -m pip install -r requirements.txt
if errorlevel 1 (
    echo Failed to install dependencies.
    pause & exit /b 1
)
"%PY%" tools\make_icon.py
"%PY%" -m PyInstaller --noconfirm --clean --onefile --windowed ^
    --collect-submodules lanshare --hidden-import psutil ^
    --name LANShare --icon assets\lanshare.ico main.py
echo.
echo Build finished. Your program is: dist\LANShare.exe
echo Copy that single file to both PCs (and run setup_firewall.bat as Admin once on both).
pause
