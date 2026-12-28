# ---------------------------------------------------------------------------
# Demiurgos Windows installer core (S3b - design S3-1..S3-7 parity, tasks
# 5.1-5.5). Windows PowerShell 5.1.
#
# Parity implementation of scripts/install-demiurgos.sh. Provisions a runnable
# Demiurgos under %LOCALAPPDATA%\Demiurgos with NO pre-installed
# Python/Node/compiler, NO elevated install and NO source clone:
#
#   1. floors preflight      Windows 10/11 x86_64 ONLY (decision #3579),
#                            LongPathsEnabled (enabled once with a single
#                            bounded UAC consent when Windows ships it off),
#                            free disk; unsupported Windows/arch fail fast
#                            with the documented manual-install alternative
#   2. version resolve       DEMIURGOS_VERSION else `latest`
#   3. download+verify       version.json, SHA256SUMS (+ .minisig when
#                            present), payload from DEMIURGOS_URL_BASE
#                            (https:// or file:// for hermetic harnesses)
#   4. uv provisioning       pinned UV_VERSION, verified against the channel's
#                            signed uv-shas.env (DEMIURGOS_UV_SHA256 override for
#                            tests)
#   5. runtime               UV_PYTHON_INSTALL_DIR uv python install 3.12,
#                            uv venv --python 3.12 <stage>\.venv,
#                            uv pip install --require-hashes
#                            --only-binary=:all: -r requirements.lock
#                            (mandatory; optional extras best-effort)
#   6. atomic staging        <install_root>\.staging\<version>-<rand> on the
#                            SAME filesystem -> Move-Item -> app\<version> ->
#                            flip `current` JUNCTION (S0-C); failure leaves NO
#                            runnable state
#   7. data root             explicit -DataRoot PATH (recorded in the
#                            pointer) or, without it, bootstrap-once the
#                            default <documents>\Demiurgos + .env seed; the
#                            DEMIURGOS_DATA_ROOT override never writes the
#                            pointer but always seeds .env (S0-A, step 4).
#                            The payload's foundational methodology seeds are
#                            copied once into the data root (the app reads
#                            them there, never from the code tree). After a
#                            successful install the obsolete app trees are
#                            pruned: current + the newest bootable other (the
#                            launcher's rollback target).
#
# The core NEVER runs a package manager other than the verified uv, NEVER
# executes files from the payload (only the launcher the user starts runs),
# and NEVER installs or runs elevated. The ONLY administrator consent it may
# ask for is one bounded UAC prompt that writes LongPathsEnabled=1 when
# Windows ships it disabled; declining it fails fast before any file is
# written and the install itself always stays in the user profile.
#
# ASCII-only on purpose: Windows PowerShell 5.1 mis-decodes BOM-less UTF-8.
#
# Env contract (frozen layout, docs/architecture/INSTALL_LAYOUT.md):
#   DEMIURGOS_URL_BASE   channel base (REQUIRED; https:// or file://)
#   DEMIURGOS_VERSION    pin; default `latest`
#   DEMIURGOS_HOME       install root; default %LOCALAPPDATA%\Demiurgos
#   DEMIURGOS_DATA_ROOT  data root override for this install (wins); it does
#                        NOT write the pointer and says so. Use -DataRoot for a
#                        choice that must survive the install.
#   -DataRoot PATH       install-time choice of the content folder: recorded in
#                        the pointer, folders and .env created there. A relative
#                        path is normalized. The installer never prompts.
#   DEMIURGOS_UV_SHA256  expected uv archive sha256 (single-target test seam;
#                        a normal install reads the signed uv-shas.env)
#   DEMIURGOS_HERMES_SKIP  "1" -> skip the assistant runtime provisioning
#                        (hermetic installer harnesses; never a normal install).
#                        scripts/provision-hermes.ps1 is downloaded and
#                        verified against the signed SHA256SUMS before it runs.
#   UV_VERSION           pinned uv version
#   DEMIURGOS_LANGUAGE   seeded data-root locale (default es)
#   DEMIURGOS_WORLD      optional seeded world
#   DEMIURGOS_SEED_ONLY  "1" -> seed-only entry point: run ONLY the
#                        data-root bootstrap-once + .env seed (design S3-7)
#                        and exit 0. No download, no uv, no staging, no
#                        DEMIURGOS_URL_BASE required. Resolution order is the
#                        installer's own (DEMIURGOS_DATA_ROOT env -> existing
#                        pointer -> bootstrap-once). Idempotent: an existing
#                        pointer and .env are preserved byte-for-byte.
#   DEMIURGOS_FAKE_OS / DEMIURGOS_FAKE_ARCH / DEMIURGOS_FAKE_WINDOWS_VERSION /
#   DEMIURGOS_FAKE_LONGPATHS
#                        detection TEST SEAMS (same pattern as
#                        DEMIURGOS_UV_SHA256): default to real detection;
#                        hermetic harnesses simulate supported/unsupported
#                        platforms without editing this script at runtime.
#
# Decision #3579 NARROWS the declared matrix: the .docx importer must be
# uniform (present) on every supported system, so Windows on ARM/32-bit,
# Windows below the floor and disabled long paths are NOT supported and fail
# fast in the floors preflight with the documented manual-install alternative.
# The closure proof (D3) confirms the exact minimum Windows version; the
# mandatory/optional split stays as a safety net.
# ---------------------------------------------------------------------------

param(
    # Install-time choice of the author-content folder (step 4). It PERSISTS:
    # the value is written to the data-root pointer. DEMIURGOS_DATA_ROOT keeps
    # its run-time meaning and leaves the pointer alone.
    [string]$DataRoot
)

$ErrorActionPreference = "Stop"

# --- defaults ---------------------------------------------------------------
$urlBase = $env:DEMIURGOS_URL_BASE
$installRoot = if ($env:DEMIURGOS_HOME) { $env:DEMIURGOS_HOME } else { Join-Path $env:LOCALAPPDATA "Demiurgos" }
$version = if ($env:DEMIURGOS_VERSION) { $env:DEMIURGOS_VERSION } else { "latest" }
$uvVersion = if ($env:UV_VERSION) { $env:UV_VERSION } else { "0.5.24" }
$uvPythonInstallDir = Join-Path $installRoot "python"
$stagingRoot = Join-Path $installRoot ".staging"
# platformdirs user_config_dir("demiurgos") on Windows -> %APPDATA%\demiurgos
# (the same config dir the S2b launcher and data_root.py resolve).
$configDir = Join-Path $env:APPDATA "demiurgos"
$pointerFile = Join-Path $configDir "data-root.json"
# A relative -DataRoot is normalized before anything is written: a relative
# value in the pointer would resolve against whoever reads it later.
$dataRootChoice = if ($DataRoot) { [System.IO.Path]::GetFullPath($DataRoot) } else { "" }
# Single documented Windows floor (decision #3579). The closure proof (D3)
# confirms the exact minimum Windows version for the wheels-only mandatory
# closure; the floors preflight enforces exactly this constant and the fail
# message names it verbatim.
$windowsMinMajor = 10
$minFreeBytes = 2147483648   # 2 GiB

