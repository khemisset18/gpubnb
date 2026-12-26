@echo off
chcp 65001 >nul
title GPUbnb - PC 1 - MODE TEST, FONDS SANS VALEUR
set "APP=%~dp0.."
if exist "%~dp0programme\asset-exchange\app\run.sh" set "APP=%~dp0programme\asset-exchange\app"
wsl.exe -d Ubuntu -e true >nul 2>&1
if errorlevel 1 (
  echo Ubuntu n'est pas installé sur ce PC. Dans PowerShell : wsl --install -d Ubuntu
  pause
  exit /b 1
)
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0ordinateur.ps1" -Role pc1
pause
