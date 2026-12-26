# ---------------------------------------------------------------------------
# Provision the product-owned Hermes runtime (S5/S7, hermes-core-runtime T4).
#
# Windows parity of scripts/provision-hermes.sh. The runtime is the pinned
# Demiurgos fork, installed under the product root, never the user's personal
# %USERPROFILE%\.hermes and never whatever `hermes` happens to be on PATH:
#
#   <install root>\hermes-agent   pinned pruned source tree + product patches
#                                 (exact launcher at
#                                 <checkout>\.hermes\bin\hermes.exe)
#   <install root>\hermes         dedicated HERMES_HOME (skills, tools store)
#   <install root>\hermes\tools   HERMES_RUNTIME_DIR (pm tool store)
#
# The source comes from the signed channel as a pruned, product-built archive
# (`hermes-runtime-<pin12>.tar.gz`) whose SHA-256 is read from the channel
# SHA256SUMS (the installer passes the verified manifest path) and verified
# before extraction. No git and no MinGit are required. The tree carries the
# `.demiurgos-pin` marker with the pinned commit; boot/--check verify it (a
# legacy git checkout at the pin is still accepted).
#
# A pre-existing Hermes is reported, never modified. The checkout's exact
# launcher is the product entry point; the patched setup runs in Demiurgos
# runtime mode (`-DemiurgosRuntime`) so only the tool closure plus the minimal
# runtime extras (web, mcp, telegram, edge-tts) install: no Hermes test
# environment, no developer profile/shell writes. The uv download cache is
# removed after provisioning.
#
# Usage:
#   powershell.exe -NoProfile -File provision-hermes.ps1 [-InstallRoot PATH]
#   powershell.exe -NoProfile -File provision-hermes.ps1 -Check [-InstallRoot PATH]
#
# Test seams: DEMIURGOS_HERMES_PIN, DEMIURGOS_HERMES_RUNTIME_URL,
# DEMIURGOS_HERMES_RUNTIME_SHA256, DEMIURGOS_URL_BASE, DEMIURGOS_SUMS_FILE,
# DEMIURGOS_HERMES_SKIP=1, DEMIURGOS_GIT (legacy checkouts).
#
# ASCII-only on purpose: Windows PowerShell 5.1 mis-decodes BOM-less UTF-8.
# ---------------------------------------------------------------------------

param(
    [switch]$Check,
    [string]$InstallRoot = ""
)

$ErrorActionPreference = "Stop"

$pin = if ($env:DEMIURGOS_HERMES_PIN) { $env:DEMIURGOS_HERMES_PIN } else { "d046ff9905b8470c4a0cfd5e9da566986056b438" }
$channelBase = if ($env:DEMIURGOS_URL_BASE) { $env:DEMIURGOS_URL_BASE } else { "https://raw.githubusercontent.com/maar1223/demiurgos-releases/main" }
$archiveName = if ($pin -match '^[0-9a-fA-F]{40}$') { "hermes-runtime-" + $pin.Substring(0, 12) + ".tar.gz" } else { "hermes-runtime.tar.gz" }
$archiveUrl = if ($env:DEMIURGOS_HERMES_RUNTIME_URL) { $env:DEMIURGOS_HERMES_RUNTIME_URL } else { "$channelBase/$archiveName" }
$archiveShaOverride = if ($env:DEMIURGOS_HERMES_RUNTIME_SHA256) { $env:DEMIURGOS_HERMES_RUNTIME_SHA256 } else { "" }
$sumsFile = if ($env:DEMIURGOS_SUMS_FILE) { $env:DEMIURGOS_SUMS_FILE } else { "" }
$gitBin = if ($env:DEMIURGOS_GIT) { $env:DEMIURGOS_GIT } else { "git" }

if ($InstallRoot) {
    $root = $InstallRoot
} elseif ($env:DEMIURGOS_HOME) {
    $root = $env:DEMIURGOS_HOME
} else {
    $root = Join-Path $env:LOCALAPPDATA "Demiurgos"
}
$hermesHome = if ($env:DEMIURGOS_HERMES_HOME) { $env:DEMIURGOS_HERMES_HOME } else { Join-Path $root "hermes" }
$agentRoot = if ($env:DEMIURGOS_HERMES_AGENT_ROOT) { $env:DEMIURGOS_HERMES_AGENT_ROOT } else { Join-Path $root "hermes-agent" }
$runtimeDir = Join-Path $hermesHome "tools"