# Detection with test seams (see the env contract above): DEMIURGOS_FAKE_*
# default to the real values; hermetic harnesses override them to simulate
# platforms without editing this script at runtime.
$fakeOs = $env:DEMIURGOS_FAKE_OS
$arch = if ($env:DEMIURGOS_FAKE_ARCH) { $env:DEMIURGOS_FAKE_ARCH } else { $env:PROCESSOR_ARCHITECTURE }

# Work dirs created under the staging root (same filesystem, never a temp dir
# on another FS). Removed on failure so a failed install leaves no debris and
# no runnable state; the committed app/<version> is never touched.
$workDirs = New-Object System.Collections.Generic.List[string]
$script:stageDir = $null
$script:payloadFile = $null
$script:uvBin = $null
$script:dataRoot = $null
$script:envFile = $null
# Verified channel manifest (SHA256SUMS); reused by the runtime provisioner so
# the Hermes script is verified against the SAME signed manifest as the core.
$script:sumsFile = $null

# Dot-source the shared checksum verifier (design S3-2).
. (Join-Path (Split-Path -Parent $MyInvocation.MyCommand.Path) "lib\verify_checksum.ps1")

function Fail([string]$message) {
    throw "install-demiurgos: error: $message"
}

function Warn([string]$message) {
    Write-Host "install-demiurgos: warning: $message" -ForegroundColor Yellow
}

function Remove-WorkDirs {
    foreach ($d in $workDirs) {
        Remove-Item -LiteralPath $d -Recurse -Force -ErrorAction SilentlyContinue
    }
    if ($script:stageDir -and (Test-Path -LiteralPath $script:stageDir)) {
        Remove-Item -LiteralPath $script:stageDir -Recurse -Force -ErrorAction SilentlyContinue
    }
    # Leave no empty `.staging` shell behind once every work dir is gone.
    if ((Test-Path -LiteralPath $stagingRoot -PathType Container) -and
        -not (Get-ChildItem -LiteralPath $stagingRoot -Force -ErrorAction SilentlyContinue)) {
        Remove-Item -LiteralPath $stagingRoot -Force -ErrorAction SilentlyContinue
    }
}

# --- OS / arch --------------------------------------------------------------

function Get-UvArch {
    switch ($arch) {
        "AMD64" { return "x86_64" }
        "x86_64" { return "x86_64" }
        default {
            Fail "Windows on $arch is not supported: Demiurgos requires Windows 10/11 on x86_64. Manual install alternative: run Demiurgos from source on this machine - see the installation guide"
        }
    }
}

function Get-UvTarget {
    return "$(Get-UvArch)-pc-windows-msvc"
}

# --- floors preflight (5.3, decision #3579) ---------------------------------

function Get-WindowsMajorVersion {
    if ($env:DEMIURGOS_FAKE_WINDOWS_VERSION) {
        return [int](($env:DEMIURGOS_FAKE_WINDOWS_VERSION -split "\.")[0])
    }
    $os = Get-ItemProperty -Path "HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion" -Name "CurrentMajorVersionNumber" -ErrorAction SilentlyContinue
    if ($os -and $os.CurrentMajorVersionNumber) {
        return [int]$os.CurrentMajorVersionNumber
    }
    return [int][System.Environment]::OSVersion.Version.Major
}

function Get-LongPathsEnabled {
    if ($env:DEMIURGOS_FAKE_LONGPATHS) {
        return ($env:DEMIURGOS_FAKE_LONGPATHS -eq "1")
    }
    $fs = Get-ItemProperty -Path "HKLM:\SYSTEM\CurrentControlSet\Control\FileSystem" -Name "LongPathsEnabled" -ErrorAction SilentlyContinue
    if ($fs -and $null -ne $fs.LongPathsEnabled) {
        return ($fs.LongPathsEnabled -eq 1)
    }
    return $false
}

