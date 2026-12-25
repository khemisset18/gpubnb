@echo off
chcp 65001 >nul
title GPUbnb - restaurer un portefeuille - MODE TEST, FONDS SANS VALEUR
set "APP=%~dp0.."
if exist "%~dp0programme\asset-exchange\app\run.sh" set "APP=%~dp0programme\asset-exchange\app"
wsl.exe -d Ubuntu -e true >nul 2>&1
if errorlevel 1 (
  echo Ubuntu n'est pas installé sur ce PC. Lancez d'abord INSTALLER-UBUNTU.
  pause
  exit /b 1
)
wsl.exe -d Ubuntu --cd "%APP%" -e bash ./run.sh restore
pause
