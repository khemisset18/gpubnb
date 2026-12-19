<#
.SYNOPSIS
  Removes GPUbnb OS installed by Install-GpubnbOs.ps1 and gives the space back
  to C:. Removes only what the install recorded in gpubnb-os-install.json:
  the "GPUbnb OS" firmware entry, \EFI\gpubnb, and the two partitions it
  created (checked by their GUIDs, on the same disk). Windows is not touched
  otherwise.
#>
[CmdletBinding()]
param(
    [string]$StateDirectory = (Join-Path $env:ProgramData 'GPUbnb'),
    [switch]$Yes
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

function Say([string]$Message) { Write-Host "GPUbnb OS : $Message" }

$principal = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw 'Lancez en administrateur.' }
if (-not $Yes) { throw 'Ajoutez -Yes pour confirmer.' }
$statePath = Join-Path $StateDirectory 'gpubnb-os-install.json'
if (-not (Test-Path -LiteralPath $statePath)) { Say 'rien à désinstaller.'; return }
$state = Get-Content -LiteralPath $statePath -Raw | ConvertFrom-Json
$names = @($state.PSObject.Properties.Name)
$problems = @()

# The one-time boot, if a switch was pending, then the entry itself.
& "$env:SystemRoot\System32\bcdedit.exe" /deletevalue '{fwbootmgr}' bootsequence 2>&1 | Out-Null
if ($names -contains 'bootEntry') {
    if ($state.bootEntry -notmatch '^\{[0-9a-f-]{36}\}$') { throw "Entrée de démarrage invalide : $($state.bootEntry)" }
    $description = & "$env:SystemRoot\System32\bcdedit.exe" /enum $state.bootEntry 2>&1 | Out-String
    if ($LASTEXITCODE -eq 0) {
        if ($description -notmatch 'GPUbnb OS') { throw "L'entrée $($state.bootEntry) n'est pas celle de GPUbnb OS : rien n'est supprimé." }
        & "$env:SystemRoot\System32\bcdedit.exe" /delete $state.bootEntry | Out-Null
        if ($LASTEXITCODE -ne 0) { $problems += 'entrée de démarrage' }
    }
}

if ($names -contains 'efiFolder') {
    $letter = (68..90 | ForEach-Object { [char]$_ } | Where-Object { -not (Test-Path "${_}:\") } | Select-Object -Last 1)
    & "$env:SystemRoot\System32\mountvol.exe" "${letter}:" /S | Out-Null
    try {
        $folder = "${letter}:\EFI\gpubnb"
        if (Test-Path -LiteralPath $folder) { Remove-Item -LiteralPath $folder -Recurse -Force }
    } catch { $problems += '\EFI\gpubnb' } finally { & "$env:SystemRoot\System32\mountvol.exe" "${letter}:" /D | Out-Null }
}

$disk = Get-Disk -Number $state.diskNumber
if ($disk.UniqueId -ne $state.diskUniqueId) { throw "Le disque $($state.diskNumber) n'est plus celui de l'installation : partitions conservées." }
foreach ($key in 'dataPartitionGuid', 'systemPartitionGuid') {
    if ($names -notcontains $key) { continue }
    $partition = Get-Partition -DiskNumber $disk.Number | Where-Object { $_.Guid -eq $state.$key }
    if ($partition) {
        try { Remove-Partition -InputObject $partition -Confirm:$false } catch { $problems += $key }
    }
}

if ($names -contains 'windowsShrunkBytes') {
    $max = (Get-PartitionSupportedSize -DriveLetter C).SizeMax
    $current = (Get-Partition -DriveLetter C).Size
    if ($max -gt $current) {
        try { Resize-Partition -DriveLetter C -Size $max } catch { $problems += 'agrandissement de C:' }
    }
}

if ($problems.Count -gt 0) { throw "Désinstallation incomplète : $($problems -join ', '). Le fichier $statePath est conservé." }
Remove-Item -LiteralPath $statePath -Force
Say 'désinstallé ; l''espace est rendu à C:.'