# --- long paths (one-time Windows setting) ----------------------------------
# Windows 10/11 ships LongPathsEnabled=0. Demiurgos needs long paths (deep
# venv/tool trees and author files). The installer NEVER installs or runs
# elevated: it asks Windows for ONE administrator consent whose only action is
# writing this single registry value to 1; the install keeps running in the
# original non-elevated process. Declining it fails fast before any write.
function Request-LongPathsElevation {
    $ps = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
    if (-not (Test-Path -LiteralPath $ps -PathType Leaf)) {
        $ps = "powershell.exe"
    }
    $cmd = "Set-ItemProperty -Path 'HKLM:\SYSTEM\CurrentControlSet\Control\FileSystem' -Name 'LongPathsEnabled' -Value 1 -Type DWord -ErrorAction Stop"
    $argLine = "-NoProfile -NonInteractive -WindowStyle Hidden -Command `"$cmd`""
    try {
        $proc = Start-Process -FilePath $ps -ArgumentList $argLine -Verb RunAs -Wait -PassThru -ErrorAction Stop
        return ($proc.ExitCode -eq 0)
    } catch {
        return $false
    }
}

function Enable-LongPathsIfNeeded {
    if (Get-LongPathsEnabled) { return $true }
    # Test seam: a faked disabled value never touches the real registry.
    if ($env:DEMIURGOS_FAKE_LONGPATHS) { return $false }
    # 1) Direct write: succeeds when this session is already elevated.
    try {
        Set-ItemProperty -Path "HKLM:\SYSTEM\CurrentControlSet\Control\FileSystem" -Name "LongPathsEnabled" -Value 1 -Type DWord -ErrorAction Stop
        if (Get-LongPathsEnabled) { return $true }
    } catch { }
    # 2) One bounded administrator consent (UAC): registry write only.
    Write-Host "install-demiurgos: Windows long paths are disabled (the Windows default). Asking for administrator permission once to enable them; the installation itself stays per-user."
    if (Request-LongPathsElevation) {
        if (Get-LongPathsEnabled) { return $true }
    }
    return $false
}

function Invoke-FloorsCheck {
    # Decision #3579: Windows 10/11 x86_64 ONLY.
    if ($fakeOs -and $fakeOs -ne "Windows") {
        Fail "unsupported OS: $fakeOs (this core covers Windows; Linux/macOS is the POSIX core)"
    }
    Get-UvArch | Out-Null   # fails fast on ARM/32-bit with the manual alternative
    $major = Get-WindowsMajorVersion
    if ($major -lt $windowsMinMajor) {
        Fail "Windows 10 or newer is required (found $major); upgrade Windows and re-run - or use the manual install alternative from the installation guide"
    }
    if (-not (Enable-LongPathsIfNeeded)) {
        Fail "Windows long paths (LongPathsEnabled) are disabled and could not be enabled automatically (administrator permission was declined or unavailable). Run this in an elevated PowerShell and re-run the installer: Set-ItemProperty -Path 'HKLM:\SYSTEM\CurrentControlSet\Control\FileSystem' -Name LongPathsEnabled -Value 1 -Type DWord"
    }
    $driveLetter = $installRoot.Substring(0, 1).ToUpper()
    $drive = Get-PSDrive -Name $driveLetter -ErrorAction SilentlyContinue
    if (-not $drive -or $drive.Free -lt $minFreeBytes) {
        Fail "at least 2 GiB of free disk space is required at $installRoot (found $($drive.Free)); free space and re-run"
    }
}

# --- download helpers (https + file:// test seam) ---------------------------

function Invoke-Download([string]$url, [string]$dest) {
    if ($url -like "file://*") {
        Copy-Item -LiteralPath $url.Substring(7) -Destination $dest -Force
    } elseif ($url -like "https://*") {
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        Invoke-WebRequest -Uri $url -OutFile $dest -UseBasicParsing
    } else {
        Fail "unsupported URL scheme in $url (use https:// or file://)"
    }
}

function Get-DownloadStdout([string]$url) {
    if ($url -like "file://*") {
        return Get-Content -LiteralPath $url.Substring(7) -Raw
    } elseif ($url -like "https://*") {
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        return (Invoke-WebRequest -Uri $url -UseBasicParsing).Content
    } else {
        Fail "unsupported URL scheme in $url (use https:// or file://)"
    }
}

function Get-PayloadName([string]$file, [string]$version) {
    $json = Get-Content -LiteralPath $file -Raw | ConvertFrom-Json
    if ($json.artifacts -and $json.artifacts.windows) {
        return [string]$json.artifacts.windows
    }
    return "demiurgos-app-$version.zip"
}

function Get-ShaFor([string]$sumsFile, [string]$name) {
    foreach ($line in Get-Content -LiteralPath $sumsFile) {
        $parts = $line.Trim() -split "\s+"
        if ($parts.Count -ge 2 -and $parts[1] -eq $name) { return $parts[0] }
    }
    return $null
}

# --- version resolve + release download (5.3) -------------------------------

function Resolve-Version {
    if ($script:version -eq "latest") {
        $resolved = $null
        try { $resolved = (Get-DownloadStdout "$urlBase/latest").Trim() } catch { $resolved = $null }
        if (-not $resolved) {
            # A channel with no stable release yet (beta-first): resolve the
            # beta pointer explicitly and SAY SO, instead of failing a default
            # install against a pointer that does not exist.
            try { $resolved = (Get-DownloadStdout "$urlBase/latest-beta").Trim() } catch { $resolved = $null }
            if ($resolved) {
                Write-Host "install-demiurgos: note: no stable pointer yet; installing from the beta pointer $resolved"
            }
        }
        $script:version = $resolved
    }
    if (-not $script:version) {
        Fail "could not resolve a version from $urlBase/latest (and no latest-beta fallback); set DEMIURGOS_VERSION explicitly and re-run"
    }
    Write-Host "install-demiurgos: resolved version $script:version"
}

function Invoke-FetchAndVerifyPayload {
    $workdir = Join-Path $stagingRoot ".work-$version-$([guid]::NewGuid().ToString('N').Substring(0, 8))"
    $workDirs.Add($workdir)
    New-Item -ItemType Directory -Force -Path $workdir | Out-Null
    Invoke-Download "$urlBase/SHA256SUMS" (Join-Path $workdir "SHA256SUMS")
    # Signature file is downloaded when present; verification is S5b's gate.
    try { Invoke-Download "$urlBase/SHA256SUMS.minisig" (Join-Path $workdir "SHA256SUMS.minisig") } catch { }

    # S5b (task 8.4): the manifest signature MUST be verified BEFORE any
    # checksum is trusted - the exact ordering of the POSIX core. Fail-closed:
    # a missing or invalid signature aborts the install, because a same-channel
    # unsigned manifest is tamper-together.
    if (-not (Test-Minisig -SumsFile (Join-Path $workdir "SHA256SUMS") -SignatureFile (Join-Path $workdir "SHA256SUMS.minisig"))) {
        Fail "signed-manifest verification failed; the channel manifest is tampered or unsigned - fix the channel and re-run"
    }
    $script:sumsFile = Join-Path $workdir "SHA256SUMS"

    # Platform-correct payload: the channel publishes one archive per package
    # cell; Windows is windows-amd64. Older channels (and the hermetic fixtures)
    # publish a single flat name, so fall back to version.json's `windows`
    # pointer and then to the legacy flat name.
    $payloadName = "demiurgos-app-$version-windows-amd64.zip"
    $expected = Get-ShaFor $script:sumsFile $payloadName
    if (-not $expected) {
        Invoke-Download "$urlBase/version.json" (Join-Path $workdir "version.json")
        $payloadName = Get-PayloadName (Join-Path $workdir "version.json") $version
        $expected = Get-ShaFor $script:sumsFile $payloadName
    }
    if (-not $expected) {
        Fail "no checksum entry for an installable payload in SHA256SUMS; fix the channel and re-run"
    }
    $script:payloadFile = Join-Path $workdir $payloadName
    Invoke-Download "$urlBase/$payloadName" $payloadFile
    if (-not (Verify-Sha256 -FilePath $payloadFile -Expected $expected)) {
        Fail "checksum mismatch for $payloadName; the download is corrupt or tampered - fix the channel and re-run"
    }
}

# --- product-owned Hermes runtime (S5/S7, hermes-core-runtime T4) ----------
# Mirrors the POSIX core: download scripts/provision-hermes.ps1 from the SAME
# signed channel manifest, verify it, then execute it. A missing script or
# checksum entry is a channel defect, so the install fails closed.

function Get-ChannelManifest {
    if ($script:sumsFile -and (Test-Path -LiteralPath $script:sumsFile)) { return }
    New-Item -ItemType Directory -Force -Path $stagingRoot | Out-Null
    $workdir = Join-Path $stagingRoot ".work-manifest-$([guid]::NewGuid().ToString('N').Substring(0, 8))"
    $workDirs.Add($workdir)
    New-Item -ItemType Directory -Force -Path $workdir | Out-Null
    $sums = Join-Path $workdir "SHA256SUMS"
    Invoke-Download "$urlBase/SHA256SUMS" $sums
    try { Invoke-Download "$urlBase/SHA256SUMS.minisig" (Join-Path $workdir "SHA256SUMS.minisig") } catch { }
    if (-not (Test-Minisig -SumsFile $sums -SignatureFile (Join-Path $workdir "SHA256SUMS.minisig"))) {
        Fail "signed-manifest verification failed; the channel manifest is tampered or unsigned - fix the channel and re-run"
    }
    $script:sumsFile = $sums
}

function Invoke-HermesProvision {
    if ($env:DEMIURGOS_HERMES_SKIP -eq "1") {
        Write-Host "install-demiurgos: Hermes runtime provisioning skipped (DEMIURGOS_HERMES_SKIP=1)"
        return
    }
    Get-ChannelManifest
    New-Item -ItemType Directory -Force -Path $stagingRoot | Out-Null
    $workdir = Join-Path $stagingRoot ".work-provision-$([guid]::NewGuid().ToString('N').Substring(0, 8))"
    $workDirs.Add($workdir)
    New-Item -ItemType Directory -Force -Path $workdir | Out-Null
    $script = Join-Path $workdir "provision-hermes.ps1"
    Invoke-Download "$urlBase/scripts/provision-hermes.ps1" $script
    $expected = Get-ShaFor $script:sumsFile "scripts/provision-hermes.ps1"
    if (-not $expected) {
        Fail "SHA256SUMS has no entry for scripts/provision-hermes.ps1; fix the channel and re-run"
    }
    if (-not (Verify-Sha256 -FilePath $script -Expected $expected)) {
        Fail "checksum mismatch for scripts/provision-hermes.ps1; the download is corrupt or tampered - fix the channel and re-run"
    }
    # The provisioner reads the runtime archive checksum from the channel
    # manifest this core already verified (signed), so pass both the base URL
    # and the verified manifest path.
    $env:DEMIURGOS_URL_BASE = $urlBase
    $env:DEMIURGOS_SUMS_FILE = $script:sumsFile
    & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $script -InstallRoot $installRoot
    if ($LASTEXITCODE -ne 0) {
        Fail "Hermes runtime provisioning failed; the assistant is required by default - see the error above and re-run"
    }
}

# --- assistant world-reading wiring (contract) -------------------------------
# docs/architecture/ASSISTANT_WORLD_READING.md: the assistant reads the author's
# world through the demiurgos-graph MCP server. Windows parity with the POSIX
# core: register it after the runtime and the staged venv exist, idempotently
# and correctively. Best-effort by design: a failure warns loudly and never
# aborts an otherwise valid install.
function Invoke-GraphMcpProvision {
    $hermesHome = if ($env:DEMIURGOS_HERMES_HOME) {
        $env:DEMIURGOS_HERMES_HOME
    } else {
        Join-Path $installRoot "hermes"
    }
    $python = Join-Path $installRoot "current\.venv\Scripts\python.exe"
    $wiki = Join-Path $installRoot "current\src\tools\demiurgos-suite\wiki"
    $config = Join-Path $hermesHome "config.yaml"

    # Skipped assistant runtime (DEMIURGOS_HERMES_SKIP=1) or no profile yet:
    # never create a config.yaml the runtime provisioner is supposed to seed.
    if (-not (Test-Path -LiteralPath $hermesHome -PathType Container)) {
        if ($env:DEMIURGOS_HERMES_SKIP -ne "1") {
            Write-Host "install-demiurgos: WARNING: no assistant profile at $hermesHome; the graph is not wired and the assistant will NOT read the world"
        }
        return
    }

    if (-not (Test-Path -LiteralPath $python -PathType Leaf) -or
        -not (Test-Path -LiteralPath (Join-Path $wiki "hermes_profile_config.py") -PathType Leaf)) {
        Write-Host "install-demiurgos: cannot wire the assistant graph (python or merge module missing); the assistant will NOT read the world"
        return
    }

    $program = @'
import sys
from pathlib import Path

# Registers mcp_servers.demiurgos-graph -> mcp_launcher.py, which resolves the
# data root and the world at runtime. Never a hardcoded --mundos-path.
sys.path.insert(0, sys.argv[1])
from hermes_profile_config import (
    merge_disabled_toolsets,
    merge_graph_mcp_server,
    merge_platform_gateway_restart_notification,
    merge_platform_tool_allowlist,
    merge_plugins_enabled,
    remove_engram_mcp_server,
)

config = Path(sys.argv[2])
merge_graph_mcp_server(config)
# Launcher restarts are routine: keep Hermes' shutdown/online pings out of
# the author's messaging bot (telegram) instead of pinging on every stop.
merge_platform_gateway_restart_notification(config, "telegram", enabled=False)
# Ideas capture: the gateway only loads project plugins opted in here.
merge_plugins_enabled(config, "demiurgos-idea-capture")
# Research-only assistant (Phase 3 T3.2): the installer declines the Chromium
# and cua-driver packages, so their toolsets must never be offered.
merge_disabled_toolsets(config)
# Default-deny tool surface per platform: the assistant keeps only web and
# clarify as built-in toolsets (skills is runtime-gated; product MCP/plugin
# tools come from Hermes).
merge_platform_tool_allowlist(config)
# The product keeps its own assistant memory; drop the legacy Engram server
# from profiles written by older installers (idempotent, preserves siblings).
remove_engram_mcp_server(config)
'@
    try {
        $program | & $python - $wiki $config
        if ($LASTEXITCODE -ne 0) { throw "python exit $LASTEXITCODE" }
        Write-Host "install-demiurgos: assistant graph wired at $config"
    } catch {
        Write-Host "install-demiurgos: WARNING: the assistant graph could not be wired; it will NOT read the world - see docs/architecture/ASSISTANT_WORLD_READING.md"
    }
}

# --- uv provisioning (5.3) ---------------------------------------------------

function Import-UvChecksums {
    # Load the channel's uv checksum table into UV_SHA_* environment variables.
    # The publish job derives uv-shas.env from the exact archives it ships and
    # lists it in the signed SHA256SUMS, so the table is verified before any
    # value is trusted. Only whitelisted keys with a 64-hex value are accepted:
    # the file is data, never code. DEMIURGOS_UV_SHA256 stays the single-target
    # test seam and wins outright.
    if ($env:DEMIURGOS_UV_SHA256) { return }
    Get-ChannelManifest
    $workdir = Join-Path $stagingRoot ".work-uvshas-$([guid]::NewGuid().ToString('N').Substring(0, 8))"
    $workDirs.Add($workdir)
    New-Item -ItemType Directory -Force -Path $workdir | Out-Null
    $file = Join-Path $workdir "uv-shas.env"
    Invoke-Download "$urlBase/uv-shas.env" $file
    $expected = Get-ShaFor $script:sumsFile "uv-shas.env"
    if (-not $expected) {
        Fail "SHA256SUMS has no entry for uv-shas.env; fix the channel and re-run"
    }
    if (-not (Verify-Sha256 -FilePath $file -Expected $expected)) {
        Fail "checksum mismatch for uv-shas.env; the download is corrupt or tampered - fix the channel and re-run"
    }
    $allowed = @(
        "UV_SHA_X86_64_LINUX_GNU", "UV_SHA_AARCH64_LINUX_GNU",
        "UV_SHA_X86_64_LINUX_MUSL", "UV_SHA_AARCH64_LINUX_MUSL",
        "UV_SHA_X86_64_DARWIN", "UV_SHA_AARCH64_DARWIN",
        "UV_SHA_X86_64_WINDOWS_MSVC"
    )
    foreach ($raw in Get-Content -LiteralPath $file) {
        $line = "$raw".Trim()
        if (-not $line -or $line.StartsWith("#")) { continue }
        $parts = $line -split "=", 2
        if ($parts.Count -ne 2) { continue }
        $key = $parts[0].Trim()
        $value = $parts[1].Trim()
        if ($allowed -notcontains $key) { continue }
        if ($value -notmatch '^[0-9a-fA-F]{64}$') {
            Fail "uv-shas.env has a malformed sha256 for $key; fix the channel and re-run"
        }
        Set-Item -Path "env:$key" -Value $value.ToLowerInvariant()
    }
}

function Get-UvExpectedSha256 {
    if ($env:DEMIURGOS_UV_SHA256) { return $env:DEMIURGOS_UV_SHA256 }
    # Filled by Import-UvChecksums from the channel's signed uv-shas.env. An
    # empty table with no override -> refuse to install an unverified toolchain.
    $t = Get-UvTarget
    switch ($t) {
        "x86_64-pc-windows-msvc" { return $env:UV_SHA_X86_64_WINDOWS_MSVC }
        default { Fail "unsupported uv target: $t" }
    }
}

function Invoke-ProvisionUv {
    $target = Get-UvTarget
    Import-UvChecksums
    $expected = Get-UvExpectedSha256
    if (-not $expected) {
        Fail "no uv checksum available for $target; the channel's uv-shas.env has no entry for it - fix the channel and re-run"
    }
    $url = "$urlBase/uv/uv-$target-$uvVersion.zip"
    $workdir = Join-Path $stagingRoot ".uv-$version-$([guid]::NewGuid().ToString('N').Substring(0, 8))"
    $workDirs.Add($workdir)
    New-Item -ItemType Directory -Force -Path $workdir | Out-Null
    $archive = Join-Path $workdir "uv.zip"
    Invoke-Download $url $archive
    if (-not (Verify-Sha256 -FilePath $archive -Expected $expected)) {
        Fail "checksum mismatch for the uv archive $url; refusing to install an unverified toolchain - fix the channel and re-run"
    }
    Expand-Archive -LiteralPath $archive -DestinationPath $workdir -Force
    $uvFile = Get-ChildItem -Path $workdir -Recurse -File -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -in @("uv.exe", "uv.ps1") } | Select-Object -First 1
    if (-not $uvFile) {
        Fail "the uv archive contains no uv binary; fix the channel and re-run"
    }
    New-Item -ItemType Directory -Force -Path (Join-Path $installRoot "bin") | Out-Null
    # Nested Join-Path: PS 5.1 accepts only -Path/-ChildPath (a third positional
    # child path is PS 6+ / -AdditionalChildPath) and would fail binding with
    # "A positional parameter cannot be found that accepts argument 'uv.ps1'".
    $script:uvBin = Join-Path (Join-Path $installRoot "bin") $uvFile.Name
    Copy-Item -LiteralPath $uvFile.FullName -Destination $script:uvBin -Force
    Write-Host "install-demiurgos: uv $uvVersion installed at $script:uvBin"
}

# --- stage, venv, install (5.3) ----------------------------------------------

function Find-ReqFile([string]$name) {
    foreach ($cand in @(
        (Join-Path $script:stageDir $name),
        (Join-Path $script:stageDir "src\tools\demiurgos-suite\$name")
    )) {
        if (Test-Path -LiteralPath $cand -PathType Leaf) { return $cand }
    }
    return $null
}

function Invoke-StageAndInstall {
    $script:stageDir = Join-Path $stagingRoot "$version-$([guid]::NewGuid().ToString('N').Substring(0, 8))"
    $workDirs.Add($script:stageDir)
    New-Item -ItemType Directory -Force -Path $script:stageDir | Out-Null
    try {
        Expand-Archive -LiteralPath $payloadFile -DestinationPath $script:stageDir -Force
    } catch {
        Fail "cannot extract the payload; it may be corrupt - re-run"
    }

    $env:UV_PYTHON_INSTALL_DIR = $uvPythonInstallDir
    & $script:uvBin python install 3.12
    if ($LASTEXITCODE -ne 0) {
        Fail "uv python install failed (uv unreachable or broken); no runnable state was left - re-run"
    }
    & $script:uvBin venv --python 3.12 (Join-Path $script:stageDir ".venv")
    if ($LASTEXITCODE -ne 0) {
        Fail "uv venv creation failed; no runnable state was left - re-run"
    }

    $venvPython = Join-Path $script:stageDir ".venv\Scripts\python.exe"
    $req = Find-ReqFile "requirements.lock"
    if (-not $req) { $req = Find-ReqFile "requirements.txt" }
    if (-not $req) {
        Fail "no hash-locked requirements file (requirements.lock) in the payload; refusing a non-locked install - fix the channel and re-run"
    }

    & $script:uvBin pip install --python $venvPython --require-hashes --only-binary=:all: -r $req
    if ($LASTEXITCODE -ne 0) {
        Fail "the mandatory wheel-only install failed; aborting with no runnable half-install - see the error above and re-run"
    }

    $opt = Find-ReqFile "requirements-optional.txt"
    if ($opt) {
        & $script:uvBin pip install --python $venvPython --only-binary=:all: -r $opt
        if ($LASTEXITCODE -ne 0) {
            Warn "optional extras failed to install; the app runs with degraded optional features (document conversion / live watching unavailable)"
        }
    } else {
        Warn "no requirements-optional.txt in the payload; optional extras are skipped"
    }
}

function Invoke-CommitStaging {
    $target = Join-Path $installRoot "app\$version"
    New-Item -ItemType Directory -Force -Path (Join-Path $installRoot "app") | Out-Null
    if (Test-Path -LiteralPath $target) {
        Remove-Item -LiteralPath $target -Recurse -Force
    }
    # Same-FS rename (staging lives under <install_root>\.staging).
    Move-Item -LiteralPath $stageDir -Destination $target
    $script:stageDir = $null
    # Flip `current` as a JUNCTION (S0-C: junction, not symlink). Deleting a
    # junction removes the link only, never the target app/<version>.
    $current = Join-Path $installRoot "current"
    $currentItem = Get-Item -LiteralPath $current -Force -ErrorAction SilentlyContinue
    if ($currentItem) {
        if ($currentItem.LinkType) {
            $currentItem.Delete()
        } else {
            Fail "current exists and is not a junction (expected a junction created by this installer); remove or repair it, then re-run"
        }
    }
    New-Item -ItemType Junction -Path $current -Target $target | Out-Null
    Write-Host "install-demiurgos: installed $version at $installRoot\current"
}

function Write-ChannelConfig {
    # Persist the channel base URL this install validated (https:// or
    # file:// - `Invoke-Download` fails on any other scheme) so the runtime
    # updater resolves it WITHOUT the env override (design S2-b). Written next
    # to Invoke-CommitStaging because it records the channel this install
    # trusts. Backslashes (file://C:\...) are JSON-escaped like the data-root
    # record; UTF-8 without BOM.
    $escapedBase = $urlBase.Replace("\", "\\")
    $record = @"
{
  "schema_version": 1,
  "url_base": "$escapedBase"
}
"@
    [System.IO.File]::WriteAllText(
        (Join-Path $installRoot "channel.json"), $record,
        (New-Object System.Text.UTF8Encoding($false))
    )
    Write-Host "install-demiurgos: persisted channel config at $installRoot\channel.json"
}

# --- data-root bootstrap-once + .env seed (5.3, S0-A) ------------------------

function Invoke-SeedEnvFile {
    $script:envFile = Join-Path $script:dataRoot ".env"
    if (-not (Test-Path -LiteralPath $envFile -PathType Leaf)) {
        $locale = if ($env:DEMIURGOS_LANGUAGE) { $env:DEMIURGOS_LANGUAGE } else { "es" }
        $lines = @("DEMIURGOS_AUTH_MODE=local-dev", "DEMIURGOS_LANGUAGE=$locale")
        # A released install must know where a report goes, or no report can
        # reach the triage group (S18). Overridable for a private relay.
        $relayUrl = if ($env:DEMIURGOS_BUGREPORT_RELAY_URL) {
            $env:DEMIURGOS_BUGREPORT_RELAY_URL
        } else {
            "https://demiurgos-bugreport-relay.demiurgos.workers.dev"
        }
        $botUsername = if ($env:DEMIURGOS_BUGREPORT_BOT_USERNAME) {
            $env:DEMIURGOS_BUGREPORT_BOT_USERNAME
        } else {
            "ReportesDemiurgosBot"
        }
        $lines += "DEMIURGOS_BUGREPORT_RELAY_URL=$relayUrl"
        $lines += "DEMIURGOS_BUGREPORT_BOT_USERNAME=$botUsername"
        if ($env:DEMIURGOS_WORLD) { $lines += "DEMIURGOS_WORLD=$($env:DEMIURGOS_WORLD)" }
        Set-Content -LiteralPath $envFile -Value $lines -Encoding ASCII
        Write-Host "install-demiurgos: seeded $envFile (DEMIURGOS_AUTH_MODE=local-dev)"
    }
}

function Get-DocumentsDir {
    # Default content root (step 3): the OS documents folder, never a literal
    # $env:USERPROFILE\Documents. The shell API follows a redirection (OneDrive
    # Known Folder Move) and the user's localized folder name. Pure .NET, no
    # extra module.
    $path = [Environment]::GetFolderPath('MyDocuments')
    if ([string]::IsNullOrWhiteSpace($path)) {
        $path = Join-Path $env:USERPROFILE 'Documents'
    }
    return $path
}

function New-ContentDirs {
    New-Item -ItemType Directory -Force -Path $configDir, $script:dataRoot,
        (Join-Path $script:dataRoot "mundos"), (Join-Path $script:dataRoot "ideas"),
        (Join-Path $script:dataRoot "data"), (Join-Path $script:dataRoot "config") | Out-Null
}

function Invoke-SeedMethodologyPayload {
    # The payload ships the authoritative foundational seeds, and the app reads
    # them from the DATA root while only upgrading an existing copy forward
    # (methodology_seed.reconcile_seed_root). Bootstrapping a missing copy is
    # the installer's job: copy it once and never overwrite an existing tree.
    $src = Join-Path $installRoot "current\data\methodology\seeds"
    $dest = Join-Path $script:dataRoot "data\methodology\seeds"

    if (Test-Path -LiteralPath $dest) {
        Write-Host "install-demiurgos: preserving the existing methodology seeds at $dest"
        return
    }
    if (-not (Test-Path -LiteralPath $src -PathType Container)) {
        Warn "no methodology seeds in the installed payload ($src); the foundational methods stay unavailable"
        return
    }

    $tmp = "$dest.tmp.$PID"
    if (Test-Path -LiteralPath $tmp) {
        Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue
    }
    try {
        # -ErrorAction Stop is MANDATORY here: these cmdlets emit non-terminating
        # errors by default, so a failed copy would otherwise fall through to
        # the success line and move a partial tree into the bootstrap-once slot.
        New-Item -ItemType Directory -Force -Path $tmp -ErrorAction Stop | Out-Null
        Copy-Item -Path (Join-Path $src '*') -Destination $tmp -Recurse -Force -ErrorAction Stop
        # A concurrent installer may have created the tree while we copied:
        # keep the first copy (bootstrap-once) instead of nesting it.
        if (Test-Path -LiteralPath $dest) {
            Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue
            Write-Host "install-demiurgos: preserving the existing methodology seeds at $dest"
            return
        }
        Move-Item -LiteralPath $tmp -Destination $dest -ErrorAction Stop
        # Prove the move actually happened before claiming success.
        if (-not (Test-Path -LiteralPath $dest -PathType Container)) {
            throw "the methodology seed tree is missing after Move-Item"
        }
        Write-Host "install-demiurgos: bootstrapped the methodology seeds at $dest"
    } catch {
        if (Test-Path -LiteralPath $tmp) {
            Remove-Item -LiteralPath $tmp -Recurse -Force -ErrorAction SilentlyContinue
        }
        Warn "could not bootstrap the methodology seeds at $dest; the foundational methods stay unavailable"
    }
}

function Write-PointerRecord {
    # Byte-compatible with data_root.py write_pointer (schema_version 1,
    # json.dumps indent 2, trailing newline) so read_pointer reads it back.
    # UTF-8 without BOM: a Windows username may contain non-ASCII characters.
    New-Item -ItemType Directory -Force -Path $configDir | Out-Null
    $escaped = $script:dataRoot.Replace("\", "\\")
    $stamp = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")
    $record = @"
{
  "schema_version": 1,
  "data_root": "$escaped",
  "updated_at": "$stamp"
}
"@
    [System.IO.File]::WriteAllText(
        $pointerFile, $record,
        (New-Object System.Text.UTF8Encoding($false))
    )
}

function Get-PointerValue {
    if (-not (Test-Path -LiteralPath $pointerFile -PathType Leaf)) { return "" }
    try {
        $record = Get-Content -LiteralPath $pointerFile -Raw | ConvertFrom-Json
        if ($record.data_root) { return [string]$record.data_root }
        return ""
    } catch {
        Fail "data-root pointer $pointerFile is unreadable (expected a JSON data-root record); fix or delete it and re-run"
    }
}

function Invoke-DataRootBootstrap {
    # 1. Explicit install-time choice: it persists.
    if ($dataRootChoice) {
        $script:dataRoot = $dataRootChoice
        New-ContentDirs
        $previous = Get-PointerValue
        if ($previous -and $previous -ne $script:dataRoot) {
            Write-Host "install-demiurgos: reorienting the data root on explicit request: $previous -> $script:dataRoot"
        }
        Write-PointerRecord
        Write-Host "install-demiurgos: the author content lives in $script:dataRoot"
        Write-Host "install-demiurgos: recorded in $pointerFile; change it with -DataRoot or from the app"
        Invoke-SeedEnvFile
        Invoke-SeedMethodologyPayload
        return
    }
    # 2. Environment override for this install only: never touches the pointer.
    if ($env:DEMIURGOS_DATA_ROOT) {
        $script:dataRoot = $env:DEMIURGOS_DATA_ROOT
        New-ContentDirs
        Write-Host "install-demiurgos: using DEMIURGOS_DATA_ROOT=$script:dataRoot (override; the choice is NOT recorded)"
        Write-Host "install-demiurgos: pass -DataRoot to record $script:dataRoot for every later start"
        Invoke-SeedEnvFile
        Invoke-SeedMethodologyPayload
        return
    }
    # 3. An existing pointer is preserved byte-for-byte.
    $pointed = Get-PointerValue
    if ($pointed) {
        $script:dataRoot = $pointed
        Write-Host "install-demiurgos: preserving existing data-root pointer -> $script:dataRoot"
        Invoke-SeedMethodologyPayload
        return
    }
    # 4. Bootstrap-once the default <documents>\Demiurgos.
    $script:dataRoot = Join-Path (Get-DocumentsDir) "Demiurgos"
    New-ContentDirs
    Write-PointerRecord
    Write-Host "install-demiurgos: the author content lives in $script:dataRoot"
    Write-Host "install-demiurgos: change it with -DataRoot or from the app"
    Invoke-SeedEnvFile
    Invoke-SeedMethodologyPayload
}

function Get-PointerValueBestEffort {
    # A hand-damaged pointer must never fail the same-version re-run, so this
    # reader never calls Fail (unlike Get-PointerValue).
    if (-not (Test-Path -LiteralPath $pointerFile -PathType Leaf)) { return "" }
    try {
        $record = Get-Content -LiteralPath $pointerFile -Raw -ErrorAction Stop | ConvertFrom-Json
        if ($record.data_root) { return [string]$record.data_root }
    } catch {
        # Best-effort repair: an unreadable pointer leaves the re-run as-is.
    }
    return ""
}

function Invoke-DataRootRepair {
    # Same-version re-run repair with its documented contract intact: exit 0,
    # "nothing to do". Never guess a root, never create one the user did not
    # choose, and never abort the re-run on a repair failure.
    $pointed = Get-PointerValueBestEffort
    if (-not $pointed) {
        if (-not $env:DEMIURGOS_DATA_ROOT) { return }
        $script:dataRoot = $env:DEMIURGOS_DATA_ROOT
    } else {
        $script:dataRoot = $pointed
    }
    Invoke-SeedMethodologyPayload
}

function Remove-OldVersions {
    # Keep the running version and the exact version the launcher would roll
    # back to (newest OTHER app\<version> with the launcher and the layout venv);
    # remove the rest. Every version tree carries its own ~323 MB venv, so a
    # channel that never prunes grows without bound. Best-effort: cleanup must
    # never fail an otherwise valid install, and an unknown `current` prunes
    # nothing.
    $appDir = Join-Path $installRoot "app"
    if (-not (Test-Path -LiteralPath $appDir -PathType Container)) { return }
    $currentItem = Get-Item -LiteralPath (Join-Path $installRoot "current") -Force -ErrorAction SilentlyContinue
    if (-not $currentItem -or -not $currentItem.LinkType -or -not $currentItem.Target) {
        Warn "cannot determine the current version; skipping old-version cleanup"
        return
    }
    $currentName = [string](Split-Path -Leaf $currentItem.Target)
    if (-not $currentName -or
        -not (Test-Path -LiteralPath (Join-Path $appDir $currentName) -PathType Container)) {
        Warn "current points to a missing app tree ($currentName); skipping old-version cleanup"
        return
    }
    $candidates = @(Get-ChildItem -LiteralPath $appDir -Directory -ErrorAction SilentlyContinue)
    $previous = $candidates | Where-Object {
        $_.Name -ne $currentName -and
        (Test-Path -LiteralPath (Join-Path $_.FullName "scripts\start-demiurgos.ps1") -PathType Leaf) -and
        (Test-Path -LiteralPath (Join-Path $_.FullName ".venv") -PathType Container)
    } | Sort-Object LastWriteTime -Descending | Select-Object -First 1

    foreach ($dir in $candidates) {
        if ($dir.Name -eq $currentName) { continue }
        if ($previous -and $dir.FullName -eq $previous.FullName) { continue }
        if ($dir.Name -notmatch '^\d+\.\d+\.\d+([-+].*)?$') { continue }
        try {
            Remove-Item -LiteralPath $dir.FullName -Recurse -Force -ErrorAction Stop
            Write-Host "install-demiurgos: removed obsolete version $($dir.Name)"
        } catch {
            Warn "could not remove obsolete version $($dir.FullName): $($_.Exception.Message)"
        }
    }
}

# --- Windows Start Menu entry ----------------------------------------------
# Parity with the Linux desktop integration: BOTH entries (applications menu
# and the visible Desktop icon) are written by the installer, so a fresh device
# is enterable without a second command (owner rule, 2026-12-10). Never fatal.
#
# The helper is read from the installed app, not from wherever this installer
# happens to sit, and it is dot-sourced only here: an older payload without
# scripts\lib\desktop-shortcut.ps1 degrades to a warning.
function Install-DesktopEntries {
    $appRoot = Join-Path $installRoot "current"
    $lib = Join-Path $appRoot "scripts\lib\desktop-shortcut.ps1"
    if (-not (Test-Path -LiteralPath $lib -PathType Leaf)) {
        Warn "no scripts\lib\desktop-shortcut.ps1 in the payload; the Start Menu and Desktop shortcuts are skipped"
        return
    }
    try {
        . $lib
        $written = Install-DemiurgosShortcuts -AppRoot $appRoot -Desktop
        foreach ($entry in $written) {
            Write-Host "install-demiurgos: shortcut at $entry"
        }
    } catch {
        Warn "could not write the shortcuts: $($_.Exception.Message)"
    }
}

# --- Add/Remove Programs entry (Win32 uninstall registration) --------------
# A real uninstaller: Settings -> Apps lists Demiurgos with its version and
# icon, and its Uninstall button runs the launcher's uninstall action. HKCU,
# so it needs no elevation (parity with the per-user install).
function Register-UninstallEntry {
    $key = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\Demiurgos"
    try {
        New-Item -Path $key -Force | Out-Null
        $ps = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
        $launcher = Join-Path $installRoot "current\scripts\start-demiurgos.ps1"
        $icon = Join-Path $installRoot "current\docs\Logos-Demiurgos\dorado\03_ico_dorado\demiurgos.ico"
        $uninstall = "`"$ps`" -NoProfile -ExecutionPolicy Bypass -File `"$launcher`" uninstall"
        New-ItemProperty -Path $key -Name DisplayName -Value "Demiurgos" -PropertyType String -Force | Out-Null
        New-ItemProperty -Path $key -Name DisplayVersion -Value $version -PropertyType String -Force | Out-Null
        New-ItemProperty -Path $key -Name Publisher -Value "Demiurgos" -PropertyType String -Force | Out-Null
        New-ItemProperty -Path $key -Name InstallLocation -Value $installRoot -PropertyType String -Force | Out-Null
        New-ItemProperty -Path $key -Name UninstallString -Value $uninstall -PropertyType String -Force | Out-Null
        New-ItemProperty -Path $key -Name QuietUninstallString -Value ($uninstall + " -Yes") -PropertyType String -Force | Out-Null
        New-ItemProperty -Path $key -Name NoModify -Value 1 -PropertyType DWord -Force | Out-Null
        New-ItemProperty -Path $key -Name NoRepair -Value 1 -PropertyType DWord -Force | Out-Null
        if (Test-Path -LiteralPath $icon -PathType Leaf) {
            New-ItemProperty -Path $key -Name DisplayIcon -Value $icon -PropertyType String -Force | Out-Null
        }
        Write-Host "install-demiurgos: Add/Remove Programs entry registered (Demiurgos $version)"
    } catch {
        Warn "could not register the Add/Remove Programs entry: $($_.Exception.Message)"
    }
}

