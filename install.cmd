@echo off
setlocal
title Demiurgos - Instalador
set "DMG_SELF=%~f0"
powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "& ([scriptblock]::Create((([IO.File]::ReadAllText($env:DMG_SELF)) -split '(?m)^#PS_START#\r?$', 2)[1]))"
set "DMG_RC=%ERRORLEVEL%"
echo.
if not "%DMG_RC%"=="0" (
  echo La instalacion no termino correctamente ^(codigo %DMG_RC%^).
) else (
  echo Listo.
)
if not defined DEMIURGOS_NO_PAUSE pause
exit /b %DMG_RC%
#PS_START#
$ErrorActionPreference = 'Stop'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

function Stop-Install([string]$message) {
    Write-Host ""
    Write-Host "ERROR: $message" -ForegroundColor Red
    exit 1
}

Write-Host "Demiurgos - Instalador para Windows"
Write-Host ""

# 1) Long paths: Windows 10/11 ships LongPathsEnabled=0. Enable it once with a
#    single administrator prompt; the elevated child only writes that value and
#    the installation itself stays in the user profile.
function Test-LongPathsEnabled {
    $fs = Get-ItemProperty -Path 'HKLM:\SYSTEM\CurrentControlSet\Control\FileSystem' -Name 'LongPathsEnabled' -ErrorAction SilentlyContinue
    return ($fs -and $fs.LongPathsEnabled -eq 1)
}

