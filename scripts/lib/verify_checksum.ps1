# ---------------------------------------------------------------------------
# Demiurgos shared checksum verifier for Windows (design S3-2 / task 5.2,
# signed-manifest gate S5b task 8.4). PS 5.1 parity of
# scripts/lib/verify_checksum.sh.
#
# Verification order - NEVER system Python:
#   1. Get-FileHash          (native PowerShell 4+/5.1, always present)
#   2. certutil -hashfile    (legacy Windows tool, ships with every Windows)
#   3. bundled-Python hashlib via `uv run python -c` (the installer's own
#      verified uv; UV_BIN env override for hermetic tests)
#
# The library is dot-sourced by scripts/install-demiurgos.ps1 and also usable
# standalone:  powershell.exe -NoProfile -File verify_checksum.ps1 <file>
#              <expected-sha256>
# Exit codes: 0 = match, 1 = mismatch or unusable, 2 = usage error.
#
# ASCII-only on purpose: Windows PowerShell 5.1 mis-decodes BOM-less UTF-8.
# ---------------------------------------------------------------------------

function Verify-Sha256 {
    param(
        [Parameter(Mandatory = $true)][string]$FilePath,
        [Parameter(Mandatory = $true)][string]$Expected
    )
    $actual = ""
    try {
        $actual = (Get-FileHash -LiteralPath $FilePath -Algorithm SHA256 -ErrorAction Stop).Hash
    } catch {
        $actual = ""
    }
    if (-not $actual) {
        $certutilCmd = Get-Command certutil -ErrorAction SilentlyContinue
        if ($certutilCmd) {
            $lines = @(& $certutilCmd.Source -hashfile $FilePath SHA256 2>$null)
            if ($lines.Count -ge 2) { $actual = ($lines[1]).Trim() }
        }
    }
    if (-not $actual) {
        # Bundled-Python hashlib via the installer's verified uv - the last
        # resort. Never a system Python.
        $uvBin = if ($env:UV_BIN) { $env:UV_BIN } else { "uv" }
        $actual = (& $uvBin run python -c 'import hashlib, sys; print(hashlib.sha256(open(sys.argv[1], "rb").read()).hexdigest())' $FilePath 2>$null)
    }
    if (-not $actual) {
        Write-Host "verify_checksum: no verifier produced a hash for $FilePath"
        return $false
    }
    if ($actual.Trim().ToLowerInvariant() -eq $Expected.Trim().ToLowerInvariant()) {
        return $true
    }
    Write-Host "verify_checksum: MISMATCH for $FilePath"
    Write-Host "  expected: $Expected"
    Write-Host ("  actual:   " + $actual.Trim())
    return $false
}

# --- S5b: signed-manifest gate (task 8.4) -----------------------------------
# The minisign PUBLIC key that verifies the channel SHA256SUMS.minisig. It is
# already embedded below; it must match the private key held in the repository
# secret `MINISIGN_SECRET_KEY`. If you regenerate the signing key
# (`minisign -G`), re-embed the matching public key here and in the other three
# carrier files (install.sh, install.ps1, scripts/lib/verify_checksum.sh).
$DefaultMinisignPubkey = "RWQ3C9oZP5+p/ClFZOUCjPwsoPVsQyEblu82WCi0A9nEN5caSMR0K0iE"

# Pinned official minisign release (same build and SHA-256 as install.cmd).
# The offline .exe installer never required minisign, so a machine installed
# from it has none on PATH; the in-app updater runs this core installer and
# needs the verifier, so provision it on demand into <install_root>\tools.
$MinisignReleaseHost = "github"
$MinisignReleaseUrl = "https://" + $MinisignReleaseHost + ".com/jedisct1/minisign/releases/download/0.12/minisign-0.12-win64.zip"
$MinisignReleaseSha256 = "37b600344e20c19314b2e82813db2bfdcc408b77b876f7727889dbd46d539479"

function Find-Minisign {
    param([string]$InstallRoot = "")
    $cmd = Get-Command minisign -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    $candidates = @()
    if ($InstallRoot) { $candidates += (Join-Path $InstallRoot 'tools\minisign\minisign.exe') }
    if ($env:DEMIURGOS_HOME) { $candidates += (Join-Path $env:DEMIURGOS_HOME 'tools\minisign\minisign.exe') }
    if ($PSScriptRoot) {
        $candidates += (Join-Path $PSScriptRoot '..\..\..\tools\minisign\minisign.exe')
    }
    foreach ($candidate in $candidates) {
        if ($candidate -and (Test-Path -LiteralPath $candidate -PathType Leaf)) {
            return (Resolve-Path -LiteralPath $candidate).Path
        }
    }
    return $null
}

