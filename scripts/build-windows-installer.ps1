# Build the official Windows installer .exe from a core install at the
# placeholder root.
#
# Inputs:
#   -InstallRoot  the install root already provisioned by the real core
#                 installer at the neutral placeholder path (the release
#                 pipeline uses C:\DemiurgosTemplate).
#   -Version      the app version installed there (app\<version> exists).
#   -OutputPath   where the assembled Demiurgos-Instalador-<version>.exe lands.
#
# Output format: the compiled stub (stamped with the Demiurgos version
# resource) + payload.zip + 8-byte little-endian zip length + ASCII "DMGSFX01"
# footer (DemiurgosSetup.cs reads it back from its own exe stream). The payload
# carries the prebuilt tree plus install-offline.ps1 and template-meta.json
# with the placeholder root and Hermes install key.
#
# ASCII-only on purpose: Windows PowerShell 5.1 mis-decodes BOM-less UTF-8.

param(
    [Parameter(Mandatory)] [string]$InstallRoot,
    [Parameter(Mandatory)] [string]$Version,
    [Parameter(Mandatory)] [string]$OutputPath,
    [string]$SourcesDir = '',
    [string]$IconPath = '',
    [string]$WorkDir = ''
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

$repoRoot = Split-Path -Parent $PSScriptRoot
if (-not $SourcesDir) { $SourcesDir = Join-Path $repoRoot 'windows-installer' }
if (-not $IconPath) { $IconPath = Join-Path $repoRoot 'docs\Logos-Demiurgos\dorado\03_ico_dorado\demiurgos.ico' }
if (-not $WorkDir) {
    if ($env:RUNNER_TEMP) { $WorkDir = $env:RUNNER_TEMP } else { $WorkDir = [IO.Path]::GetTempPath() }
}

function Fail([string]$message) {
    Write-Host ("build-windows-installer: error: " + $message) -ForegroundColor Red
    exit 1
}

function Copy-Tree([string]$src, [string]$dst) {
    if (-not (Test-Path -LiteralPath $src -PathType Container)) {
        Fail "missing input directory: $src"
    }
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $dst) | Out-Null
    $rc = robocopy $src $dst /E /XD __pycache__ .pytest_cache /XF *.pyc /NFL /NDL /NJH /NJS /NP
    if ($LASTEXITCODE -ge 8) { Fail "robocopy failed ($LASTEXITCODE): $src -> $dst" }
    $global:LASTEXITCODE = 0
}

