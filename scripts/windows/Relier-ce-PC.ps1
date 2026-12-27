# Relie l'agent de ce PC au site public GPUbnb. Demande le code de liaison du site (Mes machines). En cas d'echec, tout est remis comme avant.
param(
  [string]$Code,
  [string]$ApiUrl = 'https://gpubnb.onrender.com',
  [string]$Data = "$env:ProgramData\GPUbnb",
  [string]$Agent = "$env:ProgramFiles\GPUbnb\gpubnb-agent.exe",
  [switch]$NoService
)
$ErrorActionPreference = 'Stop'
$config = Join-Path $Data 'config.json'
if (-not (Test-Path $config) -or -not (Test-Path $Agent)) { throw "L'agent GPUbnb n'est pas installé sur ce PC." }
if (-not $Code) { $Code = Read-Host 'Code de liaison affiché sur le site (10 caractères)' }
$Code = $Code.Trim().ToUpperInvariant()
if ($Code -notmatch '^[A-F0-9]{10}$') { throw 'Ce code ne ressemble pas à un code de liaison : 10 caractères, chiffres et lettres de A à F.' }

$before = [IO.File]::ReadAllBytes($config)
$backup = Join-Path $Data ('config.json.avant-liaison-' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
[IO.File]::WriteAllBytes($backup, $before)
$linked = $false
try {
  if (-not $NoService) { Stop-Service GPUbnbAgent -Force }
  $json = [Text.Encoding]::UTF8.GetString($before).TrimStart([char]0xFEFF) | ConvertFrom-Json
  $json.apiUrl = $ApiUrl
  [IO.File]::WriteAllText($config, ($json | ConvertTo-Json -Depth 10), (New-Object Text.UTF8Encoding $false))
  $ErrorActionPreference = 'Continue'
  $answer = & $Agent link $Code 2>&1 | Out-String
  $ErrorActionPreference = 'Stop'
  if ($LASTEXITCODE -ne 0) {
    if ($answer -match 'agent_key_already_registered') { throw 'Ce PC est déjà relié à un autre compte GPUbnb. Connectez-vous avec ce compte.' }
    if ($answer -match 'invalid_or_expired_link_code') { throw 'Ce code a expiré ou a déjà servi. Créez-en un nouveau sur le site.' }
    throw "La liaison a échoué : $answer"
  }
  $linked = $true
} finally {
  if (-not $linked) { [IO.File]::WriteAllBytes($config, $before) }
  if (-not $NoService) { Start-Service GPUbnbAgent }
}
Write-Host "C'est fait : ce PC est relié à $ApiUrl." -ForegroundColor Green
Write-Host "Ancien réglage gardé ici : $backup"