# A stack that dies while the user is away (suspend, crash) must come back
# without them. A 5-minute idempotent `start` covers logon and resume, needs no
# resident process, and needs no admin: the task runs as the current user.
#
# The action goes through the same wscript shim as the shortcut. Launching
# powershell.exe directly flashed a console window every 5 minutes, which the
# owner reported immediately; wscript is a GUI host, so there is no window.
function Install-AutoStartTask {
    $shim = Join-Path $installRoot "current\scripts\lib\demiurgos-launch.vbs"
    $wscript = Join-Path $env:SystemRoot "System32\wscript.exe"
    $action = $null
    if ((Test-Path -LiteralPath $shim -PathType Leaf) -and (Test-Path -LiteralPath $wscript -PathType Leaf)) {
        $action = "`"$wscript`" `"$shim`" headless"
    } else {
        # Older payload without the shim: keep a working task and accept the
        # console flash rather than shipping a dead one.
        $launcher = Join-Path $installRoot "current\scripts\start-demiurgos.ps1"
        if (-not (Test-Path -LiteralPath $launcher -PathType Leaf)) {
            Warn "no launcher in the payload; the auto-start task is skipped"
            return
        }
        $shell = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
        $action = "`"$shell`" -NoProfile -ExecutionPolicy Bypass -File `"$launcher`" start -NoBrowser"
    }
    try {
        & schtasks.exe /create /tn "Demiurgos-AutoStart" /tr $action /sc minute /mo 5 /f | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "schtasks exit $LASTEXITCODE" }
        Write-Host "install-demiurgos: auto-start task registered (every 5 minutes, headless)"
    } catch {
        Warn "could not register the auto-start task: $($_.Exception.Message)"
    }
}

