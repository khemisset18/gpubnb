<#
.SYNOPSIS
  Installs GPUbnb OS on the internal disk next to Windows, without touching
  Windows' files or its default boot entry (docs/HOST_WINDOWS.md §4 ter).

.DESCRIPTION
  1. Checks: administrator, UEFI, GPT disk, enough free space on C:.
  2. Shrinks C: and creates two partitions after it:
       GPUBNBOS   FAT32, SystemSizeGB: the GPUbnb OS files (VM host ISO) and
                  gpubnb\host.json (Windows machine id, API, one-time link code)
       data       raw (GPT type "Linux filesystem"), DataSizeGB: formatted ext4
                  by GPUbnb OS itself on first boot, for the renters' VM disks.
  3. Copies Debian's signed shim and GRUB to \EFI\gpubnb on the EFI partition
     and adds a firmware boot entry named exactly "GPUbnb OS" at the END of the
     boot order. Windows stays the default; the agent only ever uses one-time
     boots (bcdedit bootsequence).
  4. Saves what it created in %ProgramData%\GPUbnb\gpubnb-os-install.json, used
     by Uninstall-GpubnbOs.ps1.

  -DryRun prints the plan and changes nothing. Without -Yes, nothing is changed.

.EXAMPLE
  .\Install-GpubnbOs.ps1 -IsoPath .\gpubnb-vm-host.iso -IsoSha256 <hash> -AgentPath 'C:\Program Files\GPUbnb Host\gpubnb-agent.exe' -Yes
