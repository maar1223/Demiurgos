$ProgressPreference='SilentlyContinue'
$ErrorActionPreference='Stop'
$base='http://10.0.2.2:8899'
$homeDir=$env:USERPROFILE
$build=Join-Path $homeDir 'FinalBuild'
if (Test-Path $build) { Remove-Item $build -Recurse -Force }
$payload=Join-Path $build 'payload'
New-Item -ItemType Directory -Force -Path $payload, (Join-Path $payload 'hermes-runtime') | Out-Null
foreach ($f in @('install-offline.ps1','DemiurgosSetup.cs','app.manifest','demiurgos.ico')) {
  Invoke-WebRequest -Uri "$base/$f" -OutFile (Join-Path $build $f) -UseBasicParsing
}
Copy-Item (Join-Path $build 'install-offline.ps1') (Join-Path $payload 'install-offline.ps1')
Write-Output 'copy channel...'
Copy-Item (Join-Path $homeDir 'OfflineChannel') (Join-Path $payload 'channel') -Recurse -Force
Write-Output 'copy python312...'
$rc = robocopy (Join-Path $env:LOCALAPPDATA 'Demiurgos\python') (Join-Path $payload 'python312') /E /NFL /NDL /NJH /NJS /NP
if ($LASTEXITCODE -ge 8) { throw "python copy failed $LASTEXITCODE" }
Write-Output 'copy app wheels...'
$rc = robocopy (Join-Path $homeDir 'AppWheelhouse') (Join-Path $payload 'app-wheels') /E /NFL /NDL /NJH /NJS /NP
if ($LASTEXITCODE -ge 8) { throw "app wheels copy failed $LASTEXITCODE" }
Write-Output 'copy hermes wheels...'
$rc = robocopy (Join-Path $homeDir 'HermesOfflineTest\wheels') (Join-Path $payload 'hermes-wheels') /E /NFL /NDL /NJH /NJS /NP
if ($LASTEXITCODE -ge 8) { throw "hermes wheels copy failed $LASTEXITCODE" }
Copy-Item (Join-Path $homeDir 'HermesOfflineTest\runtime.tar.gz') (Join-Path $payload 'hermes-runtime\hermes-runtime-d046ff9905b8.tar.gz') -Force
Write-Output 'copy hermes tools...'
$rc = robocopy (Join-Path $homeDir 'DemiurgosSlimTest\hermes\tools') (Join-Path $payload 'hermes-tools') /E /NFL /NDL /NJH /NJS /NP
if ($LASTEXITCODE -ge 8) { throw "hermes tools copy failed $LASTEXITCODE" }
$size=[math]::Round(((Get-ChildItem $payload -Recurse -File | Measure-Object Length -Sum).Sum)/1MB,1)
Write-Output ("payload staging mb=$size")
# compile stub
$csc='C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe'
if (-not (Test-Path $csc)) { throw 'csc.exe not found' }
$stub=Join-Path $build 'stub.exe'
& $csc /nologo /optimize+ /target:exe /r:System.dll /r:System.IO.Compression.dll "/win32icon:$(Join-Path $build 'demiurgos.ico')" "/win32manifest:$(Join-Path $build 'app.manifest')" "/out:$stub" (Join-Path $build 'DemiurgosSetup.cs')
if ($LASTEXITCODE -ne 0) { throw "csc failed $LASTEXITCODE" }
Write-Output ("stub bytes=" + (Get-Item $stub).Length)
# pack payload zip
$zip=Join-Path $build 'payload.zip'
$sw=[Diagnostics.Stopwatch]::StartNew()
Push-Location $payload
& tar.exe -a -cf $zip . 2>&1 | Out-Null
$tc=$LASTEXITCODE
Pop-Location
Write-Output ("tar zip rc=$tc elapsed=" + [int]$sw.Elapsed.TotalSeconds + "s zip_bytes=" + (Get-Item $zip).Length)
if ($tc -ne 0) { throw 'tar zip failed' }
# combine stub + zip + footer
$out=Join-Path $build 'Demiurgos-Instalador-Offline.exe'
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
Write-Output ("exe=$out bytes=" + (Get-Item $out).Length)