# The in-app updater sets DEMIURGOS_RESTART_AFTER_INSTALL=1: the installer is
# detached, flips `current`, and must bring the stack up on the new bytes so the
# running process does not keep serving the previous version. A manual/fresh
# install leaves the flag unset and keeps the historical "start it yourself"
# behavior.
function Restart-StackAfterInstall {
    Write-Host "install-demiurgos: restarting to apply $version"
    $launcher = Join-Path $installRoot "current\scripts\start-demiurgos.ps1"
    try {
        & powershell.exe -NoProfile -File $launcher restart
        if ($LASTEXITCODE -ne 0) { throw "launcher exit $LASTEXITCODE" }
        Write-Host "install-demiurgos: restarted with $version"
    } catch {
        Write-Host "install-demiurgos: automatic restart failed; start manually with:"
        Write-Host "  $launcher start"
    }
}

# --- seed-only entry point (S0-A; test/ops seam) -----------------------------
# DEMIURGOS_SEED_ONLY=1 performs ONLY the data-root bootstrap-once + .env seed
# (design S3-7) and exits 0 - the exact code path the full install runs at the
# end (Invoke-DataRootBootstrap), so a Windows gated-write regression harness
# can exercise the REAL shipping seed against a tmp APPDATA/DEMIURGOS_HOME.
# Never downloads, never touches uv, never requires DEMIURGOS_URL_BASE.
# Idempotence is preserved: an existing pointer and an existing .env are left
# byte-for-byte untouched.
if ($env:DEMIURGOS_SEED_ONLY -eq "1") {
    try {
        Invoke-DataRootBootstrap
        Write-Host "install-demiurgos: seed-only done; data root is $script:dataRoot"
    } catch {
        Write-Host $_.Exception.Message -ForegroundColor Red
        exit 1
    }
    exit 0
}