$resolvedRoot = (Resolve-Path -LiteralPath $InstallRoot).Path
if ($resolvedRoot.EndsWith('\')) { $resolvedRoot = $resolvedRoot.TrimEnd('\') }
$appSrc = Join-Path $resolvedRoot ("app\" + $Version)
foreach ($required in @($appSrc, (Join-Path $resolvedRoot 'python'),
        (Join-Path $resolvedRoot 'hermes-agent'), (Join-Path $resolvedRoot 'hermes\tools'))) {
    if (-not (Test-Path -LiteralPath $required -PathType Container)) {
        Fail "the template root does not contain $required; run the core installer at the placeholder root first"
    }
}

# Hermes install key: sha256(UTF-8(agent root path)) first 16 hex chars, the
# exact formula install-offline.ps1 recomputes for the real root.
$agentAbs = (Resolve-Path -LiteralPath (Join-Path $resolvedRoot 'hermes-agent')).Path
$hasher = [System.Security.Cryptography.SHA256]::Create()
try {
    $hashBytes = $hasher.ComputeHash([Text.Encoding]::UTF8.GetBytes($agentAbs))
    $templateKey = (-join ($hashBytes | ForEach-Object { $_.ToString('x2') })).Substring(0, 16)
} finally { $hasher.Dispose() }
$instSrc = Join-Path $resolvedRoot ("hermes\installs\" + $templateKey)
if (-not (Test-Path -LiteralPath $instSrc -PathType Container)) {
    Fail "hermes install key $templateKey not found under hermes\installs"
}

$stageRoot = Join-Path $WorkDir 'demiurgos-exe-stage'
if (Test-Path -LiteralPath $stageRoot) { Remove-Item -LiteralPath $stageRoot -Recurse -Force }
$payload = Join-Path $stageRoot 'payload'
New-Item -ItemType Directory -Force -Path $payload | Out-Null

Write-Host "build-windows-installer: staging payload from $resolvedRoot (version $Version, key $templateKey)"
Copy-Tree $appSrc (Join-Path $payload ("app\" + $Version))
Copy-Tree (Join-Path $resolvedRoot 'python') (Join-Path $payload 'python')
Copy-Tree (Join-Path $resolvedRoot 'hermes-agent') (Join-Path $payload 'hermes-agent')
Copy-Tree (Join-Path $resolvedRoot 'hermes\tools') (Join-Path $payload 'hermes\tools')
Copy-Tree $instSrc (Join-Path $payload ("hermes\installs\" + $templateKey))
Copy-Item -LiteralPath (Join-Path $resolvedRoot 'hermes\config.yaml') -Destination (Join-Path $payload 'hermes\config.yaml') -Force
Copy-Item -LiteralPath (Join-Path $SourcesDir 'install-offline.ps1') -Destination (Join-Path $payload 'install-offline.ps1') -Force

# The .hermes\bin launchers embed the placeholder agent root and store Python;
# install-offline.ps1 re-mints them for the real install root. Dropping the
# template copies guarantees a fresh mint even if the placeholder path exists.
$binDir = Join-Path $payload 'hermes-agent\.hermes\bin'
if (Test-Path -LiteralPath $binDir) { Remove-Item -LiteralPath $binDir -Recurse -Force }

# --- template metadata + cleanup --------------------------------------------
$meta = @{
    template_root = $resolvedRoot
    template_key  = $templateKey
    version       = $Version
}
$metaJson = $meta | ConvertTo-Json
[IO.File]::WriteAllText((Join-Path $payload 'template-meta.json'), $metaJson, (New-Object System.Text.UTF8Encoding($false)))

$pycache = @(Get-ChildItem -LiteralPath $payload -Recurse -Directory -Force -Filter '__pycache__' -ErrorAction SilentlyContinue)
foreach ($d in $pycache) { Remove-Item -LiteralPath $d.FullName -Recurse -Force }
$pycs = @(Get-ChildItem -LiteralPath $payload -Recurse -File -Force -Filter '*.pyc' -ErrorAction SilentlyContinue)
foreach ($f in $pycs) { Remove-Item -LiteralPath $f.FullName -Force }
Write-Host ("build-windows-installer: removed " + $pycache.Count + " __pycache__ dirs and " + $pycs.Count + " .pyc files")

# Generated console-script wrappers embed the placeholder interpreter path and
# break after relocation; the app is launched through the venv python directly.
$venvScripts = Join-Path $payload ("app\" + $Version + '\.venv\Scripts')
if (Test-Path -LiteralPath $venvScripts -PathType Container) {
    $removed = 0
    Get-ChildItem -LiteralPath $venvScripts -File -Filter '*.exe' | ForEach-Object {
        if ($_.Name -notin @('python.exe', 'pythonw.exe')) {
            Remove-Item -LiteralPath $_.FullName -Force
            $removed++
        }
    }
    Write-Host "build-windows-installer: removed $removed console .exe wrappers"
}

$fileCount = (Get-ChildItem -LiteralPath $payload -Recurse -File -Force | Measure-Object).Count
$payloadMb = [math]::Round(((Get-ChildItem -LiteralPath $payload -Recurse -File -Force | Measure-Object Length -Sum).Sum) / 1MB, 1)
Write-Host ("build-windows-installer: payload " + $payloadMb + " MB / " + $fileCount + " files")

# --- compile the stub --------------------------------------------------------
$cscCandidates = @(
    (Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'),
    (Join-Path $env:WINDIR 'Microsoft.NET\Framework\v4.0.30319\csc.exe')
)
$csc = $null
foreach ($cand in $cscCandidates) {
    if (Test-Path -LiteralPath $cand -PathType Leaf) { $csc = $cand; break }
}
if (-not $csc) { Fail 'csc.exe (.NET Framework 4.x) not found' }
if (-not (Test-Path -LiteralPath $IconPath -PathType Leaf)) { Fail "icon missing: $IconPath" }
foreach ($f in @('DemiurgosSetup.cs', 'app.manifest')) {
    if (-not (Test-Path -LiteralPath (Join-Path $SourcesDir $f) -PathType Leaf)) {
        Fail "installer source missing: $f"
    }
}
# Win32 version resource shown in the .exe Properties dialog. Without these
# attributes Windows reports 0.0.0.0 and no product name. Prerelease tags
# (e.g. 0.27.0-beta.1) keep the numeric core for the fixed numeric resource
# fields and carry the full version as AssemblyInformationalVersion.
$normalizedVersion = $Version -replace '^v', ''
$versionMatch = [regex]::Match(
    $normalizedVersion,
    '^(\d+(?:\.\d+){0,3})(?:-[0-9A-Za-z][0-9A-Za-z.-]*)?$'
)
if (-not $versionMatch.Success) {
    Fail "version '$Version' is not numeric or a valid prerelease; cannot stamp the installer version resource"
}
$numericVersion = $versionMatch.Groups[1].Value
while (@($numericVersion.Split('.')).Count -lt 4) { $numericVersion += '.0' }
$assemblyInfo = Join-Path $stageRoot 'AssemblyInfo.cs'
$assemblyInfoSource = @"
using System.Reflection;

[assembly: AssemblyTitle("Instalador de Demiurgos")]
[assembly: AssemblyDescription("Instalador de Demiurgos")]
[assembly: AssemblyProduct("Demiurgos")]
[assembly: AssemblyCompany("maar1223")]
[assembly: AssemblyCopyright("Copyright (c) 2026 maar1223")]
[assembly: AssemblyVersion("$numericVersion")]
[assembly: AssemblyFileVersion("$numericVersion")]
[assembly: AssemblyInformationalVersion("$Version")]
"@
[IO.File]::WriteAllText($assemblyInfo, $assemblyInfoSource, (New-Object System.Text.UTF8Encoding($false)))

$stub = Join-Path $stageRoot 'Demiurgos-Instalador.exe'
& $csc /nologo /optimize+ /target:winexe /codepage:65001 `
    /r:System.dll /r:System.Drawing.dll /r:System.IO.Compression.dll /r:System.Windows.Forms.dll `
    "/win32icon:$IconPath" "/win32manifest:$(Join-Path $SourcesDir 'app.manifest')" `
    "/out:$stub" $assemblyInfo (Join-Path $SourcesDir 'DemiurgosSetup.cs')
if ($LASTEXITCODE -ne 0) { Fail "csc failed ($LASTEXITCODE)" }

# --- pack the payload + assemble stub + zip + footer -------------------------
$zip = Join-Path $stageRoot 'payload.zip'
Push-Location $payload
try {
    & tar.exe -a -cf $zip .
    if ($LASTEXITCODE -ne 0) { Fail "tar zip failed ($LASTEXITCODE)" }
} finally { Pop-Location }

$outDir = Split-Path -Parent $OutputPath
if ($outDir) { New-Item -ItemType Directory -Force -Path $outDir | Out-Null }
$stubBytes = [IO.File]::ReadAllBytes($stub)
$zipBytes = [IO.File]::ReadAllBytes($zip)
$lenBytes = [BitConverter]::GetBytes([int64]$zipBytes.LongLength)
$magic = [Text.Encoding]::ASCII.GetBytes('DMGSFX01')
$outStream = [IO.File]::Create($OutputPath)
try {
    $outStream.Write($stubBytes, 0, $stubBytes.Length)
    $outStream.Write($zipBytes, 0, $zipBytes.Length)
    $outStream.Write($lenBytes, 0, 8)
    $outStream.Write($magic, 0, 8)
} finally { $outStream.Close() }

$size = (Get-Item -LiteralPath $OutputPath).Length
$sha = (Get-FileHash -Algorithm SHA256 -LiteralPath $OutputPath).Hash.ToLowerInvariant()
Write-Host ("build-windows-installer: OUTPUT=" + $OutputPath + " BYTES=" + $size + " SHA256=" + $sha)