function Write-Log([string]$message) { Write-Host "provision-hermes: $message" }
function Write-Warn([string]$message) { Write-Host "provision-hermes: warning: $message" -ForegroundColor Yellow }
function Fail([string]$message) {
    Write-Host "provision-hermes: error: $message" -ForegroundColor Red
    exit 1
}

function Test-ValidPin([string]$value) {
    return ($value -match '^[0-9a-fA-F]{40}$')
}

function Get-LegacyCheckoutHead([string]$dir) {
    if (-not (Test-Path -LiteralPath (Join-Path $dir ".git") -PathType Container)) { return "" }
    $gitCmd = Get-Command $gitBin -ErrorAction SilentlyContinue
    if (-not $gitCmd) { return "" }
    $head = & $gitBin -C $dir rev-parse HEAD 2>$null
    if ($LASTEXITCODE -ne 0) { return "" }
    return ([string]$head).Trim()
}

function Get-RuntimeFoundPin([string]$dir) {
    $marker = Join-Path $dir ".demiurgos-pin"
    if (Test-Path -LiteralPath $marker -PathType Leaf) {
        return ([string](Get-Content -LiteralPath $marker -Raw)).Trim()
    }
    # Legacy installs: a pinned git checkout from before the pruned archive.
    $legacy = Get-LegacyCheckoutHead $dir
    if ($legacy) { return $legacy }
    return "nothing"
}

function Test-RuntimeAtPin {
    if (-not (Test-Path -LiteralPath $agentRoot -PathType Container)) { return $false }
    return ((Get-RuntimeFoundPin $agentRoot) -eq $pin)
}

function Test-RuntimeMarkerAtPin {
    $marker = Join-Path $agentRoot ".demiurgos-pin"
    if (-not (Test-Path -LiteralPath $marker -PathType Leaf)) { return $false }
    $value = ([string](Get-Content -LiteralPath $marker -Raw)).Trim()
    return ($value -eq $pin)
}

function Get-RuntimeLauncher {
    return (Join-Path $agentRoot ".hermes\bin\hermes.exe")
}

function Test-Provisioned {
    # Only the pruned archive tree (marker) is the current provisioned shape;
    # a legacy git checkout at the pin is still accepted by -Check/boot but
    # gets migrated (replaced) on the next provisioning run.
    return ((Test-RuntimeMarkerAtPin) -and (Test-Path -LiteralPath (Get-RuntimeLauncher) -PathType Leaf))
}

function Report-PriorInstall {
    $found = $false
    $onPath = Get-Command hermes -ErrorAction SilentlyContinue
    if ($onPath) {
        Write-Log "found an existing Hermes on PATH: $($onPath.Source) (left untouched)"
        $found = $true
    }
    $personal = Join-Path $env:USERPROFILE ".hermes"
    if (Test-Path -LiteralPath $personal -PathType Container) {
        Write-Log "found an existing personal profile: $personal (left untouched)"
        $found = $true
    }
    if ($found) {
        Write-Log "the product-owned runtime below is used regardless."
    }
}

function Test-Runtime {
    if (-not (Test-Path -LiteralPath $agentRoot -PathType Container)) {
        Write-Host "provision-hermes: expected the product runtime at $agentRoot (pin $pin), found nothing; re-run the installer or this script." -ForegroundColor Red
        return $false
    }
    $found = Get-RuntimeFoundPin $agentRoot
    if ($found -ne $pin) {
        Write-Host "provision-hermes: expected pin $pin at $agentRoot, found $(if ($found) { $found } else { 'unknown' }); re-run the installer or this script." -ForegroundColor Red
        return $false
    }
    $launcher = Get-RuntimeLauncher
    if (-not (Test-Path -LiteralPath $launcher -PathType Leaf)) {
        Write-Host "provision-hermes: expected the runtime launcher at $launcher, found none; re-run the installer or this script." -ForegroundColor Red
        return $false
    }
    return $true
}

