@echo off
rem Runs SAP Doctor from this folder, with a Python that is new enough, also if Windows would start an older one.
setlocal
set "PYTHONPATH=%~dp0src"
set "NEW=import sys; sys.exit(sys.version_info < (3, 11))"
set "PY="
call :try py -3
call :try python
for %%r in ("%LocalAppData%\Programs\Python" "%LocalAppData%\Python" "%ProgramFiles%" "%SystemDrive%") do (
  for /f "delims=" %%d in ('dir /b /ad /o-n "%%~r\python*3*" 2^>nul') do call :try "%%~r\%%d\python.exe"
)
if defined PY goto run
echo SAP Doctor needs Python 3.11 or newer on this PC. Install it from https://www.python.org/downloads/ and try again.
echo If SAP runs in a remote desktop, start this file on your own PC and not in the remote desktop.
exit /b 1
:run
%PY% -m sapdoctor %*
exit /b %errorlevel%
:try
if defined PY exit /b
%* -c "%NEW%" >nul 2>&1
if not errorlevel 1 set PY=%*
exit /b
