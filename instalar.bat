@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul || (echo Instale o Python 3.12 em https://www.python.org/downloads/ e rode de novo. & pause & exit /b 1)
if not exist .venv (py -3.12 -m venv .venv || py -3 -m venv .venv) || (pause & exit /b 1)
.venv\Scripts\python -m pip install --upgrade pip || (pause & exit /b 1)
.venv\Scripts\python -m pip install -e . || (pause & exit /b 1)
echo.
echo Pronto. Abra o airken com iniciar.bat
pause