function Get-ExpectedArchiveSha256 {
    if ($archiveShaOverride) { return $archiveShaOverride.ToLowerInvariant() }
    if (-not $sumsFile -or -not (Test-Path -LiteralPath $sumsFile -PathType Leaf)) {
        Fail "no verified checksum manifest for the runtime archive (expected DEMIURGOS_SUMS_FILE from the installer, or DEMIURGOS_HERMES_RUNTIME_SHA256 for a hermetic run); re-run the Demiurgos installer"
    }
    foreach ($line in Get-Content -LiteralPath $sumsFile) {
        $trimmed = "$line".Trim()
        if (-not $trimmed) { continue }
        $parts = $trimmed -split '\s+', 2
        if ($parts.Count -eq 2 -and $parts[1].Trim() -eq $archiveName) {
            if ($parts[0] -match '^[0-9a-fA-F]{64}$') { return $parts[0].ToLowerInvariant() }
        }
    }
    Fail "SHA256SUMS has no entry for $archiveName; fix the channel and re-run"
}

function Get-FileSha256Hex([string]$path) {
    return (Get-FileHash -Algorithm SHA256 -LiteralPath $path).Hash.ToLowerInvariant()
}

function Invoke-DownloadArchive([string]$dest) {
    $parent = Split-Path -Parent $dest
    if ($parent) { New-Item -ItemType Directory -Force -Path $parent | Out-Null }
    if ($archiveUrl -like 'file://*') {
        $local = ([uri]$archiveUrl).LocalPath
        try {
            Copy-Item -LiteralPath $local -Destination $dest -Force
        } catch {
            Fail "cannot copy the runtime archive from $archiveUrl; check the path or channel and re-run"
        }
    } elseif ($archiveUrl -match '^https?://') {
        try {
            Invoke-WebRequest -Uri $archiveUrl -OutFile $dest -UseBasicParsing
        } catch {
            Fail "cannot download the runtime archive $archiveName from $archiveUrl; check network access and re-run"
        }
    } else {
        Fail "unsupported runtime archive URL scheme: $archiveUrl (use https:// or file://)"
    }
}

function Test-RuntimeTree([string]$tree) {
    $marker = Join-Path $tree ".demiurgos-pin"
    if (-not (Test-Path -LiteralPath $marker -PathType Leaf)) {
        return "expected the runtime archive to carry .demiurgos-pin, found none; fix the pin and the channel archive"
    }
    $foundPin = ([string](Get-Content -LiteralPath $marker -Raw)).Trim()
    if ($foundPin -ne $pin) {
        return "expected pin $pin in the runtime archive, found $(if ($foundPin) { $foundPin } else { 'nothing' }); fix the pin and the channel archive"
    }
    $apiServer = Join-Path $tree "gateway\platforms\api_server.py"
    if (-not (Test-Path -LiteralPath $apiServer -PathType Leaf) -or
        -not (Select-String -LiteralPath $apiServer -Pattern "no_tools" -Quiet)) {
        return "expected the Demiurgos no_tools patch in the tree at $tree, found none; fix the pin and the channel archive"
    }
    if (-not (Test-Path -LiteralPath (Join-Path $tree "setup-hermes.ps1") -PathType Leaf)) {
        return "expected the runtime setup script at $tree\setup-hermes.ps1, found none; fix the pin and the channel archive"
    }
    if (-not (Test-Path -LiteralPath (Join-Path $tree "pm\lock.json") -PathType Leaf)) {
        return "expected the runtime package lock at $tree\pm\lock.json, found none; fix the pin and the channel archive"
    }
    return ""
}

