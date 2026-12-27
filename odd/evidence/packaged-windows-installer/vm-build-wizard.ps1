$ProgressPreference='SilentlyContinue'
$ErrorActionPreference='Stop'
$base='http://10.0.2.2:8899'
$homeDir=$env:USERPROFILE
$build=Join-Path $homeDir 'WizardBuild'
if (Test-Path $build) { Remove-Item $build -Recurse -Force }
$payload=Join-Path $build 'payload'
$staging=Join-Path $build 'dl'
New-Item -ItemType Directory -Force -Path $payload, (Join-Path $payload 'hermes-runtime'), $staging | Out-Null
foreach ($f in @('install-offline.ps1','DemiurgosSetup.cs','app.manifest','demiurgos.ico','offline-channel.zip','app-mandatory-wheels.zip','app-optional-wheels.zip','hermes-wheelhouse.zip','hermes-runtime-d046ff9905b8.tar.gz')) {
  Invoke-WebRequest -Uri "$base/$f" -OutFile (Join-Path $staging $f) -UseBasicParsing
}
Copy-Item (Join-Path $staging 'install-offline.ps1') (Join-Path $payload 'install-offline.ps1')
Copy-Item (Join-Path $staging 'hermes-runtime-d046ff9905b8.tar.gz') (Join-Path $payload 'hermes-runtime\hermes-runtime-d046ff9905b8.tar.gz')
Write-Output 'extract channel/wheels...'
New-Item -ItemType Directory -Force -Path (Join-Path $payload 'channel'), (Join-Path $payload 'app-wheels'), (Join-Path $payload 'hermes-wheels') | Out-Null
& tar.exe -xf (Join-Path $staging 'offline-channel.zip') -C (Join-Path $payload 'channel')
if ($LASTEXITCODE -ne 0) { throw 'channel extract failed' }
& tar.exe -xf (Join-Path $staging 'app-mandatory-wheels.zip') -C (Join-Path $payload 'app-wheels')
if ($LASTEXITCODE -ne 0) { throw 'mandatory extract failed' }
& tar.exe -xf (Join-Path $staging 'app-optional-wheels.zip') -C (Join-Path $payload 'app-wheels')
if ($LASTEXITCODE -ne 0) { throw 'optional extract failed' }
& tar.exe -xf (Join-Path $staging 'hermes-wheelhouse.zip') -C (Join-Path $payload 'hermes-wheels')
if ($LASTEXITCODE -ne 0) { throw 'hermes wheels extract failed' }
Write-Output 'copy python312...'
$installed=Join-Path $env:LOCALAPPDATA 'Demiurgos'
if (-not (Test-Path (Join-Path $installed 'python\cpython-3.12.8-windows-x86_64-none'))) { throw 'python 3.12 source missing' }
$rc = robocopy (Join-Path $installed 'python') (Join-Path $payload 'python312') /E /NFL /NDL /NJH /NJS /NP
if ($LASTEXITCODE -ge 8) { throw "python copy failed $LASTEXITCODE" }
Write-Output 'copy hermes tools...'
if (-not (Test-Path (Join-Path $installed 'hermes\tools\facts.json'))) { throw 'hermes tools source missing' }
$rc = robocopy (Join-Path $installed 'hermes\tools') (Join-Path $payload 'hermes-tools') /E /NFL /NDL /NJH /NJS /NP
if ($LASTEXITCODE -ge 8) { throw "hermes tools copy failed $LASTEXITCODE" }
$size=[math]::Round(((Get-ChildItem $payload -Recurse -File | Measure-Object Length -Sum).Sum)/1MB,1)
Write-Output ("payload staging mb=$size")
Write-Output 'compile wizard...'
$csc='C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe'
$stub=Join-Path $build 'stub.exe'
& $csc /nologo /optimize+ /target:winexe /codepage:65001 /r:System.dll /r:System.Drawing.dll /r:System.IO.Compression.dll /r:System.Windows.Forms.dll "/win32icon:$(Join-Path $staging 'demiurgos.ico')" "/win32manifest:$(Join-Path $staging 'app.manifest')" "/out:$stub" (Join-Path $staging 'DemiurgosSetup.cs')
if ($LASTEXITCODE -ne 0) { throw "csc failed $LASTEXITCODE" }
Write-Output ("stub bytes=" + (Get-Item $stub).Length)
Write-Output 'pack payload...'
$zip=Join-Path $build 'payload.zip'
$sw=[Diagnostics.Stopwatch]::StartNew()
Push-Location $payload
& tar.exe -a -cf $zip . 2>&1 | Out-Null
$tc=$LASTEXITCODE
Pop-Location
Write-Output ("tar zip rc=$tc elapsed=" + [int]$sw.Elapsed.TotalSeconds + "s zip_bytes=" + (Get-Item $zip).Length)
if ($tc -ne 0) { throw 'tar zip failed' }
$out=Join-Path $build 'Demiurgos-Instalador-Wizard.exe'
$stubBytes=[IO.File]::ReadAllBytes($stub)
$zipBytes=[IO.File]::ReadAllBytes($zip)
$lenBytes=[BitConverter]::GetBytes([int64]$zipBytes.LongLength)
$magic=[Text.Encoding]::ASCII.GetBytes('DMGSFX01')
$outStream=[IO.File]::Create($out)
try {
  $outStream.Write($stubBytes,0,$stubBytes.Length)
  $outStream.Write($zipBytes,0,$zipBytes.Length)
  $outStream.Write($lenBytes,0,8)
  $outStream.Write($magic,0,8)
} finally { $outStream.Close() }
Write-Output ("exe=$out bytes=" + (Get-Item $out).Length + " sha=" + (Get-FileHash -Algorithm SHA256 $out).Hash.ToLowerInvariant())
