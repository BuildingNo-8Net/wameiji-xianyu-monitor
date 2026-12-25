@echo off
chcp 65001 >nul
cd /d "%~dp0app"
if exist "..\runtime\pythonw.exe" (start "" "..\runtime\pythonw.exe" server.py %*) else (start "" pythonw server.py %*)
