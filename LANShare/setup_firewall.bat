@echo off
:: Run ONCE as Administrator on BOTH PCs (right-click -> Run as administrator)
title LANShare - Windows Firewall setup
cd /d "%~dp0"
net session >nul 2>&1
if errorlevel 1 (
    echo This script must be run as Administrator.
    echo Right-click it and choose "Run as administrator".
    pause & exit /b 1
)
netsh advfirewall firewall delete rule name="LANShare TCP 50506" >nul 2>&1
netsh advfirewall firewall delete rule name="LANShare UDP 50505" >nul 2>&1
netsh advfirewall firewall delete rule name="LANShare App" >nul 2>&1
netsh advfirewall firewall add rule name="LANShare TCP 50506" dir=in action=allow protocol=TCP localport=50506 profile=any
netsh advfirewall firewall add rule name="LANShare UDP 50505" dir=in action=allow protocol=UDP localport=50505 profile=any
if exist "%~dp0dist\LANShare.exe" (
    netsh advfirewall firewall add rule name="LANShare App" dir=in action=allow program="%~dp0dist\LANShare.exe" profile=any
)
echo.
echo Done. LANShare can now discover PCs and transfer files over the LAN cable.
pause
