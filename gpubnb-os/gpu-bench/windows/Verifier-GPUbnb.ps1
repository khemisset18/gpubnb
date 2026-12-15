<#
.SYNOPSIS
  Préparation Windows du banc GPUbnb : vérifications en lecture seule.

.DESCRIPTION
  1. Vérifie l'empreinte SHA-256 de l'ISO téléchargée contre le fichier SHA256SUMS.
  2. Affiche la carte graphique vue par Windows.
  3. Affiche l'état de BitLocker et de Secure Boot si la console est en administrateur.
  4. Liste les disques USB branchés, pour choisir la bonne clé dans Rufus.

  Ce script ne modifie rien : ni disque, ni partition, ni démarrage, ni registre.
  Il ne formate pas la clé : c'est Rufus qui le fait, après votre confirmation.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File .\Verifier-GPUbnb.ps1 -Iso .\gpubnb-gpu-bench.iso -Sums .\SHA256SUMS
#>
param(
  [Parameter(Mandatory = $true)][string]$Iso,
  [Parameter(Mandatory = $true)][string]$Sums
)
$ErrorActionPreference = 'Stop'

Write-Host "== 1. Empreinte de l'ISO" -ForegroundColor Cyan
$expected = (Get-Content -LiteralPath $Sums | Where-Object { $_ -match 'gpubnb-gpu-bench\.iso$' } | Select-Object -First 1) -split '\s+' | Select-Object -First 1
$actual = (Get-FileHash -LiteralPath $Iso -Algorithm SHA256).Hash.ToLowerInvariant()
if (-not $expected) { Write-Host "SHA256SUMS ne cite pas gpubnb-gpu-bench.iso" -ForegroundColor Red; exit 1 }
if ($actual -ne $expected.ToLowerInvariant()) {
  Write-Host "ÉCHEC : l'ISO ne correspond pas ($actual au lieu de $expected). Ne l'utilisez pas." -ForegroundColor Red
  exit 1
}
Write-Host "OK : $actual"

Write-Host "`n== 2. Carte graphique vue par Windows" -ForegroundColor Cyan
Get-CimInstance Win32_VideoController | Select-Object Name, PNPDeviceID, DriverVersion | Format-Table -AutoSize

Write-Host "== 3. Sécurité du démarrage" -ForegroundColor Cyan
$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if ($admin) {
  try { Write-Host ("Secure Boot actif : " + (Confirm-SecureBootUEFI)) } catch { Write-Host "Secure Boot : non lisible (BIOS hérité ?)" }
  try {
    Get-BitLockerVolume | Select-Object MountPoint, ProtectionStatus, VolumeStatus | Format-Table -AutoSize
    Write-Host "Si BitLocker est actif : notez votre clé de récupération avant l'essai (https://aka.ms/myrecoverykey)." -ForegroundColor Yellow
  } catch { Write-Host "BitLocker : non disponible sur cette édition." }
} else {
  Write-Host "Console non administrateur : état BitLocker et Secure Boot non lus (facultatif)."
}

Write-Host "`n== 4. Disques USB branchés (la clé à utiliser dans Rufus)" -ForegroundColor Cyan
Get-Disk | Where-Object BusType -eq 'USB' | Select-Object Number, FriendlyName, @{n='Taille (Go)';e={[math]::Round($_.Size/1GB,1)}} | Format-Table -AutoSize
Write-Host "Aucune modification n'a été faite." -ForegroundColor Green
