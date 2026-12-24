@echo off
rem Start this inside the remote desktop, after you logged on to SAP there. Leave the window open.
title SAP Doctor
:again
powershell.exe -NoProfile -ExecutionPolicy Bypass -STA -File "%~dp0worker.ps1" -Folder "%~dp0."
if %errorlevel%==7 goto again
echo.
pause
