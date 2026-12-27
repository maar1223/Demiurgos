# ---------------------------------------------------------------------------
# Demiurgos Windows uninstaller (Windows PowerShell 5.1).
#
# Parity of scripts/uninstall-demiurgos.sh: removes every machine footprint
# owned by the frozen install layout (docs/architecture/INSTALL_LAYOUT.md):
#   - %LOCALAPPDATA%\Demiurgos (install root: app, current junction, python,
#     hermes, hermes-agent, logs, channel.json, bin, .staging, run)
#   - %LOCALAPPDATA%\demiurgos (machine state root)
#   - %APPDATA%\demiurgos (config; data-root.json is kept when data is kept)
#   - Start Menu and Desktop Demiurgos.lnk shortcuts
#   - the Demiurgos-AutoStart scheduled task
#   - the HKCU Uninstall (Add/Remove Programs) entry
#   - the author content folder (%USERPROFILE%\Documents\Demiurgos or pointer)
#     ONLY with -DeleteData; preserved by default.
#
# The launcher stages a copy of this script in %TEMP%\demiurgos-uninstall-XXXX
# OUTSIDE the install root (the running app locks its own files) and passes
# -InstallRoot. Safety mirrors the POSIX script: refuses unsafe roots, a dev
# git checkout, and a directory without install markers; idempotent.
#
# ASCII-only on purpose: Windows PowerShell 5.1 mis-decodes BOM-less UTF-8.
# ---------------------------------------------------------------------------

param(
    [Parameter(Mandatory = $true)][string]$InstallRoot,
    [switch]$DeleteData,
    [switch]$Yes,
    [string]$Log = "",
    [switch]$SelfRemove
)

$ErrorActionPreference = "Stop"

function Write-UninstallLog {
    param([string]$Message)
    Write-Host $Message
    if ($Log) {
        try {
            Add-Content -LiteralPath $Log -Value ("{0} {1}" -f (Get-Date -Format o), $Message) -Encoding UTF8
        } catch { }
    }
}