function Install-RuntimeTree {
    if (Test-RuntimeMarkerAtPin) {
        Write-Log "runtime tree already at the pinned commit $pin"
        return
    }
    if (-not (Test-ValidPin $pin)) {
        Fail "invalid pinned commit '$pin' (expected 40 hexadecimal characters)"
    }
    New-Item -ItemType Directory -Force -Path $root | Out-Null
    $staging = Join-Path $root (".provision-hermes-" + $PID)
    if (Test-Path -LiteralPath $staging) { Remove-Item -LiteralPath $staging -Recurse -Force }
    $tree = Join-Path $staging "tree"
    New-Item -ItemType Directory -Force -Path $tree | Out-Null
    $archive = Join-Path $staging "runtime.tar.gz"
    Invoke-DownloadArchive $archive
    $expected = Get-ExpectedArchiveSha256
    $actual = Get-FileSha256Hex $archive
    if (-not $expected -or $actual -ne $expected) {
        Remove-Item -LiteralPath $staging -Recurse -Force -ErrorAction SilentlyContinue
        Fail "checksum mismatch for $archiveName (got $actual, expected $(if ($expected) { $expected } else { 'none' })); the download is corrupt or tampered - fix the channel and re-run"
    }
    $tar = Get-Command tar.exe -ErrorAction SilentlyContinue
    if (-not $tar) {
        Remove-Item -LiteralPath $staging -Recurse -Force -ErrorAction SilentlyContinue
        Fail "tar.exe is required to extract $archiveName; install Windows 10 1803+ or fix PATH and re-run"
    }
    & $tar.Source -xzf $archive -C $tree
    if ($LASTEXITCODE -ne 0) {
        Remove-Item -LiteralPath $staging -Recurse -Force -ErrorAction SilentlyContinue
        Fail "cannot extract the runtime archive $archiveName; the download is corrupt - fix the channel and re-run"
    }
    Remove-Item -LiteralPath $archive -Force -ErrorAction SilentlyContinue
    $treeError = Test-RuntimeTree $tree
    if ($treeError) {
        Remove-Item -LiteralPath $staging -Recurse -Force -ErrorAction SilentlyContinue
        Fail $treeError
    }
    if (Test-Path -LiteralPath $agentRoot) {
        $backup = Join-Path $root ("hermes-agent.previous-" + (Get-Date -Format "yyyyMMddHHmmss"))
        Move-Item -LiteralPath $agentRoot -Destination $backup
        Write-Warn "previous runtime tree moved to $backup"
    }
    Move-Item -LiteralPath $tree -Destination $agentRoot
    Remove-Item -LiteralPath $staging -Recurse -Force -ErrorAction SilentlyContinue
}

function Invoke-HermesSetup {
    $setup = Join-Path $agentRoot "setup-hermes.ps1"
    if (-not (Test-Path -LiteralPath $setup -PathType Leaf)) {
        Fail "the pinned tree at $agentRoot has no setup-hermes.ps1; fix the pin and the channel archive"
    }
    $scratch = Join-Path $root (".provision-hermes-home-" + $PID)
    if (Test-Path -LiteralPath $scratch) { Remove-Item -LiteralPath $scratch -Recurse -Force }
    New-Item -ItemType Directory -Force -Path $scratch | Out-Null
    Write-Log "installing the runtime (runtime mode: minimal extras, no test environment)"
    # Scratch HOME + uv caches so no user cache or shell profile is touched;
    # the dedicated HERMES_HOME/RUNTIME_DIR keep the install product-owned.
    $env:HOME = $scratch
    $env:UV_CACHE_DIR = Join-Path $scratch "uv-cache"
    $env:UV_PYTHON_INSTALL_DIR = Join-Path $scratch "uv-python"
    $env:HERMES_HOME = $hermesHome
    $env:HERMES_RUNTIME_DIR = $runtimeDir
    $env:HERMES_AGENT_ROOT = $agentRoot
    Push-Location $agentRoot
    try {
        & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $setup -DemiurgosRuntime
        $code = $LASTEXITCODE
    } finally {
        Pop-Location
    }
    Remove-Item -LiteralPath $scratch -Recurse -Force -ErrorAction SilentlyContinue
    if ($code -ne 0) {
        Fail "setup-hermes.ps1 -DemiurgosRuntime failed; expected pin $pin at $agentRoot - fix the error above and re-run"
    }
}

function Invoke-CleanUvCache {
    $cache = Join-Path $hermesHome "cache\uv"
    if (-not (Test-Path -LiteralPath $cache)) { return }
    try {
        Remove-Item -LiteralPath $cache -Recurse -Force
        Write-Log "removed the uv download cache at $cache"
    } catch {
        Write-Warn "could not remove the uv download cache at $cache"
    }
}

