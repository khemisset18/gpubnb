param(
    [Parameter(Mandatory = $true)]
    [string]$InstallerPath,
    # The commit this build/verification run is for. When given, this proves
    # the installed gpubnb-agent.exe was actually built from this exact
    # commit, not some earlier stale build - see
    # docs/QUARANTINE_DIAGNOSTICS_SYSTEM.md #14/#15 for the real incident
    # (a two-day-old frozen binary silently missing the diagnostic loop) this
    # check makes structurally impossible to ship again unnoticed.
    [string]$ExpectedCommit
)

$ErrorActionPreference = 'Stop'

$installer = Get-Item -LiteralPath $InstallerPath -ErrorAction Stop
if ($installer.Length -lt 262144) {
    throw "Windows installer is unexpectedly small: $($installer.Length) bytes."
}
$bytes = [System.IO.File]::ReadAllBytes($installer.FullName)
if ($bytes[0] -ne 0x4D -or $bytes[1] -ne 0x5A) {
    throw 'Windows installer is not a valid PE file (missing MZ header).'
}

$pyprojectPath = Join-Path (Split-Path -Parent $PSScriptRoot) 'agent\pyproject.toml'
$pyproject = Get-Content -LiteralPath $pyprojectPath -Raw -ErrorAction Stop
$versionMatch = [regex]::Match($pyproject, '(?m)^version\s*=\s*"([^"]+)"\s*$')
if (-not $versionMatch.Success) {
    throw 'Unable to determine expected Agent version from agent/pyproject.toml.'
}
$expectedAgentVersion = $versionMatch.Groups[1].Value

