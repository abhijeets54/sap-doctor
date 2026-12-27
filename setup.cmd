@echo off
rem Double-click this file once. It asks where SAP runs, where fixes are allowed and which AI you use.
call "%~dp0sap-doctor.cmd" setup %*
echo.
pause
