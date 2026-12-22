@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (echo Rode instalar.bat primeiro. & pause & exit /b 1)
.venv\Scripts\python -m airken
if errorlevel 1 pause