# --- main --------------------------------------------------------------------

try {
    if (-not $urlBase) {
        Fail "DEMIURGOS_URL_BASE is not set; it is required (https:// or file:// channel base)"
    }

    # Floors run BEFORE creating the install root: a declined LongPaths UAC
    # prompt must leave no directory or partial state behind.
    Invoke-FloorsCheck
    New-Item -ItemType Directory -Force -Path $installRoot | Out-Null
    Resolve-Version

    # Idempotent re-run: same version already current -> exit 0, nothing to do.
    $current = Join-Path $installRoot "current"
    $currentItem = Get-Item -LiteralPath $current -Force -ErrorAction SilentlyContinue
    $alreadyCurrent = $false
    if ($currentItem -and $currentItem.LinkType) {
        $targetExpected = Join-Path $installRoot "app\$version"
        if ([string]$currentItem.Target -eq $targetExpected -and (Test-Path -LiteralPath $targetExpected)) {
            $alreadyCurrent = $true
        }
    }
    if ($alreadyCurrent) {
        Write-Host "install-demiurgos: $version is already installed and current; nothing to do"
        # ...except the Start Menu entry and the assistant runtime, which are
        # the installer's own to own: a user who deleted the entry, or an
        # earlier install that predates the runtime, is repaired by re-running
        # the installer without reinstalling the app.
        Install-DesktopEntries
        Register-UninstallEntry
        Install-AutoStartTask
        # Repair a channel config left pointing at a dead/test channel by an
        # earlier build (the updater trusts this file).
        Write-ChannelConfig
        Invoke-HermesProvision
        Invoke-GraphMcpProvision
        # Repair the seed tree too: a user whose folder was deleted (or an
        # install that predates the seed bootstrap) gets it back. Best-effort:
        # the re-run's documented contract stays "nothing to do" / exit 0.
        Invoke-DataRootRepair
        Remove-OldVersions
        Remove-WorkDirs
        if ($env:DEMIURGOS_RESTART_AFTER_INSTALL -eq "1") {
            Restart-StackAfterInstall
        }
        exit 0
    }

    New-Item -ItemType Directory -Force -Path $stagingRoot | Out-Null
    Invoke-FetchAndVerifyPayload
    Invoke-ProvisionUv
    Invoke-StageAndInstall
    Invoke-CommitStaging
    Write-ChannelConfig
    Invoke-HermesProvision
    Invoke-GraphMcpProvision
    Invoke-DataRootBootstrap
    Install-DesktopEntries
    Register-UninstallEntry
    Install-AutoStartTask
    Remove-OldVersions
    Remove-WorkDirs

    if ($env:DEMIURGOS_RESTART_AFTER_INSTALL -eq "1") {
        Restart-StackAfterInstall
        exit 0
    }

    Write-Host "install-demiurgos: done. Start Demiurgos with:"
    Write-Host "  $installRoot\current\scripts\start-demiurgos.ps1 start"
} catch {
    Remove-WorkDirs
    Write-Host $_.Exception.Message -ForegroundColor Red
    exit 1
}