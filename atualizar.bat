@echo off
chcp 65001 >nul
cd /d "%~dp0"
rem Tudo num bloco só: o git pode trocar este arquivo enquanto ele roda.
(
  if "%~1"=="abrir" (
    rem Chamado pelo próprio airken, que está terminando de fechar.
    timeout /t 3 /nobreak >nul
  ) else (
    echo Feche o airken antes de continuar.
  )
  if exist .git (
    where git >nul 2>nul || (echo O Git não foi encontrado. Instale em https://git-scm.com/download/win e rode de novo. & pause & exit /b 1)
    echo Baixando a versão nova...
    git pull --ff-only || (echo Não foi possível atualizar. Verifique a internet e se você alterou arquivos desta pasta. & pause & exit /b 1)
  ) else (
    echo Esta pasta não veio do Git: baixe a versão nova e copie por cima desta antes de continuar.
  )
  if not exist .venv\Scripts\python.exe (echo Rode instalar.bat primeiro. & pause & exit /b 1)
  echo Atualizando as dependências...
  .venv\Scripts\python -m pip install -e . || (echo A instalação falhou. Veja a mensagem acima. & pause & exit /b 1)
  if "%~1"=="abrir" (start "airken" /min iniciar.bat & exit)
  echo.
  echo Pronto. Abra o airken com iniciar.bat
  pause
  exit /b 0
)
