<#
.SYNOPSIS
  Fails if a Windows executable needs the Visual C++ Redistributable.

.DESCRIPTION
  A fresh Windows 10/11 installation does not always carry the Visual C++
  Redistributable (vcruntime140.dll, vcruntime140_1.dll, msvcp140*.dll). A
  GPUbnb binary that imports one of them starts on the CI runner, where Visual
  Studio installed the redistributable, and then fails on the provider's PC
  with "VCRUNTIME140.dll was not found". GitHub runners cannot reproduce that
  machine, so this script reads the PE import table itself (normal and delayed
  imports) and refuses any import of those DLLs.

  The Universal CRT (api-ms-win-crt-*.dll, ucrtbase.dll) is part of Windows 10
  and later and stays allowed.

  Pure PowerShell, no dumpbin: it runs on Windows, Linux and macOS PowerShell 7.
#>
param(
    [Parameter(Mandatory = $true)]
    [string[]]$Path,
    # Print the import list of each file.
    [switch]$ShowImports
)

$ErrorActionPreference = 'Stop'

$ForbiddenPattern = '^(vcruntime140(_1)?|msvcp140(_1|_2|_atomic_wait|_codecvt_ids)?|concrt140|vccorlib140)\.dll$'

function Get-UInt16([byte[]]$b, [int]$o) { return [System.BitConverter]::ToUInt16($b, $o) }
function Get-UInt32([byte[]]$b, [int]$o) { return [System.BitConverter]::ToUInt32($b, $o) }

function Get-PeImportedDll {
    param([Parameter(Mandatory = $true)][string]$File)

    $b = [System.IO.File]::ReadAllBytes((Resolve-Path -LiteralPath $File).ProviderPath)
    if ($b.Length -lt 0x40 -or $b[0] -ne 0x4D -or $b[1] -ne 0x5A) { throw "$File is not a PE file (missing MZ header)." }
    $pe = [int](Get-UInt32 $b 0x3C)
    if ($pe -le 0 -or $pe + 24 -gt $b.Length -or (Get-UInt32 $b $pe) -ne 0x00004550) { throw "$File has no PE signature." }

    $coff = $pe + 4
    $sectionCount = Get-UInt16 $b ($coff + 2)
    $optionalSize = Get-UInt16 $b ($coff + 16)
    $opt = $coff + 20
    $magic = Get-UInt16 $b $opt
    switch ($magic) {
        0x20B { $dirCountOffset = $opt + 108; $dirOffset = $opt + 112 }
        0x10B { $dirCountOffset = $opt + 92; $dirOffset = $opt + 96 }
        default { throw "$File has an unknown optional header magic 0x$('{0:X}' -f $magic)." }
    }
    $dirCount = Get-UInt32 $b $dirCountOffset

    $sections = @()
    $sectionTable = $opt + $optionalSize
    for ($i = 0; $i -lt $sectionCount; $i++) {
        $s = $sectionTable + 40 * $i
        $virtualSize = Get-UInt32 $b ($s + 8)
        $rawSize = Get-UInt32 $b ($s + 16)
        $sections += [pscustomobject]@{
            Va   = [int64](Get-UInt32 $b ($s + 12))
            Size = [int64][Math]::Max($virtualSize, $rawSize)
            Raw  = [int64](Get-UInt32 $b ($s + 20))
        }
    }
    $toOffset = {
        param([int64]$rva)
        foreach ($section in $sections) {
            if ($rva -ge $section.Va -and $rva -lt $section.Va + $section.Size) {
                return [int64]($rva - $section.Va + $section.Raw)
            }
        }
        throw "$File : RVA 0x$('{0:X}' -f $rva) is outside every section."
    }
    $readName = {
        param([int64]$rva)
        $start = & $toOffset $rva
        $end = $start
        while ($end -lt $b.Length -and $b[$end] -ne 0) { $end++ }
        return [System.Text.Encoding]::ASCII.GetString($b, [int]$start, [int]($end - $start))
    }

    $names = [System.Collections.Generic.List[string]]::new()
    # Directory 1: import table, 20-byte descriptors, name RVA at +12.
    if ($dirCount -gt 1) {
        $rva = Get-UInt32 $b ($dirOffset + 8)
        if ($rva -ne 0) {
            $d = & $toOffset $rva
            while ($true) {
                $nameRva = Get-UInt32 $b ($d + 12)
                $thunk = Get-UInt32 $b ($d + 16)
                if ($nameRva -eq 0 -and $thunk -eq 0) { break }
                $names.Add((& $readName $nameRva))
                $d += 20
            }
        }
    }
    # Directory 13: delay-load imports, 32-byte descriptors, name RVA at +4.
    if ($dirCount -gt 13) {
        $rva = Get-UInt32 $b ($dirOffset + 13 * 8)
        if ($rva -ne 0) {
            $d = & $toOffset $rva
            while ($true) {
                $attributes = Get-UInt32 $b $d
                $nameRva = Get-UInt32 $b ($d + 4)
                if ($nameRva -eq 0) { break }
                if (($attributes -band 1) -eq 0) { throw "$File uses legacy VA-based delay imports; refusing to guess." }
                $names.Add((& $readName $nameRva))
                $d += 32
            }
        }
    }
    return , $names.ToArray()
}

$failures = @()
foreach ($file in $Path) {
    $imports = Get-PeImportedDll -File $file
    if ($imports.Count -eq 0) { throw "$file imports no DLL at all; the parser is probably wrong." }
    if ($ShowImports) { Write-Host "$file imports: $($imports -join ', ')" }
    $forbidden = @($imports | Where-Object { $_.ToLowerInvariant() -match $ForbiddenPattern })
    if ($forbidden.Count -gt 0) {
        $failures += "$file needs the Visual C++ Redistributable: $($forbidden -join ', ')"
    } else {
        Write-Host "OK $file : no Visual C++ Redistributable import ($($imports.Count) DLL)."
    }
}
if ($failures.Count -gt 0) { throw ($failures -join [Environment]::NewLine) }