function Test-UnsafeRoot {
    param([string]$Target)
    if ([string]::IsNullOrWhiteSpace($Target)) { return $true }
    $trimmed = $Target.TrimEnd('\', '/')
    if ($trimmed -eq "" -or $trimmed -eq "/") { return $true }
    $full = [System.IO.Path]::GetFullPath($Target).TrimEnd('\')
    if ($full -ieq ([System.IO.Path]::GetPathRoot($full)).TrimEnd('\')) { return $true }
    $homeFull = [System.IO.Path]::GetFullPath($env:USERPROFILE).TrimEnd('\')
    if ($full -ieq $homeFull) { return $true }
    if ($homeFull.StartsWith($full + "\", [System.StringComparison]::OrdinalIgnoreCase)) { return $true }
    return $false
}

if (Test-UnsafeRoot -Target $InstallRoot) {
    Write-Host "uninstall-demiurgos: refusing unsafe install root: $InstallRoot" -ForegroundColor Red
    exit 1
}
$InstallRoot = [System.IO.Path]::GetFullPath($InstallRoot).TrimEnd('\')

if ((Test-Path -LiteralPath (Join-Path $InstallRoot ".git")) -and
    -not (Test-Path -LiteralPath (Join-Path $InstallRoot "app"))) {
    Write-Host "uninstall-demiurgos: refusing to remove a development checkout ($InstallRoot); run the installed launcher instead" -ForegroundColor Red
    exit 1
}

if (Test-Path -LiteralPath $InstallRoot -PathType Container) {
    $markers = @("app", "current", "logs", "bin", "hermes", "hermes-agent", ".staging", "python", "channel.json")
    $found = $false
    foreach ($marker in $markers) {
        if (Test-Path -LiteralPath (Join-Path $InstallRoot $marker)) { $found = $true; break }
    }
    if (-not $found) {
        Write-Host "uninstall-demiurgos: $InstallRoot does not look like a Demiurgos install root; refusing" -ForegroundColor Red
        exit 1
    }
}

$localAppData = $env:LOCALAPPDATA
$stateRoot = Join-Path $localAppData "demiurgos"
$runDir = Join-Path $localAppData "Demiurgos\run"
$configDir = Join-Path $env:APPDATA "demiurgos"
$pointerFile = Join-Path $configDir "data-root.json"
$arpKey = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\Demiurgos"

$documents = [Environment]::GetFolderPath("MyDocuments")
if ([string]::IsNullOrWhiteSpace($documents)) {
    $documents = Join-Path $env:USERPROFILE "Documents"
}

$dataRoot = ""
if ($env:DEMIURGOS_DATA_ROOT) {
    $dataRoot = $env:DEMIURGOS_DATA_ROOT
} elseif (Test-Path -LiteralPath $pointerFile -PathType Leaf) {
    try {
        $record = Get-Content -LiteralPath $pointerFile -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($record -and $record.data_root) { $dataRoot = [string]$record.data_root }
    } catch { $dataRoot = "" }
}
if ([string]::IsNullOrWhiteSpace($dataRoot)) {
    $dataRoot = Join-Path $documents "Demiurgos"
}

if ($DeleteData -and (Test-UnsafeRoot -Target $dataRoot)) {
    Write-Host "uninstall-demiurgos: refusing unsafe data root: $dataRoot" -ForegroundColor Red
    exit 1
}

$failed = $false

function Remove-PathSafe {
    param([string]$Target)
    if (Test-UnsafeRoot -Target $Target) {
        Write-UninstallLog "refused unsafe path: $Target"
        $script:failed = $true
        return
    }
    if (-not (Test-Path -LiteralPath $Target)) { return }
    $tries = 0
    while ($tries -lt 20) {
        try {
            Remove-Item -LiteralPath $Target -Recurse -Force -ErrorAction Stop
        } catch { }
        if (-not (Test-Path -LiteralPath $Target)) {
            Write-UninstallLog "removed $Target"
            return
        }
        Start-Sleep -Milliseconds 250
        $tries++
    }
    if (Test-Path -LiteralPath $Target) {
        Write-UninstallLog "could not remove $Target"
        $script:failed = $true
    }
}

Write-UninstallLog "Demiurgos uninstall starting"
Write-UninstallLog "install root: $InstallRoot"
Write-UninstallLog "state root: $stateRoot"
Write-UninstallLog ("data root: {0} ({1})" -f $dataRoot, $(if ($DeleteData) { "DELETE" } else { "keep" }))

# --- 1. scheduled auto-start task + shortcuts -------------------------------
try {
    & schtasks.exe /delete /tn "Demiurgos-AutoStart" /f 2>$null | Out-Null
} catch { }

$programsDir = $null
$desktopDir = $null
$shellHelper = Join-Path $InstallRoot "current\scripts\lib\desktop-shortcut.ps1"
if (Test-Path -LiteralPath $shellHelper -PathType Leaf) {
    try { . $shellHelper } catch { }
}
if (Get-Command Get-DemiurgosShellFolder -ErrorAction SilentlyContinue) {
    $programsDir = Get-DemiurgosShellFolder -Folder 'Programs' -Fallback (Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs")
    $desktopDir = Get-DemiurgosShellFolder -Folder 'Desktop' -Fallback (Join-Path $env:USERPROFILE "Desktop")
} else {
    $programsDir = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs"
    $desktopDir = Join-Path $env:USERPROFILE "Desktop"
}
Remove-PathSafe -Target (Join-Path $programsDir "Demiurgos.lnk")
Remove-PathSafe -Target (Join-Path $desktopDir "Demiurgos.lnk")

# --- 2. stop the running stack ----------------------------------------------
$launcher = Join-Path $InstallRoot "current\scripts\start-demiurgos.ps1"
if (Test-Path -LiteralPath $launcher -PathType Leaf) {
    try {
        $env:DEMIURGOS_NO_BROWSER = "1"
        $env:DEMIURGOS_NO_NOTIFY = "1"
        & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $launcher stop | Out-Null
    } catch { }
}
# Wait for owned pid files to exit (bounded), then kill leftovers whose command
# line references this install root only.
$pidFiles = @()
if (Test-Path -LiteralPath $runDir -PathType Container) {
    $pidFiles = Get-ChildItem -LiteralPath $runDir -Filter "*.pid" -ErrorAction SilentlyContinue
}
$tries = 0
while ($tries -lt 40) {
    $alive = $false
    foreach ($file in $pidFiles) {
        try {
            $pidValue = [int]((Get-Content -LiteralPath $file.FullName -Raw -ErrorAction Stop).Trim())
            if (Get-Process -Id $pidValue -ErrorAction SilentlyContinue) { $alive = $true; break }
        } catch { }
    }
    if (-not $alive) { break }
    Start-Sleep -Milliseconds 250
    $tries++
}
try {
    Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | ForEach-Object {
        $cmd = $_.CommandLine
        if ($cmd -and $cmd.IndexOf($InstallRoot, [System.StringComparison]::OrdinalIgnoreCase) -ge 0 -and
            $cmd.IndexOf("uninstall-demiurgos", [System.StringComparison]::OrdinalIgnoreCase) -lt 0) {
            try { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue } catch { }
        }
    }
} catch { }

# --- 3. Add/Remove Programs entry -------------------------------------------
try {
    if (Test-Path -LiteralPath $arpKey) {
        Remove-Item -Path $arpKey -Recurse -Force -ErrorAction Stop
        Write-UninstallLog "removed the Add/Remove Programs entry"
    }
} catch {
    Write-UninstallLog "could not remove the Add/Remove Programs entry: $($_.Exception.Message)"
}

# --- 4. remove the install root (current junction first) ---------------------
$current = Join-Path $InstallRoot "current"
if (Test-Path -LiteralPath $current) {
    try {
        $item = Get-Item -LiteralPath $current -Force
        if ($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint) {
            [System.IO.Directory]::Delete($current, $false)
        } else {
            Remove-Item -LiteralPath $current -Recurse -Force -ErrorAction SilentlyContinue
        }
    } catch { }
}
Remove-PathSafe -Target $runDir
Remove-PathSafe -Target $InstallRoot

# --- 5. machine state root ---------------------------------------------------
Remove-PathSafe -Target $stateRoot

# --- 6. config dir (preserve the data-root pointer when data is kept) --------
if (Test-Path -LiteralPath $configDir -PathType Container) {
    if (-not $DeleteData -and (Test-Path -LiteralPath $pointerFile -PathType Leaf)) {
        $pointerBytes = [System.IO.File]::ReadAllBytes($pointerFile)
        Remove-PathSafe -Target $configDir
        try {
            New-Item -ItemType Directory -Force -Path $configDir | Out-Null
            [System.IO.File]::WriteAllBytes((Join-Path $configDir "data-root.json"), $pointerBytes)
            Write-UninstallLog "kept the data-root pointer at $(Join-Path $configDir 'data-root.json')"
        } catch {
            Write-UninstallLog "could not restore the data-root pointer: $($_.Exception.Message)"
        }
    } else {
        Remove-PathSafe -Target $configDir
    }
}

# --- 7. data root only with explicit opt-in ----------------------------------
if ($DeleteData) {
    Remove-PathSafe -Target $dataRoot
} else {
    Write-UninstallLog "kept the author content at $dataRoot"
}

# --- 8. self-remove the staged script (the log lives beside it) --------------
if ($SelfRemove) {
    try {
        if ($MyInvocation.MyCommand.Path -and
            $MyInvocation.MyCommand.Path -match "demiurgos-uninstall-") {
            Remove-Item -LiteralPath $MyInvocation.MyCommand.Path -Force -ErrorAction SilentlyContinue
        }
    } catch { }
}

if ($failed) {
    Write-UninstallLog "Demiurgos uninstall finished with errors - see the lines above"
    exit 1
}
Write-UninstallLog "Demiurgos was uninstalled from this computer"
exit 0
