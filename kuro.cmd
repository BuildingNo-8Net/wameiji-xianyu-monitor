@echo off
chcp 65001 >nul
set "PYTHONUTF8=1"
if exist "%~dp0runtime\python.exe" ("%~dp0runtime\python.exe" -X utf8 "%~dp0app\cli.py" %*) else (python -X utf8 "%~dp0app\cli.py" %*)
