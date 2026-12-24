@echo off
rem Double-click this file once. It asks two questions, connects Claude Desktop and checks the way to SAP.
call "%~dp0sap-doctor.cmd" setup %*
echo.
pause