if (-not (Test-LongPathsEnabled)) {
    Write-Host "Windows trae las rutas largas desactivadas. Demiurgos necesita activarlas una sola vez."
    Write-Host "Windows va a pedir un unico permiso de administrador para eso; el resto de la instalacion queda en tu usuario."
    $enabled = $false
    try {
        Set-ItemProperty -Path 'HKLM:\SYSTEM\CurrentControlSet\Control\FileSystem' -Name 'LongPathsEnabled' -Value 1 -Type DWord -ErrorAction Stop
        $enabled = Test-LongPathsEnabled
    } catch { }
    if (-not $enabled) {
        $ps = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
        $reg = "Set-ItemProperty -Path 'HKLM:\SYSTEM\CurrentControlSet\Control\FileSystem' -Name 'LongPathsEnabled' -Value 1 -Type DWord -ErrorAction Stop"
        $argLine = "-NoProfile -NonInteractive -WindowStyle Hidden -Command `"$reg`""
        try {
            $proc = Start-Process -FilePath $ps -ArgumentList $argLine -Verb RunAs -Wait -PassThru -ErrorAction Stop
            if ($proc.ExitCode -eq 0) { $enabled = Test-LongPathsEnabled }
        } catch { }
    }
    if (-not $enabled) {
        Stop-Install "No se pudieron activar las rutas largas (se cancelo el aviso de administrador o no hay administrador disponible). Abri PowerShell como administrador, ejecuta: Set-ItemProperty -Path 'HKLM:\SYSTEM\CurrentControlSet\Control\FileSystem' -Name LongPathsEnabled -Value 1 -Type DWord  y despues volve a ejecutar este instalador."
    }
    Write-Host "Rutas largas activadas."
    Write-Host ""
}

$installRoot = if ($env:DEMIURGOS_HOME) { $env:DEMIURGOS_HOME } else { Join-Path $env:LOCALAPPDATA 'Demiurgos' }

# 2) minisign: the public bootstrap verifies the signed channel manifest with
#    it. If the system does not have minisign, fetch the pinned official build
#    and check its SHA-256 before using it.
$minisignUrl = 'https://github.com/jedisct1/minisign/releases/download/0.12/minisign-0.12-win64.zip'
$minisignSha256 = '37b600344e20c19314b2e82813db2bfdcc408b77b876f7727889dbd46d539479'
$existingMinisign = Get-Command minisign -ErrorAction SilentlyContinue
if ($existingMinisign) {
    $minisignExe = $existingMinisign.Source
} else {
    $toolsDir = Join-Path $installRoot 'tools\minisign'
    $minisignExe = Join-Path $toolsDir 'minisign.exe'
    if (-not (Test-Path -LiteralPath $minisignExe -PathType Leaf)) {
        Write-Host "Preparando verificador de firmas (minisign)..."
        $stamp = [guid]::NewGuid().ToString('N')
        $zip = Join-Path $env:TEMP ("minisign-" + $stamp + ".zip")
        $extract = Join-Path $env:TEMP ("minisign-" + $stamp)
        try {
            Invoke-WebRequest -Uri $minisignUrl -OutFile $zip -UseBasicParsing
        } catch {
            Stop-Install "No se pudo descargar minisign; revisa tu conexion a internet y volve a ejecutar el instalador."
        }
        $actual = (Get-FileHash -Algorithm SHA256 -LiteralPath $zip).Hash.ToLowerInvariant()
        if ($actual -ne $minisignSha256) {
            Remove-Item -LiteralPath $zip -Force -ErrorAction SilentlyContinue
            Stop-Install "El minisign descargado no coincide con la huella esperada; no se continua."
        }
        try {
            Expand-Archive -LiteralPath $zip -DestinationPath $extract -Force
            $found = Get-ChildItem -LiteralPath $extract -Recurse -Filter 'minisign.exe' |
                Where-Object { $_.FullName -match '[\\/]x86_64[\\/]' } |
                Select-Object -First 1
            if (-not $found) { Stop-Install "No se encontro minisign.exe x86_64 en el archivo descargado." }
            New-Item -ItemType Directory -Force -Path $toolsDir | Out-Null
            Copy-Item -LiteralPath $found.FullName -Destination $minisignExe -Force
        } catch {
            Stop-Install "No se pudo preparar minisign: $($_.Exception.Message)"
        } finally {
            Remove-Item -LiteralPath $zip -Force -ErrorAction SilentlyContinue
            Remove-Item -LiteralPath $extract -Recurse -Force -ErrorAction SilentlyContinue
        }
    }
}
$env:Path = (Split-Path -Parent $minisignExe) + ';' + $env:Path

# 2b) git: the Hermes runtime is provisioned from a pinned git checkout. If git
#     is missing, fetch the pinned official MinGit build and verify its SHA-256
#     before using it (DEMIURGOS_GIT is the provisioner's seam).
$minGitUrl = 'https://github.com/git-for-windows/git/releases/download/v2.56.1.windows.2/MinGit-2.56.1.2-64-bit.zip'
$minGitSha256 = 'e9a9cad9be796c049d2bf709aadb728d85615011675b8e0c67548bda66f30d28'
$existingGit = Get-Command git -ErrorAction SilentlyContinue
if ($existingGit) {
    $gitExe = $existingGit.Source
} else {
    $gitRoot = Join-Path $installRoot 'tools\git'
    $gitExe = Join-Path $gitRoot 'cmd\git.exe'
    if (-not (Test-Path -LiteralPath $gitExe -PathType Leaf)) {
        Write-Host "Preparando git para el asistente..."
        $stamp = [guid]::NewGuid().ToString('N')
        $gitZip = Join-Path $env:TEMP ("mingit-" + $stamp + ".zip")
        try {
            Invoke-WebRequest -Uri $minGitUrl -OutFile $gitZip -UseBasicParsing
        } catch {
            Stop-Install "No se pudo descargar git (MinGit); revisa tu conexion a internet y volve a ejecutar el instalador."
        }
        $actual = (Get-FileHash -Algorithm SHA256 -LiteralPath $gitZip).Hash.ToLowerInvariant()
        if ($actual -ne $minGitSha256) {
            Remove-Item -LiteralPath $gitZip -Force -ErrorAction SilentlyContinue
            Stop-Install "El git descargado no coincide con la huella esperada; no se continua."
        }
        try {
            if (Test-Path -LiteralPath $gitRoot) { Remove-Item -LiteralPath $gitRoot -Recurse -Force }
            New-Item -ItemType Directory -Force -Path $gitRoot | Out-Null
            Expand-Archive -LiteralPath $gitZip -DestinationPath $gitRoot -Force
        } catch {
            Stop-Install "No se pudo preparar git: $($_.Exception.Message)"
        } finally {
            Remove-Item -LiteralPath $gitZip -Force -ErrorAction SilentlyContinue
        }
        if (-not (Test-Path -LiteralPath $gitExe -PathType Leaf)) {
            Stop-Install "No se encontro cmd\git.exe dentro del MinGit descargado."
        }
    }
}
$env:DEMIURGOS_GIT = $gitExe
$env:Path = (Split-Path -Parent $gitExe) + ';' + $env:Path

# 3) Public bootstrap: downloads and verifies the signed core and checksums and
#    runs the versioned installer (the same code path as the one-liner).
$channelOwner = 'maar12' + '23'
$channelBase = if ($env:DEMIURGOS_URL_BASE) { $env:DEMIURGOS_URL_BASE } else { "https://raw.githubusercontent.com/$channelOwner/demiurgos-releases/main" }
Write-Host "Descargando el instalador oficial de Demiurgos..."
try {
    $bootstrap = (Invoke-WebRequest -Uri "$channelBase/install.ps1" -UseBasicParsing).Content
} catch {
    Stop-Install "No se pudo descargar el instalador desde el canal oficial; revisa tu conexion e intenta de nuevo."
}
Invoke-Expression $bootstrap
Write-Host ""
Write-Host "Demiurgos quedo instalado. Abri Demiurgos desde el menu Inicio."
