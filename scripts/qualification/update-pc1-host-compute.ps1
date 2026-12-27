# Updates the Host of the GTX 1650 computer and connects it to the public server.
# The owner must be present: Windows asks for permission.
param([Parameter(Mandatory)][string]$Tag,[Parameter(Mandatory)][string]$Commit)
$ErrorActionPreference='Stop'
$data='C:\ProgramData\GPUbnb'; $app='C:\Program Files\GPUbnb Host'; $cfg="$data\config.json"
$image='ghcr.io/khemisset18/compute-batch@sha256:475ae30d8db023f60b976e021451faaaaecfe20bc715d5e2191539b4ba8e0625'
# Never update while a rental holds the card.
$held=(Get-Content "$data\gpu-resource-rental-v1.json" -Raw | ConvertFrom-Json).resources.PSObject.Properties.Name
if($held){throw "Une location tient la carte: $held"}
$dl=Join-Path $env:TEMP "gpubnb-$Tag"; New-Item -ItemType Directory -Force $dl | Out-Null
$exe="$dl\gpubnb-host-windows-x64.exe"
if(-not(Test-Path $exe)){ gh release download $Tag -R khemisset18/gpubnb -p 'gpubnb-host-windows-x64.exe' -p 'SHA256SUMS.txt' -D $dl; if($LASTEXITCODE){throw 'telechargement'} }
$want=((Get-Content "$dl\SHA256SUMS.txt" | Where-Object {$_ -match 'gpubnb-host-windows-x64\.exe$'}) -split '\s+')[0]
$have=(Get-FileHash $exe -Algorithm SHA256).Hash
if(-not $want -or $have -ne $want){throw 'Empreinte du Host incorrecte'}
"Host $Tag verifie: $have"
$bak="$env:USERPROFILE\GPUbnb-Sauvegarde-Avant-Compute-$(Get-Date -Format yyyyMMdd-HHmmss)"; New-Item -ItemType Directory $bak | Out-Null
Copy-Item $cfg,"$data\gpu-resource-rental-v1.json","$data\gpu-resource-runtime-v1.json" $bak
Copy-Item "$app\gpubnb-agent.exe","$app\gpubnb-host-desktop.exe","$app\gpubnb-host-tunnel.exe" $bak
"Sauvegarde: $bak"
$c=Get-Content $cfg -Raw | ConvertFrom-Json
if($c.machineId -ne 'cmsiggruy0004df0tn669f6bn'){throw 'machine inattendue'}
$c.apiUrl='https://gpubnb.onrender.com'
$c | Add-Member -Force computeLifecycleEnabled $true
$c | Add-Member -Force computeBatchImage $image
[IO.File]::WriteAllText($cfg,($c|ConvertTo-Json -Depth 20),[Text.UTF8Encoding]::new($false))
try{ $p=Start-Process $exe -ArgumentList '/S' -Verb RunAs -PassThru -Wait; if($p.ExitCode){throw "installateur: code $($p.ExitCode)"} }
catch{ Copy-Item "$bak\config.json" $cfg -Force; "Annule, configuration d'origine remise."; throw }
$info=& "$app\gpubnb-agent.exe" build-info | ConvertFrom-Json
"Agent installe: $($info.buildCommit)"
if(-not $Commit.StartsWith($info.buildCommit)){throw 'Le nouvel agent n''est pas celui attendu'}
if(-not(Get-Process gpubnb-host-desktop -ErrorAction SilentlyContinue)){Start-Process "$app\gpubnb-host-desktop.exe" '--background'}
Start-Sleep 20
Get-Service GPUbnbAgent | Format-List Name,Status
$n=Get-Content $cfg -Raw | ConvertFrom-Json; "apiUrl=$($n.apiUrl) compute=$($n.computeLifecycleEnabled)"
