@echo off
setlocal
cd /d "%~dp0"

rem Um .venv que ja funciona e reaproveitado. Um quebrado e recriado.
.venv\Scripts\python -c "" >nul 2>nul && goto :dependencias

rem So vale um Python que realmente executa: o "py" pode listar instalacoes ja removidas.
set "PY="
for %%V in (3.12 3.13 3.11 3.14) do call :testar py -%%V
call :testar python
if not defined PY goto :sem_python

echo Criando o ambiente com: %PY%
call %PY% -m venv --clear .venv || goto :falhou

:dependencias
.venv\Scripts\python -m pip install --upgrade pip || goto :falhou
.venv\Scripts\python -m pip install -e . || goto :falhou
echo.
echo Pronto. Abra o airken com iniciar.bat
pause
exit /b 0

:sem_python
echo Nenhum Python 3.11 a 3.14 de 64 bits funcionando foi encontrado.
echo Instale o 3.12 com o comando abaixo, ou em https://www.python.org/downloads/
echo.
echo     winget install -e --id Python.Python.3.12
echo.
echo Depois feche esta janela e rode instalar.bat de novo.
:falhou
pause
exit /b 1

:testar
if defined PY exit /b
call %* -c "import sys; sys.exit(not ((3, 11) <= sys.version_info < (3, 15) and sys.maxsize > 2**32))" >nul 2>nul && set "PY=%*"
exit /b