function Invoke-SeedProfile {
    if (-not (Test-Path -LiteralPath $hermesHome -PathType Container)) {
        New-Item -ItemType Directory -Force -Path $hermesHome | Out-Null
    }
    $config = Join-Path $hermesHome "config.yaml"
    if (-not (Test-Path -LiteralPath $config -PathType Leaf)) {
        Set-Content -LiteralPath $config -Value "model: {}" -Encoding ASCII
        Write-Log "seeded the dedicated profile config at $config"
    }
    $envFile = Join-Path $hermesHome ".env"
    $lines = @()
    if (Test-Path -LiteralPath $envFile -PathType Leaf) { $lines = @(Get-Content -LiteralPath $envFile) }
    $has = $false
    foreach ($line in $lines) {
        if ($line -match '^API_SERVER_ENABLED=') { $has = $true; break }
    }
    if (-not $has) {
        $lines += "API_SERVER_ENABLED=true"
        Set-Content -LiteralPath $envFile -Value $lines -Encoding ASCII
    }
}

function Invoke-SeedDeclinedPackages {
    # Research-only assistant (Phase 3 T3.2): decline Hermes' optional defaults,
    # Chromium (browser automation) and cua-driver (desktop control), through
    # PM's own per-installation record so a bare pm install/update never re-adds
    # them. An existing record is the user's explicit choice and is never
    # overwritten. web_search/web_extract (research) need neither binary.
    if (-not (Test-Path -LiteralPath $agentRoot -PathType Container)) {
        Write-Warn "cannot resolve the runtime tree; optional-package declines not recorded"
        return
    }
    $agentAbs = (Resolve-Path -LiteralPath $agentRoot).Path
    $hasher = [System.Security.Cryptography.SHA256]::Create()
    try {
        $bytes = $hasher.ComputeHash([System.Text.Encoding]::UTF8.GetBytes($agentAbs))
    } finally {
        $hasher.Dispose()
    }
    $key = (-join ($bytes | ForEach-Object { $_.ToString("x2") })).Substring(0, 16)
    $state = Join-Path (Join-Path $hermesHome "installs") $key
    $record = Join-Path $state "declined-packages.json"
    if (Test-Path -LiteralPath $record -PathType Leaf) {
        Write-Log "optional-package declines already recorded at $record (left untouched)"
        return
    }
    New-Item -ItemType Directory -Force -Path $state | Out-Null
    $json = "{`n  `"schema`": 1,`n  `"declined`": [`n    `"chromium`",`n    `"cua-driver`"`n  ]`n}`n"
    Set-Content -LiteralPath $record -Value $json -Encoding ASCII -NoNewline
    Write-Log "declined optional packages: chromium (browser automation), cua-driver (desktop control)"
}

function Invoke-Provision {
    Report-PriorInstall
    if (Test-Provisioned) {
        # Tree exists: record the declines even on the fast path so a later
        # update of an existing install never re-adds the packages.
        Invoke-SeedDeclinedPackages
        Write-Log "runtime already provisioned at $agentRoot (pin $pin)"
        Invoke-SeedProfile
        return
    }
    if (-not (Test-ValidPin $pin)) {
        Fail "invalid pinned commit '$pin' (expected 40 hexadecimal characters)"
    }
    Install-RuntimeTree
    # The tree now exists (PM keys its state by its path), so the decline
    # lands before the tool closure install that the setup runs.
    Invoke-SeedDeclinedPackages
    Invoke-HermesSetup
    Invoke-CleanUvCache
    if (-not (Test-Runtime)) {
        Fail "post-install verification failed; the assistant runtime is not usable"
    }
    Invoke-SeedProfile
    Write-Log "runtime ready at $agentRoot (pin $pin)"
}

if ($env:DEMIURGOS_HERMES_SKIP -eq "1") {
    Write-Log "provisioning skipped (DEMIURGOS_HERMES_SKIP=1)"
    exit 0
}

if ($Check) {
    if (Test-Runtime) { exit 0 }
    exit 1
}

Invoke-Provision
