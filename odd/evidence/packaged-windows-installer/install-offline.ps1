param(
    [string]$PayloadDir = $PSScriptRoot,
    [string]$ProgressFile = ''
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

$pin = 'd046ff9905b8470c4a0cfd5e9da566986056b438'
$appVersion = '0.20.0'
$pubkey = 'RWQdqd98tlup59btDeYDvHFjoEvPHzy81MKYGyicpPcD/TkvzJG1++bm'
$hermesArchive = 'hermes-runtime-d046ff9905b8.tar.gz'
$toolsPython = 'python-3.14.9+20261021-win32-x64'
$officialChannel = 'https://raw.githubusercontent.com/maar1223/demiurgos-releases/main'

function Write-ProgressEvent([string]$line) {
    if ($ProgressFile) {
        try {
            [IO.File]::AppendAllText($ProgressFile, $line + [Environment]::NewLine, (New-Object System.Text.UTF8Encoding($false)))
        } catch { }
    }
}
function Clean([string]$message) { return ($message -replace '\|', ' ') }
function Report-Milestone([int]$pct, [string]$message) {
    Write-ProgressEvent ("P|" + $pct + "|" + (Clean $message))
    Write-Host ("[Demiurgos] " + $message)
}
function Start-Stage([int]$pct, [int]$cap, [int]$seconds, [string]$message) {
    Write-ProgressEvent ("S|" + $pct + "|" + $cap + "|" + $seconds + "|" + (Clean $message))
    Write-Host ("[Demiurgos] " + $message)
}
function Write-Step([string]$message) { Write-Host "[Demiurgos] $message" }
function Fail([string]$message) { Write-ProgressEvent ("E|" + (Clean $message)); Write-Host ("ERROR: " + $message) -ForegroundColor Red; exit 1 }

$payload = (Resolve-Path -LiteralPath $PayloadDir).Path
if (-not (Test-Path -LiteralPath (Join-Path $payload 'install-offline.ps1') -PathType Leaf)) {
    Fail "No se encontraron los archivos necesarios del instalador."
}
$installRoot = if ($env:DEMIURGOS_HOME) { $env:DEMIURGOS_HOME } else { Join-Path $env:LOCALAPPDATA 'Demiurgos' }
New-Item -ItemType Directory -Force -Path $installRoot | Out-Null
$work = Join-Path $installRoot ('.offline-' + [guid]::NewGuid().ToString('N').Substring(0, 8))
New-Item -ItemType Directory -Force -Path $work | Out-Null

try {
    Report-Milestone 1 'Preparando la instalación...'

    # 1) Application: run the verified core installer fully offline.
    $pyDest = Join-Path $installRoot 'python'
    if (-not (Test-Path -LiteralPath (Join-Path $pyDest 'cpython-3.12.8-windows-x86_64-none') -PathType Container)) {
        Start-Stage 4 9 20 'Preparando los archivos necesarios...'
        New-Item -ItemType Directory -Force -Path $pyDest | Out-Null
        $rc = robocopy (Join-Path $payload 'python312') $pyDest /E /NFL /NDL /NJH /NJS /NP
        if ($LASTEXITCODE -ge 8) { Fail "No se pudieron preparar los archivos necesarios." }
    }
    Report-Milestone 10 'Archivos listos.'

    $channel = Join-Path $payload 'channel'
    $wheelhouse = Join-Path $payload 'app-wheels'
    $names = @('DEMIURGOS_HOME','DEMIURGOS_DATA_ROOT','DEMIURGOS_VERSION','DEMIURGOS_URL_BASE','MINISIGN_PUBKEY','DEMIURGOS_HERMES_SKIP','DEMIURGOS_NO_BROWSER','UV_NO_INDEX','UV_OFFLINE','UV_FIND_LINKS','UV_CACHE_DIR','PATH')
    $saved = @{}
    foreach ($n in $names) { $saved[$n] = [Environment]::GetEnvironmentVariable($n, 'Process') }
    try {
        $env:DEMIURGOS_HOME = $installRoot
        $env:DEMIURGOS_VERSION = $appVersion
        $env:DEMIURGOS_URL_BASE = 'file://' + ($channel -replace '\\', '/')
        $env:MINISIGN_PUBKEY = $pubkey
        $env:DEMIURGOS_HERMES_SKIP = '1'
        $env:DEMIURGOS_NO_BROWSER = '1'
        $env:UV_NO_INDEX = '1'
        $env:UV_OFFLINE = '1'
        $env:UV_FIND_LINKS = $wheelhouse
        $env:UV_CACHE_DIR = Join-Path $work 'app-uv-cache'
        $env:PATH = (Join-Path $channel 'tools') + ';' + $env:PATH
        if ($saved['DEMIURGOS_DATA_ROOT']) { $env:DEMIURGOS_DATA_ROOT = $saved['DEMIURGOS_DATA_ROOT'] }
        else { Remove-Item Env:DEMIURGOS_DATA_ROOT -ErrorAction SilentlyContinue }

        Start-Stage 10 32 90 'Instalando Demiurgos... Si Windows pide un permiso de administrador, acéptalo.'
        $coreLog = Join-Path $work 'core.log'
        $ErrorActionPreference = 'Continue'
        & powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $channel 'scripts\install-demiurgos.ps1') *> $coreLog
        $coreRc = $LASTEXITCODE
        $ErrorActionPreference = 'Stop'
        if ($coreRc -ne 0) {
            Get-Content -LiteralPath $coreLog -Tail 30
            Fail "No se pudo instalar la aplicación. Vuelve a intentarlo."
        }
        $channelRecord = @{ schema_version = 1; url_base = $officialChannel } | ConvertTo-Json
        [IO.File]::WriteAllText((Join-Path $installRoot 'channel.json'), $channelRecord + "`n", (New-Object System.Text.UTF8Encoding($false)))
    } finally {
        foreach ($n in $names) {
            if ($null -eq $saved[$n]) { Remove-Item -Path ("Env:" + $n) -ErrorAction SilentlyContinue }
            else { Set-Item -Path ("Env:" + $n) -Value $saved[$n] }
        }
    }

    $current = Join-Path $installRoot 'current'
    if (-not (Test-Path -LiteralPath (Join-Path $current '.venv\Scripts\python.exe') -PathType Leaf)) {
        Fail 'No se pudo completar la instalación. Vuelve a intentarlo.'
    }
    Report-Milestone 35 'Aplicación instalada.'

    # 2) Assistant runtime: pruned archive + prebuilt tools store + offline wheels.
    $hermesHome = if ($env:DEMIURGOS_HERMES_HOME) { $env:DEMIURGOS_HERMES_HOME } else { Join-Path $installRoot 'hermes' }
    $agentRoot = if ($env:DEMIURGOS_HERMES_AGENT_ROOT) { $env:DEMIURGOS_HERMES_AGENT_ROOT } else { Join-Path $installRoot 'hermes-agent' }
    $marker = Join-Path $agentRoot '.demiurgos-pin'
    $already = $false
    if (Test-Path -LiteralPath $marker -PathType Leaf) {
        $found = ([string](Get-Content -LiteralPath $marker -Raw)).Trim()
        if ($found -eq $pin -and (Test-Path -LiteralPath (Join-Path $agentRoot '.hermes\bin\hermes.exe') -PathType Leaf)) {
            $already = $true
        }
    }
    if (-not $already) {
        Start-Stage 36 42 12 'Preparando el asistente...'
        $hermesStage = Join-Path $work 'hermes-agent'
        New-Item -ItemType Directory -Force -Path $hermesStage | Out-Null
        & tar.exe -xzf (Join-Path $payload ("hermes-runtime\" + $hermesArchive)) -C $hermesStage
        if ($LASTEXITCODE -ne 0) { Fail 'No se pudo preparar el asistente. Vuelve a intentarlo.' }
        $stageMarker = Join-Path $hermesStage '.demiurgos-pin'
        if (-not (Test-Path -LiteralPath $stageMarker -PathType Leaf)) { Fail 'No se pudo preparar el asistente. Vuelve a intentarlo.' }
        if (([string](Get-Content -LiteralPath $stageMarker -Raw)).Trim() -ne $pin) { Fail 'No se pudo preparar el asistente. Vuelve a intentarlo.' }
        $apiServer = Join-Path $hermesStage 'gateway\platforms\api_server.py'
        if (-not (Select-String -LiteralPath $apiServer -Pattern 'no_tools' -Quiet)) { Fail 'No se pudo preparar el asistente. Vuelve a intentarlo.' }
        if (Test-Path -LiteralPath $agentRoot) {
            $backup = Join-Path $installRoot ('hermes-agent.previous-' + (Get-Date -Format 'yyyyMMddHHmmss'))
            Move-Item -LiteralPath $agentRoot -Destination $backup
        }
        Move-Item -LiteralPath $hermesStage -Destination $agentRoot
        New-Item -ItemType Directory -Force -Path $hermesHome | Out-Null
        Start-Stage 42 55 25 'Configurando el asistente...'
        $toolsDest = Join-Path $hermesHome 'tools'
        if (Test-Path -LiteralPath $toolsDest) { Remove-Item -LiteralPath $toolsDest -Recurse -Force }
        $rc = robocopy (Join-Path $payload 'hermes-tools') $toolsDest /E /NFL /NDL /NJH /NJS /NP
        if ($LASTEXITCODE -ge 8) { Fail "No se pudo preparar el asistente. Vuelve a intentarlo." }

        $agentAbs = (Resolve-Path -LiteralPath $agentRoot).Path
        $hasher = [System.Security.Cryptography.SHA256]::Create()
        try {
            $hashBytes = $hasher.ComputeHash([System.Text.Encoding]::UTF8.GetBytes($agentAbs))
            $key = (-join ($hashBytes | ForEach-Object { $_.ToString('x2') })).Substring(0, 16)
        } finally { $hasher.Dispose() }
        $state = Join-Path $hermesHome ("installs\" + $key)
        New-Item -ItemType Directory -Force -Path $state | Out-Null
        Set-Content -LiteralPath (Join-Path $state 'declined-packages.json') -Value '{"schema": 1, "declined": ["chromium", "cua-driver"]}' -Encoding ascii

        $names2 = @('HERMES_HOME','HERMES_RUNTIME_DIR','HERMES_AGENT_ROOT','UV_CACHE_DIR','UV_OFFLINE','UV_NO_INDEX','UV_FIND_LINKS')
        $saved2 = @{}
        foreach ($n in $names2) { $saved2[$n] = [Environment]::GetEnvironmentVariable($n, 'Process') }
        try {
            $env:HERMES_HOME = $hermesHome
            $env:HERMES_RUNTIME_DIR = $toolsDest
            $env:HERMES_AGENT_ROOT = $agentRoot
            $env:UV_CACHE_DIR = Join-Path $work 'hermes-uv-cache'
            $env:UV_OFFLINE = '1'
            $env:UV_NO_INDEX = '1'
            $env:UV_FIND_LINKS = Join-Path $payload 'hermes-wheels'
            $py = Join-Path $toolsDest ($toolsPython + '\python.exe')
            if (-not (Test-Path -LiteralPath $py -PathType Leaf)) { Fail 'No se pudo preparar el asistente. Vuelve a intentarlo.' }
            $pmLog = Join-Path $work 'hermes-pm.log'
            Push-Location $agentRoot
            try {
                Start-Stage 55 66 35 'Verificando el asistente...'
                $ErrorActionPreference = 'Continue'
                & $py -m pm.cli install --tools-only --trust-recorded *> $pmLog
                $pm1 = $LASTEXITCODE
                if ($pm1 -eq 0) {
                    Start-Stage 66 91 150 'Terminando de instalar el asistente...'
                    & $py -m pm.cli install --extra web --extra mcp --extra telegram --extra edge-tts *>> $pmLog
                    $pm2 = $LASTEXITCODE
                } else { $pm2 = 1 }
                $ErrorActionPreference = 'Stop'
            } finally { Pop-Location }
            if ($pm1 -ne 0 -or $pm2 -ne 0) {
                if (Test-Path -LiteralPath $pmLog) { Get-Content -LiteralPath $pmLog -Tail 30 }
                Fail "No se pudo terminar de instalar el asistente. Vuelve a intentarlo."
            }
        } finally {
            foreach ($n in $names2) {
                if ($null -eq $saved2[$n]) { Remove-Item -Path ("Env:" + $n) -ErrorAction SilentlyContinue }
                else { Set-Item -Path ("Env:" + $n) -Value $saved2[$n] }
            }
        }
    }
    Report-Milestone 93 'Asistente instalado.'

    $config = Join-Path $hermesHome 'config.yaml'
    if (-not (Test-Path -LiteralPath $config -PathType Leaf)) { Set-Content -LiteralPath $config -Value 'model: {}' -Encoding ASCII }
    $envFile = Join-Path $hermesHome '.env'
    $lines = @()
    if (Test-Path -LiteralPath $envFile -PathType Leaf) { $lines = @(Get-Content -LiteralPath $envFile) }
    $hasEnabled = $false
    foreach ($line in $lines) { if ($line -match '^API_SERVER_ENABLED=') { $hasEnabled = $true; break } }
    if (-not $hasEnabled) {
        $lines += 'API_SERVER_ENABLED=true'
        Set-Content -LiteralPath $envFile -Value $lines -Encoding ASCII
    }
    $launcher = Join-Path $agentRoot '.hermes\bin\hermes.exe'
    if (-not (Test-Path -LiteralPath $launcher -PathType Leaf)) { Fail 'No se pudo terminar de instalar el asistente. Vuelve a intentarlo.' }

    # 3) Graph MCP wiring (same merge the core runs after provisioning).
    Start-Stage 95 99 15 'Finalizando la configuración...'
    $appPy = Join-Path $current '.venv\Scripts\python.exe'
    $wiki = Join-Path $current 'src\tools\demiurgos-suite\wiki'
    $program = @'
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
from hermes_profile_config import merge_disabled_toolsets, merge_graph_mcp_server, remove_engram_mcp_server
config = Path(sys.argv[2])
merge_graph_mcp_server(config)
merge_disabled_toolsets(config)
remove_engram_mcp_server(config)
'@
    $program | & $appPy - $wiki $config
    if ($LASTEXITCODE -ne 0) { Fail 'No se pudo finalizar la configuración. Vuelve a intentarlo.' }

    Report-Milestone 100 '¡Listo! La instalación terminó correctamente.'
    Write-Step "Listo: Demiurgos se instaló en $installRoot"
    Write-Step 'Puedes abrir Demiurgos desde el acceso directo del escritorio o del menú Inicio.'
} catch {
    Write-ProgressEvent "E|No se pudo completar la instalación. Vuelve a intentarlo."
    Write-Host ("ERROR: " + $_.Exception.Message) -ForegroundColor Red
    exit 1
} finally {
    Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction SilentlyContinue
}
exit 0
