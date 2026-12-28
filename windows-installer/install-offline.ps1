param(
    [string]$PayloadDir = $PSScriptRoot,
    [string]$InstallRoot = '',
    [string]$ProgressFile = ''
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

$officialChannel = 'https://raw.githubusercontent.com/maar1223/demiurgos-releases/main'
$templateRootFallback = 'C:\DemiurgosTemplate'

function Write-ProgressEvent([string]$line) {
    if ($ProgressFile) {
        try {
            [IO.File]::AppendAllText($ProgressFile, $line + [Environment]::NewLine, (New-Object System.Text.UTF8Encoding($false)))
        } catch { }
    }
}
function Clean([string]$message) { return ($message -replace '\|', ' ') }
$script:sw = [Diagnostics.Stopwatch]::StartNew()
function Report-Milestone([int]$pct, [string]$message) {
    # Progress is only ever reported from real work: each call marks a step
    # that actually finished or a measured file counter. There is no
    # time-interpolated percentage.
    $elapsed = [int]$script:sw.Elapsed.TotalSeconds
    Write-ProgressEvent ("P|" + $pct + "|" + (Clean $message))
    Write-Host ("[Demiurgos] [" + $elapsed + "s] " + $message)
}
function Write-Step([string]$message) { Write-Host "[Demiurgos] $message" }
function Fail([string]$message) {
    Write-ProgressEvent ("E|" + (Clean $message))
    Write-Host ("ERROR: " + $message) -ForegroundColor Red
    exit 1
}

function Replace-TextInFile([string]$path, [string]$oldRoot, [string]$newRoot, [string]$oldEsc, [string]$newEsc, [string]$oldFs, [string]$newFs, [string]$oldKey, [string]$newKey) {
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { return }
    try {
        $text = [IO.File]::ReadAllText($path)
        $updated = $text.Replace($oldRoot, $newRoot)
        $updated = $updated.Replace($oldEsc, $newEsc)
        $updated = $updated.Replace($oldFs, $newFs)
        if ($oldKey -and $newKey -and $oldKey -ne $newKey) {
            $updated = $updated.Replace($oldKey, $newKey)
        }
        if ($updated -ne $text) {
            [IO.File]::WriteAllText($path, $updated, (New-Object System.Text.UTF8Encoding($false)))
        }
    } catch {
        Write-Host ("replace failed for " + $path + ": " + $_.Exception.Message)
    }
}

$payload = (Resolve-Path -LiteralPath $PayloadDir).Path
if (-not $InstallRoot) {
    if ($env:DEMIURGOS_HOME) { $InstallRoot = $env:DEMIURGOS_HOME }
    else { $InstallRoot = Join-Path $env:LOCALAPPDATA 'Demiurgos' }
}
New-Item -ItemType Directory -Force -Path $InstallRoot | Out-Null
$resolvedRoot = (Resolve-Path -LiteralPath $InstallRoot).Path

$metaPath = Join-Path $payload 'template-meta.json'
if (-not (Test-Path -LiteralPath $metaPath -PathType Leaf)) {
    Fail 'No se encontraron los archivos necesarios del instalador.'
}
$meta = Get-Content -LiteralPath $metaPath -Raw | ConvertFrom-Json
$templateRoot = if ($meta.template_root) { [string]$meta.template_root } else { $templateRootFallback }
$templateKey = [string]$meta.template_key
$version = if ($meta.version) { [string]$meta.version } else { '0.20.0' }

try {
    Report-Milestone 77 'Ubicando archivos de la aplicación...'

    # --- Move the prebuilt tree from the staging dir into the install root ---
    $appSrc = Join-Path $payload ("app\" + $version)
    if (-not (Test-Path -LiteralPath $appSrc -PathType Container)) { Fail 'No se encontraron los archivos necesarios del instalador.' }
    $targetApp = Join-Path $resolvedRoot 'app'
    New-Item -ItemType Directory -Force -Path $targetApp | Out-Null
    $appDest = Join-Path $targetApp $version
    if (Test-Path -LiteralPath $appDest) { Remove-Item -LiteralPath $appDest -Recurse -Force }
    Move-Item -LiteralPath $appSrc -Destination $appDest

    $pythonSrc = Join-Path $payload 'python'
    if (-not (Test-Path -LiteralPath $pythonSrc -PathType Container)) { Fail 'No se encontraron los archivos necesarios del instalador.' }
    $pythonDest = Join-Path $resolvedRoot 'python'
    if (Test-Path -LiteralPath $pythonDest) { Remove-Item -LiteralPath $pythonDest -Recurse -Force }
    Move-Item -LiteralPath $pythonSrc -Destination $pythonDest

    $agentSrc = Join-Path $payload 'hermes-agent'
    if (-not (Test-Path -LiteralPath $agentSrc -PathType Container)) { Fail 'No se encontraron los archivos necesarios del instalador.' }
    $agentDest = Join-Path $resolvedRoot 'hermes-agent'
    if (Test-Path -LiteralPath $agentDest) { Remove-Item -LiteralPath $agentDest -Recurse -Force }
    Move-Item -LiteralPath $agentSrc -Destination $agentDest

    $hermesSrc = Join-Path $payload 'hermes'
    $hermesDest = Join-Path $resolvedRoot 'hermes'
    New-Item -ItemType Directory -Force -Path $hermesDest | Out-Null
    foreach ($sub in @('tools', 'installs')) {
        $s = Join-Path $hermesSrc $sub
        if (-not (Test-Path -LiteralPath $s -PathType Container)) { Fail 'No se encontraron los archivos necesarios del instalador.' }
        $d = Join-Path $hermesDest $sub
        if (Test-Path -LiteralPath $d) { Remove-Item -LiteralPath $d -Recurse -Force }
        Move-Item -LiteralPath $s -Destination $d
    }
    $cfgDest = Join-Path $hermesDest 'config.yaml'
    if (-not (Test-Path -LiteralPath $cfgDest -PathType Leaf)) {
        $cfgSrc = Join-Path $hermesSrc 'config.yaml'
        if (Test-Path -LiteralPath $cfgSrc -PathType Leaf) {
            Copy-Item -LiteralPath $cfgSrc -Destination $cfgDest -Force
        } else {
            Set-Content -LiteralPath $cfgDest -Value 'model: {}' -Encoding ASCII
        }
    }
    $envDest = Join-Path $hermesDest '.env'
    $envLines = @()
    if (Test-Path -LiteralPath $envDest -PathType Leaf) { $envLines = @(Get-Content -LiteralPath $envDest) }
    $hasEnabled = $false
    foreach ($line in $envLines) { if ($line -match '^API_SERVER_ENABLED=') { $hasEnabled = $true; break } }
    if (-not $hasEnabled) {
        $envLines += 'API_SERVER_ENABLED=true'
        Set-Content -LiteralPath $envDest -Value $envLines -Encoding ASCII
    }

    # The template was provisioned from the build machine's hermetic file://
    # channel, which does not exist on the user's machine; the updater resolves
    # the channel from this file, so persist the official public channel (same
    # rule as linux-installer/install-offline.sh). Never copy a payload
    # channel.json: it is a build artifact of the test channel.
    $channelRecord = @"
{
  "schema_version": 1,
  "url_base": "$officialChannel"
}
"@
    [System.IO.File]::WriteAllText(
        (Join-Path $resolvedRoot 'channel.json'), $channelRecord,
        (New-Object System.Text.UTF8Encoding($false))
    )

    # --- Create the current junction (same layout as the regular installer) ---
    $current = Join-Path $resolvedRoot 'current'
    $currentTarget = Join-Path $resolvedRoot ('app\' + $version)
    $currentItem = Get-Item -LiteralPath $current -Force -ErrorAction SilentlyContinue
    if ($currentItem) {
        if ($currentItem.LinkType) { $currentItem.Delete() }
        else { Fail 'No se pudo completar la instalación. Vuelve a intentarlo.' }
    }
    New-Item -ItemType Junction -Path $current -Target $currentTarget | Out-Null

    # --- Relocate the template's placeholder path and Hermes install key ---
    $agentAbs = (Resolve-Path -LiteralPath (Join-Path $resolvedRoot 'hermes-agent')).Path
    $hasher = [System.Security.Cryptography.SHA256]::Create()
    try {
        $hashBytes = $hasher.ComputeHash([Text.Encoding]::UTF8.GetBytes($agentAbs))
        $newKey = (-join ($hashBytes | ForEach-Object { $_.ToString('x2') })).Substring(0, 16)
    } finally { $hasher.Dispose() }

    $oldEsc = $templateRoot.Replace('\', '\\')
    $newEsc = $resolvedRoot.Replace('\', '\\')
    $oldFs = $templateRoot.Replace('\', '/')
    $newFs = $resolvedRoot.Replace('\', '/')
    $installsRoot = Join-Path $hermesDest 'installs'
    $oldInstDir = Join-Path $installsRoot $templateKey
    if (-not (Test-Path -LiteralPath $oldInstDir -PathType Container)) { Fail 'No se encontraron los archivos necesarios del instalador.' }

    $toRewrite = @()
    $toRewrite += (Join-Path $hermesDest 'config.yaml')
    $toRewrite += (Join-Path $oldInstDir 'facts.json')
    $toRewrite += (Join-Path $oldInstDir 'inputs\.project-root')
    $venvCfg = Join-Path $appDest '.venv\pyvenv.cfg'
    $toRewrite += $venvCfg
    $scriptsDir = Join-Path $appDest '.venv\Scripts'
    if (Test-Path -LiteralPath $scriptsDir -PathType Container) {
        Get-ChildItem -LiteralPath $scriptsDir -File -ErrorAction SilentlyContinue |
            Where-Object { $_.Name -match '^(activate|deactivate)' } |
            ForEach-Object { $toRewrite += $_.FullName }
    }
    $envsDir = Join-Path $oldInstDir 'environments'
    if (Test-Path -LiteralPath $envsDir -PathType Container) {
        Get-ChildItem -LiteralPath $envsDir -Directory -ErrorAction SilentlyContinue | ForEach-Object {
            $toRewrite += (Join-Path $_.FullName 'venv\pyvenv.cfg')
            $sp = Join-Path $_.FullName 'venv\Lib\site-packages'
            if (Test-Path -LiteralPath $sp -PathType Container) {
                Get-ChildItem -LiteralPath $sp -File -Filter '__editable__*finder.py' -ErrorAction SilentlyContinue |
                    ForEach-Object { $toRewrite += $_.FullName }
                Get-ChildItem -LiteralPath $sp -Directory -Filter '*.dist-info' -ErrorAction SilentlyContinue |
                    ForEach-Object {
                        $direct = Join-Path $_.FullName 'direct_url.json'
                        if (Test-Path -LiteralPath $direct -PathType Leaf) { $toRewrite += $direct }
                    }
            }
        }
    }
    $gensDir = Join-Path $oldInstDir 'pm-runtime\generations'
    if (Test-Path -LiteralPath $gensDir -PathType Container) {
        Get-ChildItem -LiteralPath $gensDir -Directory -ErrorAction SilentlyContinue |
            ForEach-Object { $toRewrite += (Join-Path $_.FullName 'pyvenv.cfg') }
    }
    $rewriteTotal = $toRewrite.Count
    $rewriteLast = [Diagnostics.Stopwatch]::StartNew()
    Report-Milestone 82 ("Ajustando la instalación (" + 0 + " de " + $rewriteTotal + ")...")
    for ($idx = 0; $idx -lt $rewriteTotal; $idx++) {
        Replace-TextInFile $toRewrite[$idx] $templateRoot $resolvedRoot $oldEsc $newEsc $oldFs $newFs $templateKey $newKey
        if ($rewriteLast.Elapsed.TotalMilliseconds -ge 150 -or $idx -eq $rewriteTotal - 1) {
            $rewriteLast.Restart()
            $rewritePct = 82 + [int][Math]::Floor(6.0 * ($idx + 1) / [Math]::Max(1, $rewriteTotal))
            Report-Milestone $rewritePct ("Ajustando la instalación (" + ($idx + 1) + " de " + $rewriteTotal + ")...")
        }
    }
    if ($oldInstDir -ine (Join-Path $installsRoot $newKey)) {
        $newInstDir = Join-Path $installsRoot $newKey
        if (Test-Path -LiteralPath $newInstDir) { Remove-Item -LiteralPath $newInstDir -Recurse -Force }
        Move-Item -LiteralPath $oldInstDir -Destination $newInstDir
    }
    $activeInstDir = Join-Path $installsRoot $newKey
    if (-not (Test-Path -LiteralPath $activeInstDir -PathType Container)) { Fail 'No se pudo preparar el asistente. Vuelve a intentarlo.' }
    $agentRootNow = Join-Path $resolvedRoot 'hermes-agent'
    $envsRoot = Join-Path $activeInstDir 'environments'
    if (Test-Path -LiteralPath $envsRoot -PathType Container) {
        Get-ChildItem -LiteralPath $envsRoot -Directory -ErrorAction SilentlyContinue | ForEach-Object {
            $ws = Join-Path $_.FullName 'workspace'
            if (Test-Path -LiteralPath $ws -PathType Container) {
                Copy-Item -LiteralPath (Join-Path $agentRootNow 'uv.lock') -Destination (Join-Path $ws 'uv.lock') -Force
            }
        }
    }
    $inputsDir = Join-Path $activeInstDir 'inputs'
    foreach ($rel in @('uv.lock','pyproject.toml','pm\lock.json')) {
        $src = Join-Path $agentRootNow $rel
        if (Test-Path -LiteralPath $src -PathType Leaf) {
            $dst = Join-Path $inputsDir $rel
            New-Item -ItemType Directory -Force -Path (Split-Path -Parent $dst) | Out-Null
            if (-not (Test-Path -LiteralPath $dst)) { New-Item -ItemType File -Path $dst | Out-Null }
            [IO.File]::SetLastWriteTimeUtc($dst, [IO.File]::GetLastWriteTimeUtc($src))
        }
    }

    # Re-mint the Hermes launchers for the real install path (they embed the
    # store Python path and the checkout root inside their zip payloads).
    Report-Milestone 89 'Preparando el asistente...'
    $toolsPython = Join-Path $hermesDest 'tools\python-3.14.9+20261021-win32-x64\python.exe'
    $agentRoot = Join-Path $resolvedRoot 'hermes-agent'
    if (-not (Test-Path -LiteralPath $toolsPython -PathType Leaf)) { Fail 'No se pudo preparar el asistente. Vuelve a intentarlo.' }
    $regenScript = Join-Path $payload 'regen-launchers.py'
    $regenCode = @'
import os, sys
from pathlib import Path
root = Path(os.environ['HERMES_AGENT_ROOT'])
sys.path.insert(0, str(root))
from hermes_cli._launchers import ensure_install_launchers
written = ensure_install_launchers(root, root / '.hermes' / 'bin')
print('LAUNCHERS', len(written))
'@
    [IO.File]::WriteAllText($regenScript, $regenCode, (New-Object System.Text.UTF8Encoding($false)))
    $regenNames = @('HERMES_HOME','HERMES_RUNTIME_DIR','HERMES_AGENT_ROOT','PYTHONPATH','PYTHONHOME')
    $regenSaved = @{}
    foreach ($n in $regenNames) { $regenSaved[$n] = [Environment]::GetEnvironmentVariable($n, 'Process') }
    try {
        $env:HERMES_HOME = $hermesDest
        $env:HERMES_RUNTIME_DIR = Join-Path $hermesDest 'tools'
        $env:HERMES_AGENT_ROOT = $agentRoot
        Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue
        Remove-Item Env:PYTHONHOME -ErrorAction SilentlyContinue
        $regenLog = Join-Path $payload 'regen.log'
        $ErrorActionPreference = 'Continue'
        & $toolsPython $regenScript *> $regenLog
        $regenRc = $LASTEXITCODE
        $ErrorActionPreference = 'Stop'
        if ($regenRc -ne 0) {
            if (Test-Path -LiteralPath $regenLog) { Get-Content -LiteralPath $regenLog -Tail 30 }
            Fail 'No se pudo preparar el asistente. Vuelve a intentarlo.'
        }
    } finally {
        foreach ($n in $regenNames) {
            if ($null -eq $regenSaved[$n]) { Remove-Item -Path ("Env:" + $n) -ErrorAction SilentlyContinue }
            else { Set-Item -Path ("Env:" + $n) -Value $regenSaved[$n] }
        }
    }

    Report-Milestone 92 'Archivos preparados.'

    # --- Finish with the core installer's idempotent path: shortcuts, registry,
    # auto-start, graph MCP wiring and data-root seeds. No downloads happen. ---
    $coreScript = Join-Path $resolvedRoot 'current\scripts\install-demiurgos.ps1'
    if (-not (Test-Path -LiteralPath $coreScript -PathType Leaf)) { Fail 'No se pudo completar la instalación. Vuelve a intentarlo.' }
    $savedNames = @('DEMIURGOS_HOME','DEMIURGOS_VERSION','DEMIURGOS_URL_BASE','DEMIURGOS_HERMES_SKIP','DEMIURGOS_NO_BROWSER','DEMIURGOS_SEED_ONLY')
    $saved = @{}
    foreach ($n in $savedNames) { $saved[$n] = [Environment]::GetEnvironmentVariable($n, 'Process') }
    try {
        $env:DEMIURGOS_HOME = $resolvedRoot
        $env:DEMIURGOS_VERSION = $version
        $env:DEMIURGOS_URL_BASE = $officialChannel
        $env:DEMIURGOS_HERMES_SKIP = '1'
        $env:DEMIURGOS_NO_BROWSER = '1'

        Report-Milestone 93 'Preparando el espacio para tus mundos...'
        $seedLog = Join-Path $payload 'seed.log'
        $env:DEMIURGOS_SEED_ONLY = '1'
        $ErrorActionPreference = 'Continue'
        & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $coreScript *> $seedLog
        $seedRc = $LASTEXITCODE
        $ErrorActionPreference = 'Stop'
        if ($seedRc -ne 0) {
            if (Test-Path -LiteralPath $seedLog) { Get-Content -LiteralPath $seedLog -Tail 30 }
            Fail 'No se pudo preparar el espacio de trabajo para tus mundos. Vuelve a intentarlo.'
        }
        Remove-Item Env:DEMIURGOS_SEED_ONLY -ErrorAction SilentlyContinue
        Report-Milestone 95 'Espacio para tus mundos listo.'

        Report-Milestone 96 'Creando accesos directos y configuración...'
        $setupLog = Join-Path $payload 'setup.log'
        $ErrorActionPreference = 'Continue'
        & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $coreScript *> $setupLog
        $setupRc = $LASTEXITCODE
        $ErrorActionPreference = 'Stop'
        if ($setupRc -ne 0) {
            if (Test-Path -LiteralPath $setupLog) { Get-Content -LiteralPath $setupLog -Tail 30 }
            Fail 'No se pudo completar la instalación. Vuelve a intentarlo.'
        }
    } finally {
        foreach ($n in $savedNames) {
            if ($null -eq $saved[$n]) { Remove-Item -Path ("Env:" + $n) -ErrorAction SilentlyContinue }
            else { Set-Item -Path ("Env:" + $n) -Value $saved[$n] }
        }
    }

    Report-Milestone 98 'Configuración lista.'

    $pyExe = Join-Path $resolvedRoot 'current\.venv\Scripts\python.exe'
    $hermesLauncher = Join-Path $resolvedRoot 'hermes-agent\.hermes\bin\hermes.exe'
    if (-not (Test-Path -LiteralPath $pyExe -PathType Leaf)) { Fail 'No se pudo completar la instalación. Vuelve a intentarlo.' }
    if (-not (Test-Path -LiteralPath $hermesLauncher -PathType Leaf)) { Fail 'No se pudo completar la instalación. Vuelve a intentarlo.' }

    Report-Milestone 99 'Verificando la instalación...'
    Report-Milestone 100 '¡Listo! La instalación terminó correctamente.'
    Write-Step "Listo: Demiurgos se instaló en $resolvedRoot"
    Write-Step 'Puedes abrir Demiurgos desde el acceso directo del escritorio o del menú Inicio.'
} catch {
    Write-ProgressEvent "E|No se pudo completar la instalación. Vuelve a intentarlo."
    Write-Host ("ERROR: " + $_.Exception.Message) -ForegroundColor Red
    exit 1
}
exit 0
