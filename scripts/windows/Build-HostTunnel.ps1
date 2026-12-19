<#
.SYNOPSIS
  Builds gpubnb-host-tunnel.exe for the Windows Host, with the Visual C++
  runtime linked in, and stages it as a Tauri sidecar.

.DESCRIPTION
  The tunnel used to be built with the default dynamic MSVC runtime, so it
  imported VCRUNTIME140.dll. GitHub's Windows runners have the Visual C++
  Redistributable installed, the provider's freshly installed PC may not: the
  tunnel then failed to start there. `+crt-static` links the C runtime into the
  executable (ring's C code follows it through the cc crate). The explicit
  --target keeps the flag off build scripts and proc-macros.

  Output: services/edge/target/x86_64-pc-windows-msvc/release/gpubnb-host-tunnel.exe, copied to
  apps/host-desktop/src-tauri/binaries/gpubnb-host-tunnel-<triple>.exe.
#>
$ErrorActionPreference = 'Stop'

$repo = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$triple = 'x86_64-pc-windows-msvc'

$previousRustFlags = $env:RUSTFLAGS
try {
    $env:RUSTFLAGS = (@($previousRustFlags, '-C target-feature=+crt-static') | Where-Object { $_ }) -join ' '
    cargo build --manifest-path (Join-Path $repo 'services/edge/Cargo.toml') --release --target $triple --bin gpubnb-host-tunnel
    if ($LASTEXITCODE -ne 0) { throw "cargo build of gpubnb-host-tunnel failed with exit code $LASTEXITCODE." }
} finally {
    $env:RUSTFLAGS = $previousRustFlags
}

$built = Join-Path $repo "services/edge/target/$triple/release/gpubnb-host-tunnel.exe"
if (-not (Test-Path -LiteralPath $built -PathType Leaf)) { throw 'Host tunnel sidecar was not generated.' }

& (Join-Path $PSScriptRoot 'Assert-NoMsvcRuntimeImport.ps1') -Path $built -ShowImports

$binaries = Join-Path $repo 'apps/host-desktop/src-tauri/binaries'
New-Item -ItemType Directory -Force $binaries | Out-Null
Copy-Item -LiteralPath $built (Join-Path $binaries "gpubnb-host-tunnel-$triple.exe") -Force
Write-Host "Built $built"