function Install-Minisign {
    param([string]$InstallRoot = "")
    $root = $InstallRoot
    if (-not $root -and $env:DEMIURGOS_HOME) { $root = $env:DEMIURGOS_HOME }
    if (-not $root -and $PSScriptRoot) {
        $root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..\..')).Path
    }
    if (-not $root) { return $null }
    $toolsDir = Join-Path $root 'tools\minisign'
    $exePath = Join-Path $toolsDir 'minisign.exe'
    if (Test-Path -LiteralPath $exePath -PathType Leaf) { return $exePath }
    $stamp = [guid]::NewGuid().ToString('N').Substring(0, 8)
    $zip = Join-Path $env:TEMP ("minisign-" + $stamp + ".zip")
    $extract = Join-Path $env:TEMP ("minisign-" + $stamp)
    try {
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        Invoke-WebRequest -Uri $MinisignReleaseUrl -OutFile $zip -UseBasicParsing
        $actual = (Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash.ToLowerInvariant()
        if ($actual -ne $MinisignReleaseSha256) {
            Write-Host "verify_checksum: the downloaded minisign does not match the pinned SHA-256; refusing"
            return $null
        }
        Expand-Archive -LiteralPath $zip -DestinationPath $extract -Force
        $found = Get-ChildItem -LiteralPath $extract -Recurse -Filter 'minisign.exe' |
            Where-Object { $_.FullName -match '[\\/]x86_64[\\/]' } |
            Select-Object -First 1
        if (-not $found) {
            Write-Host "verify_checksum: x86_64 minisign.exe not found in the downloaded archive"
            return $null
        }
        New-Item -ItemType Directory -Force -Path $toolsDir | Out-Null
        Copy-Item -LiteralPath $found.FullName -Destination $exePath -Force
        return $exePath
    } catch {
        Write-Host ("verify_checksum: could not provision minisign: " + $_.Exception.Message)
        return $null
    } finally {
        Remove-Item -LiteralPath $zip -Force -ErrorAction SilentlyContinue
        Remove-Item -LiteralPath $extract -Recurse -Force -ErrorAction SilentlyContinue
    }
}

function Test-Minisig {
    param(
        [Parameter(Mandatory = $true)][string]$SumsFile,
        [Parameter(Mandatory = $true)][string]$SignatureFile,
        [string]$PubKey = "",
        [string]$InstallRoot = ""
    )
    if (-not $PubKey) {
        $PubKey = if ($env:MINISIGN_PUBKEY) { $env:MINISIGN_PUBKEY } else { $DefaultMinisignPubkey }
    }
    $minisignExe = Find-Minisign -InstallRoot $InstallRoot
    if (-not $minisignExe) {
        $minisignExe = Install-Minisign -InstallRoot $InstallRoot
    }
    if (-not $minisignExe) {
        Write-Host "verify_checksum: minisign is required to verify the signed manifest; install it (choco install minisign / https://jedisct1.github.io/minisign/) and re-run"
        return $false
    }
    if (-not (Test-Path -LiteralPath $SignatureFile -PathType Leaf)) {
        Write-Host "verify_checksum: signature file $SignatureFile is missing; the channel manifest is not signed - refusing to continue"
        return $false
    }
    & $minisignExe -Vm $SumsFile -P $PubKey | Out-Null
    if ($LASTEXITCODE -ne 0) {
        Write-Host "verify_checksum: SIGNATURE VERIFICATION FAILED for $SumsFile; the manifest is tampered or the public key is wrong - refusing to continue"
        return $false
    }
    return $true
}

if ($MyInvocation.InvocationName -ne ".") {
    # Standalone CLI: positional <file> <expected-sha256>.
    if ($args.Count -ne 2) {
        Write-Host "usage: verify_checksum.ps1 <file> <expected-sha256>"
        exit 2
    }
    if (Verify-Sha256 -FilePath $args[0] -Expected $args[1]) {
        exit 0
    }
    exit 1
}