$installDirectory = Join-Path $env:RUNNER_TEMP ("gpubnb-release-smoke-" + [guid]::NewGuid().ToString('N'))
try {
    $installation = Start-Process -FilePath $installer.FullName -ArgumentList '/S', "/D=$installDirectory" -Wait -PassThru
    if ($installation.ExitCode -ne 0) {
        throw "NSIS silent installation failed with exit code $($installation.ExitCode)."
    }

    $sidecar = Join-Path $installDirectory 'gpubnb-agent.exe'
    $tunnel = Join-Path $installDirectory 'gpubnb-host-tunnel.exe'
    if (-not (Test-Path $sidecar -PathType Leaf)) {
        throw 'Published installer does not contain gpubnb-agent.exe.'
    }
    if (-not (Test-Path $tunnel -PathType Leaf)) {
        throw 'Published installer does not contain gpubnb-host-tunnel.exe.'
    }
    if ((Get-Item $tunnel).Length -lt 262144) {
        throw 'Installed Host tunnel sidecar is unexpectedly small.'
    }
    $tunnelBytes = [System.IO.File]::ReadAllBytes($tunnel)
    if ($tunnelBytes[0] -ne 0x4D -or $tunnelBytes[1] -ne 0x5A) {
        throw 'Installed Host tunnel sidecar is not a valid Windows PE file.'
    }

    foreach ($file in @('exchange\PC1.cmd', 'exchange\programme\node', 'exchange\programme\node-LICENSE', 'exchange\programme\asset-exchange\app\run.sh')) {
        if (-not (Test-Path (Join-Path $installDirectory $file) -PathType Leaf)) { throw "Published installer does not contain $file." }
    }

    # The desktop app and the tunnel must start on a fresh Windows PC without
    # the Visual C++ Redistributable; the PyInstaller agent carries its own.
    $nativeExecutables = @(Get-ChildItem $installDirectory -Filter '*.exe' -File |
        Where-Object { $_.Name -notin @('uninstall.exe', 'gpubnb-agent.exe') } |
        ForEach-Object { $_.FullName })
    if ($nativeExecutables.Count -lt 2) {
        throw "Expected the desktop app and the tunnel in the install directory, found: $($nativeExecutables -join ', ')"
    }
    & (Join-Path $PSScriptRoot 'windows\Assert-NoMsvcRuntimeImport.ps1') -Path $nativeExecutables -ShowImports

    $installedAgentVersion = (& $sidecar version | Out-String).Trim()
    if ($LASTEXITCODE -ne 0) { throw 'Installed agent version command failed.' }
    if ($installedAgentVersion -ne $expectedAgentVersion) {
        throw "Installed Agent version mismatch: expected $expectedAgentVersion, got $installedAgentVersion."
    }

    $buildInfo = (& $sidecar build-info | Out-String) | ConvertFrom-Json
    if ($LASTEXITCODE -ne 0) { throw 'Installed agent build-info command failed.' }
    if (-not $buildInfo.frozen) { throw 'Installed agent does not report itself as a frozen build.' }
    if ($ExpectedCommit) {
        $expectedShort = $ExpectedCommit.Substring(0, 12)
        if ($buildInfo.buildCommit -ne $expectedShort) {
            throw "Installed agent buildCommit mismatch: expected $expectedShort (from $ExpectedCommit), got $($buildInfo.buildCommit). The published binary was NOT built from the commit it claims to be."
        }
    }

    & $sidecar runtime-check
    if ($LASTEXITCODE -ne 0) { throw 'Installed agent runtime-check failed.' }

    # Whole-GPU rental readiness (read-only). No dedicated GPU on CI: exit 1
    # with a valid report is expected; any other exit means the frozen build
    # lacks the module or the CIM query broke.
    $readinessJson = (& $sidecar vm-gpu-readiness --json | Out-String)
    $readinessExit = $LASTEXITCODE
    if ($readinessExit -notin @(0, 1)) { throw "Installed agent vm-gpu-readiness failed (exit $readinessExit)." }
    $readiness = $readinessJson | ConvertFrom-Json
    if ($readiness.path -ne 'gpubnb-os-boot' -or @($readiness.checks).Count -lt 4) {
        throw "Installed agent vm-gpu-readiness returned an incomplete report: $readinessJson"
    }

    $service = Get-CimInstance Win32_Service -Filter "Name='GPUbnbAgent'"
    if (-not $service) { throw 'Published installer did not register GPUbnbAgent.' }
    if ($service.StartMode -ne 'Auto') { throw "GPUbnbAgent is not automatic: $($service.StartMode)" }
    $runValue = (Get-ItemProperty -Path 'HKLM:\Software\Microsoft\Windows\CurrentVersion\Run' -Name 'GPUbnb Host' -ErrorAction SilentlyContinue).'GPUbnb Host'
    if (-not $runValue -or $runValue -notlike '*--background') { throw "GPUbnb Host does not start at sign-in: '$runValue'" }
    $runExe = ($runValue -split '"')[1]
    if (-not $runExe -or -not (Test-Path -LiteralPath $runExe)) { throw "Sign-in entry points to a missing app: '$runValue'" }
    if ($service.PathName -notlike "*$sidecar*") {
        throw "GPUbnbAgent does not point to installed sidecar: $($service.PathName)"
    }

    & $sidecar service restart
    if ($LASTEXITCODE -ne 0) { throw 'Published installer service restart failed.' }
    $service = Get-CimInstance Win32_Service -Filter "Name='GPUbnbAgent'"
    if ($service.State -ne 'Running') { throw "GPUbnbAgent is not running after restart: $($service.State)" }

    # This CI runner has no real GPUbnb account/machine to link, so the
    # heartbeat loop cannot reach diagnostic_poll_loop_started here - but it
    # MUST reach and log its "not linked" guard (the very first real line of
    # heartbeat_loop) within a few restart-backoff cycles. This is the
    # closest thing to proving the real loop-launching code path executes
    # inside the real installed service that a credential-free CI runner can
    # do; see docs/QUARANTINE_DIAGNOSTICS_SYSTEM.md #14/#15 for why an
    # installed-but-silent service is exactly the failure mode this guards.
    $logPath = Join-Path $env:ProgramData 'GPUbnb\agent.log'
    $reachedLoopGuard = $false
    for ($attempt = 0; $attempt -lt 15; $attempt++) {
        if ((Test-Path $logPath) -and (Select-String -Path $logPath -Pattern 'Machine non li' -Quiet)) {
            $reachedLoopGuard = $true
            break
        }
        Start-Sleep -Seconds 1
    }
    if (-not $reachedLoopGuard) {
        throw "The installed service never logged reaching heartbeat_loop's first real line (expected 'Machine non liée' in $logPath) - the real service may not be executing this build's code at all."
    }

    $uninstaller = Join-Path $installDirectory 'uninstall.exe'
    if (-not (Test-Path $uninstaller -PathType Leaf)) {
        throw 'Published installer did not install uninstall.exe.'
    }
    $uninstallation = Start-Process -FilePath $uninstaller -ArgumentList '/S' -Wait -PassThru
    if ($uninstallation.ExitCode -ne 0) {
        throw "Silent uninstall failed with exit code $($uninstallation.ExitCode)."
    }
    if (Test-Path $sidecar) { throw 'Uninstaller left gpubnb-agent.exe behind.' }
    if (Test-Path $tunnel) { throw 'Uninstaller left gpubnb-host-tunnel.exe behind.' }
    if ((Get-ItemProperty -Path 'HKLM:\Software\Microsoft\Windows\CurrentVersion\Run' -ErrorAction SilentlyContinue).'GPUbnb Host') {
        throw 'Uninstaller left the GPUbnb Host sign-in entry behind.'
    }
    if (Get-CimInstance Win32_Service -Filter "Name='GPUbnbAgent'") {
        throw 'Uninstaller left GPUbnbAgent registered.'
    }
} finally {
    if (Get-CimInstance Win32_Service -Filter "Name='GPUbnbAgent'" -ErrorAction SilentlyContinue) {
        try { sc.exe stop GPUbnbAgent | Out-Null } catch {}
        try { sc.exe delete GPUbnbAgent | Out-Null } catch {}
    }
    if (Test-Path $installDirectory) {
        Remove-Item -Recurse -Force $installDirectory -ErrorAction SilentlyContinue
    }
}