#>
[CmdletBinding()]
param(
    [string]$IsoPath,
    [string]$IsoSha256,
    [string]$SourceDirectory,
    [string]$AgentPath,
    [string]$WindowsMachineId,
    [string]$ApiUrl,
    [string]$LinkCode,
    [ValidateRange(2, 16)][int]$SystemSizeGB = 4,
    [ValidateRange(1, 2048)][int]$DataSizeGB = 100,
    [ValidateRange(5, 500)][int]$KeepFreeGB = 30,
    [string]$GrubConfigPath = (Join-Path $PSScriptRoot '..\..\gpubnb-os\vm-gpu\install\grub.cfg'),
    [string]$StateDirectory = (Join-Path $env:ProgramData 'GPUbnb'),
    [switch]$DryRun,
    [switch]$Yes
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

$Label = 'GPUBNBOS'
$EntryName = 'GPUbnb OS'
$BasicDataType = '{ebd0a0a2-b9e5-4433-87c0-68b6b72699c7}'
$LinuxDataType = '{0fc63daf-8483-4772-8e79-3d69d8477de4}'
$EspType = '{c12a7328-f81f-11d2-ba4b-00a0c93ec93b}'
$GB = 1GB

function Say([string]$Message) { Write-Host "GPUbnb OS : $Message" }
function Fail([string]$Message) { throw "GPUbnb OS : $Message" }

function Invoke-Native([string]$File, [string[]]$Arguments) {
    $output = & $File @Arguments 2>&1 | Out-String
    if ($LASTEXITCODE -ne 0) { Fail "$File $($Arguments -join ' ') a échoué ($LASTEXITCODE) : $output" }
    return $output
}

# ---------------------------------------------------------------- checks
$principal = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { Fail 'lancez en administrateur.' }
if ($env:firmware_type -ne 'UEFI') { Fail "le PC doit démarrer en UEFI (actuel : $($env:firmware_type))." }
if (-not $DryRun -and -not $Yes) { Fail 'ajoutez -Yes pour confirmer (ou -DryRun pour voir le plan).' }
if ([bool]$IsoPath -eq [bool]$SourceDirectory) { Fail 'donnez -IsoPath (avec -IsoSha256) ou -SourceDirectory.' }
if ($IsoPath -and $IsoSha256 -notmatch '^[0-9a-fA-F]{64}$') { Fail '-IsoSha256 est obligatoire avec -IsoPath.' }
if (-not (Test-Path -LiteralPath $GrubConfigPath -PathType Leaf)) { Fail "modèle GRUB introuvable : $GrubConfigPath" }

$statePath = Join-Path $StateDirectory 'gpubnb-os-install.json'
if (Test-Path -LiteralPath $statePath) { Fail "déjà installé ($statePath). Désinstallez d'abord." }
if (Get-Volume -FileSystemLabel $Label -ErrorAction SilentlyContinue) { Fail "une partition $Label existe déjà sur ce PC." }

# Identity of this PC for GPUbnb OS: the Windows machine and a 30-day link code.
if ($AgentPath) {
    $companion = (Invoke-Native $AgentPath @('companion-code', '--json')).Trim() | ConvertFrom-Json
    $WindowsMachineId = $companion.windowsMachineId
    $ApiUrl = $companion.apiUrl
    $LinkCode = $companion.linkCode
}
if ($WindowsMachineId -notmatch '^c[a-z0-9]{20,32}$') { Fail 'identifiant de machine Windows invalide (liez d''abord Windows).' }
if ($ApiUrl -notmatch '^https://[A-Za-z0-9.-]+(:[0-9]{1,5})?(/[A-Za-z0-9._~/-]*)?$') { Fail "adresse d'API invalide : $ApiUrl" }
if ($LinkCode -and $LinkCode -notmatch '^[A-F0-9]{10}$') { Fail 'code de liaison invalide.' }

$windowsPartition = Get-Partition -DriveLetter C
$disk = Get-Disk -Number $windowsPartition.DiskNumber
if ($disk.PartitionStyle -ne 'GPT') { Fail "le disque de Windows doit être en GPT (actuel : $($disk.PartitionStyle))." }
$esp = Get-Partition -DiskNumber $disk.Number | Where-Object { $_.GptType -eq $EspType } | Select-Object -First 1
if (-not $esp) { Fail 'partition EFI introuvable sur le disque de Windows.' }

$supported = Get-PartitionSupportedSize -DriveLetter C
# Partitions are aligned on 1 MiB boundaries: keep a little slack so the second
# one always fits in the space freed (CI: "Not enough available capacity").
$needed = [int64]($SystemSizeGB + $DataSizeGB) * $GB + 64MB
$shrinkable = $windowsPartition.Size - $supported.SizeMin
$freeOnC = (Get-Volume -DriveLetter C).SizeRemaining
if ($shrinkable -lt $needed) { Fail ("Windows ne peut libérer que {0:N0} Go sur C: ; il en faut {1}." -f ($shrinkable / $GB), ($SystemSizeGB + $DataSizeGB)) }
if ($freeOnC - $needed -lt [int64]$KeepFreeGB * $GB) { Fail ("il resterait moins de {0} Go libres sur C:. Réduisez -DataSizeGB." -f $KeepFreeGB) }

$bitlocker = $null
try { $bitlocker = (Get-BitLockerVolume -MountPoint 'C:' -ErrorAction Stop).ProtectionStatus } catch {}
if ("$bitlocker" -eq 'On') { Say "BitLocker est actif sur C: : il reste actif. Gardez votre clé de récupération à portée de main." }

$plan = [ordered]@{
    disk = $disk.Number
    shrinkWindowsByGB = $SystemSizeGB + $DataSizeGB
    windowsSizeAfterGB = [math]::Round(($windowsPartition.Size - $needed) / $GB, 1)
    systemPartition = "FAT32 $Label, $SystemSizeGB Go"
    dataPartition = "Linux, $DataSizeGB Go (formatée par GPUbnb OS au premier démarrage)"
    efiFolder = '\EFI\gpubnb'
    bootEntry = "$EntryName (en dernier ; Windows reste le démarrage par défaut)"
    windowsMachineId = $WindowsMachineId
    linkCode = [bool]$LinkCode
}
Say 'plan :'
$plan.GetEnumerator() | ForEach-Object { Write-Host ("  {0,-20} {1}" -f $_.Key, $_.Value) }
if ($DryRun) { Say 'aucune modification (DryRun).'; return }

# ---------------------------------------------------------------- source
$mountedIso = $null
$created = [ordered]@{ version = 1; diskNumber = $disk.Number; diskUniqueId = $disk.UniqueId }
$espLetter = $null
$mountDir = Join-Path $env:TEMP ('gpubnb-os-' + [guid]::NewGuid().ToString('N'))
try {
    if ($IsoPath) {
        $actual = (Get-FileHash -LiteralPath $IsoPath -Algorithm SHA256).Hash
        if ($actual -ne $IsoSha256.ToUpperInvariant()) { Fail "empreinte de l'image incorrecte : $actual" }
        $mountedIso = Mount-DiskImage -ImagePath (Resolve-Path -LiteralPath $IsoPath).Path -PassThru
        $isoLetter = ($mountedIso | Get-Volume).DriveLetter
        $SourceDirectory = "${isoLetter}:\"
    }
    foreach ($relative in 'live\vmlinuz', 'live\initrd.img', 'live\filesystem.squashfs', 'EFI\boot\bootx64.efi', 'EFI\boot\grubx64.efi') {
        $file = Join-Path $SourceDirectory $relative
        if (-not (Test-Path -LiteralPath $file -PathType Leaf)) { Fail "fichier manquant dans l'image : $relative" }
        if ((Get-Item -LiteralPath $file).Length -ge 4GB) { Fail "fichier trop grand pour FAT32 : $relative" }
    }
    $sourceBytes = (Get-ChildItem -LiteralPath $SourceDirectory -Recurse -File | Measure-Object -Sum Length).Sum
    if ($sourceBytes + 64MB -gt [int64]$SystemSizeGB * $GB) { Fail "l'image ne tient pas dans $SystemSizeGB Go." }

    # ------------------------------------------------------------ partitions
    Say "réduction de C: de $($SystemSizeGB + $DataSizeGB) Go…"
    Resize-Partition -DriveLetter C -Size ($windowsPartition.Size - $needed)
    $created.windowsShrunkBytes = $needed
    $system = New-Partition -DiskNumber $disk.Number -Size ([int64]$SystemSizeGB * $GB) -GptType $BasicDataType
    $created.systemPartitionGuid = $system.Guid
    $null = Format-Volume -Partition $system -FileSystem FAT32 -NewFileSystemLabel $Label -Confirm:$false
    $data = New-Partition -DiskNumber $disk.Number -Size ([int64]$DataSizeGB * $GB) -GptType $LinuxDataType
    $created.dataPartitionGuid = $data.Guid

    # ------------------------------------------------------------ files
    New-Item -ItemType Directory -Path $mountDir | Out-Null
    Add-PartitionAccessPath -DiskNumber $disk.Number -PartitionNumber $system.PartitionNumber -AccessPath "$mountDir\"
    # Copy-Item rather than robocopy: robocopy tries to set attributes on the
    # root of the target volume, which Windows refuses (error 87). Files from
    # an ISO are read-only: cleared so grub.cfg can be replaced.
    Get-ChildItem -LiteralPath $SourceDirectory -Force | Copy-Item -Destination "$mountDir\" -Recurse -Force
    Get-ChildItem -LiteralPath $mountDir -Recurse -Force -File | ForEach-Object { $_.Attributes = [IO.FileAttributes]::Normal }
    $grub = Get-Content -LiteralPath $GrubConfigPath -Raw
    New-Item -ItemType Directory -Force -Path "$mountDir\boot\grub", "$mountDir\.disk", "$mountDir\gpubnb" | Out-Null
    Remove-Item -LiteralPath "$mountDir\boot\grub\x86_64-efi\grub.cfg" -ErrorAction SilentlyContinue
    [IO.File]::WriteAllText("$mountDir\boot\grub\grub.cfg", $grub, [Text.UTF8Encoding]::new($false))
    [IO.File]::WriteAllText("$mountDir\.disk\gpubnb-os", "GPUbnb OS`n", [Text.UTF8Encoding]::new($false))
    $hostFile = [ordered]@{ windowsMachineId = $WindowsMachineId; apiUrl = $ApiUrl.TrimEnd('/'); dataPartitionGuid = $data.Guid.Trim('{}').ToLowerInvariant() }
    if ($LinkCode) { $hostFile.linkCode = $LinkCode }
    [IO.File]::WriteAllText("$mountDir\gpubnb\host.json", ($hostFile | ConvertTo-Json -Compress), [Text.UTF8Encoding]::new($false))
    foreach ($relative in 'live\filesystem.squashfs', 'live\vmlinuz', 'live\initrd.img') {
        if ((Get-FileHash "$SourceDirectory\$relative").Hash -ne (Get-FileHash "$mountDir\$relative").Hash) { Fail "copie corrompue : $relative" }
    }

    # ------------------------------------------------------------ EFI
    $espLetter = (68..90 | ForEach-Object { [char]$_ } | Where-Object { -not (Test-Path "${_}:\") } | Select-Object -Last 1)
    if (-not $espLetter) { Fail 'aucune lettre de lecteur libre pour la partition EFI.' }
    Invoke-Native "$env:SystemRoot\System32\mountvol.exe" @("${espLetter}:", '/S') | Out-Null
    $efiDir = "${espLetter}:\EFI\gpubnb"
    if (Test-Path -LiteralPath $efiDir) { Fail '\EFI\gpubnb existe déjà sur la partition EFI.' }
    New-Item -ItemType Directory -Path $efiDir | Out-Null
    $created.efiFolder = '\EFI\gpubnb'
    Copy-Item -LiteralPath "$SourceDirectory\EFI\boot\bootx64.efi" -Destination "$efiDir\shimx64.efi"
    Copy-Item -LiteralPath "$SourceDirectory\EFI\boot\grubx64.efi" -Destination "$efiDir\grubx64.efi"
    if (Test-Path -LiteralPath "$SourceDirectory\EFI\boot\mmx64.efi") { Copy-Item -LiteralPath "$SourceDirectory\EFI\boot\mmx64.efi" -Destination "$efiDir\mmx64.efi" }
    [IO.File]::WriteAllText("$efiDir\grub.cfg", $grub, [Text.UTF8Encoding]::new($false))

    # ------------------------------------------------------------ boot entry
    $copy = Invoke-Native "$env:SystemRoot\System32\bcdedit.exe" @('/copy', '{bootmgr}', '/d', $EntryName)
    $match = [regex]::Match($copy, '\{[0-9a-fA-F-]{36}\}')
    if (-not $match.Success) { Fail "identifiant de l'entrée de démarrage introuvable : $copy" }
    $entry = $match.Value.ToLowerInvariant()
    $created.bootEntry = $entry
    Invoke-Native "$env:SystemRoot\System32\bcdedit.exe" @('/set', $entry, 'path', '\EFI\gpubnb\shimx64.efi') | Out-Null
    Invoke-Native "$env:SystemRoot\System32\bcdedit.exe" @('/set', '{fwbootmgr}', 'displayorder', $entry, '/addlast') | Out-Null

    New-Item -ItemType Directory -Force -Path $StateDirectory | Out-Null
    [IO.File]::WriteAllText($statePath, ($created | ConvertTo-Json -Compress), [Text.UTF8Encoding]::new($false))
    Say "installé. Entrée de démarrage $entry ; Windows reste le démarrage par défaut."
} catch {
    Say "échec : $($_.Exception.Message)"
    Say 'retour en arrière…'
    if ($created.Contains('systemPartitionGuid') -or $created.Contains('bootEntry')) {
        New-Item -ItemType Directory -Force -Path $StateDirectory | Out-Null
        [IO.File]::WriteAllText($statePath, ($created | ConvertTo-Json -Compress), [Text.UTF8Encoding]::new($false))
        & (Join-Path $PSScriptRoot 'Uninstall-GpubnbOs.ps1') -StateDirectory $StateDirectory -Yes
    }
    throw
} finally {
    if ($espLetter -and (Test-Path "${espLetter}:\")) { & "$env:SystemRoot\System32\mountvol.exe" "${espLetter}:" /D | Out-Null }
    if (Test-Path -LiteralPath $mountDir) {
        if ($created.Contains('systemPartitionGuid')) {
            $p = Get-Partition | Where-Object { $_.Guid -eq $created.systemPartitionGuid }
            if ($p) { Remove-PartitionAccessPath -InputObject $p -AccessPath "$mountDir\" -ErrorAction SilentlyContinue }
        }
        # Never recursive: if the partition were still mounted here, a recursive
        # delete would erase it. An empty folder is all that may be removed.
        try { [IO.Directory]::Delete($mountDir, $false) } catch { Say "dossier temporaire laissé : $mountDir" }
    }
    if ($mountedIso) { Dismount-DiskImage -ImagePath $mountedIso.ImagePath | Out-Null }
}
