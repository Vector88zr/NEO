# Native Windows setup for neo-eyes: Qt (PySide6) backend, minimal cairo
# runtime, .venv.
#
# Run from the repository root with:
#
#     install_windows.cmd
#
# or directly:
#
#     powershell -ExecutionPolicy Bypass -File tools\install_windows.ps1
#
# It needs no MSYS2 shell and no administrator rights.  The gvsbuild archive
# supplies the official pycairo wheel and the nine cairo DLLs; only those are
# extracted, to %LOCALAPPDATA%\neo-eyes\cairo (about 6 MB instead of the full
# GTK 4 runtime).  PySide6-Essentials comes from PyPI.  If no installed 64-bit
# CPython matches the pycairo wheel, the matching python.org version is
# downloaded and installed for the current user under
# %LOCALAPPDATA%\neo-eyes\python-<tag>.  A .venv in the checkout receives the
# packages; afterwards neo_eyes.cmd runs from cmd.exe, PowerShell or Explorer.

[CmdletBinding()]
param(
    [string]$GtkVersion = "2026.12.0",
    [string]$Python = "",
    [string]$GtkArchive = "",
    [switch]$Reinstall
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"
try {
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
} catch {
}

$RepoRoot = Split-Path -Parent $PSScriptRoot
$EntryScript = Join-Path $RepoRoot "neo_eyes.py"
if (-not (Test-Path -LiteralPath $EntryScript)) {
    throw "neo_eyes.py not found in $RepoRoot; keep tools\install_windows.ps1 inside the checkout."
}
if (-not [Environment]::Is64BitOperatingSystem) {
    throw "neo-eyes needs 64-bit Windows."
}

$LocalBase = $env:LOCALAPPDATA
if (-not $LocalBase) {
    $LocalBase = Join-Path $HOME "AppData\Local"
}
$InstallRoot = Join-Path $LocalBase "neo-eyes"
$CairoDir = Join-Path $InstallRoot "cairo"
$DownloadDir = Join-Path $InstallRoot "downloads"
$VenvDir = Join-Path $RepoRoot ".venv"
$VenvPython = Join-Path $VenvDir "Scripts\python.exe"

$PINNED_VERSION = "2026.12.0"
$PINNED_SHA256 = "f79c14dd320d1afd62baf2652d62ee96a589a418b43ed4f3772c70fc9df92610"
$CairoDlls = @(
    "cairo-2.dll", "fontconfig-1.dll", "freetype-6.dll", "iconv.dll",
    "intl.dll", "libexpat.dll", "libpng16.dll", "pixman-1-0.dll", "zlib1.dll"
)

function New-Directory {
    param([string]$Path)
    if (-not (Test-Path -LiteralPath $Path)) {
        New-Item -ItemType Directory -Force -Path $Path | Out-Null
    }
}

function Save-Url {
    param([string]$Uri, [string]$Destination)
    Write-Host "Downloading $Uri"
    Invoke-WebRequest -Uri $Uri -OutFile $Destination -UseBasicParsing `
        -Headers @{ "User-Agent" = "neo-eyes-installer" }
}

function Resolve-GtkTag {
    param([string]$Requested)
    if ($Requested -ne "latest") {
        return $Requested
    }
    $release = Invoke-RestMethod `
        -Uri "https://api.github.com/repos/wingtk/gvsbuild/releases/latest" `
        -Headers @{ "User-Agent" = "neo-eyes-installer" }
    if (-not $release.tag_name) {
        throw "Could not resolve the latest gvsbuild release; pass -GtkVersion $PINNED_VERSION."
    }
    return [string]($release.tag_name)
}

function Install-CairoRuntime {
    param([string]$Tag)
    $ready = $true
    foreach ($dll in $CairoDlls) {
        if (-not (Test-Path -LiteralPath (Join-Path $CairoDir "bin\$dll"))) {
            $ready = $false
            break
        }
    }
    if ($ready) {
        $wheel = Get-ChildItem -LiteralPath (Join-Path $CairoDir "wheels") `
            -Filter "pycairo-*-win_amd64.whl" -ErrorAction SilentlyContinue |
            Select-Object -First 1
        if (-not $wheel) {
            $ready = $false
        }
    }
    if ($ready -and -not $Reinstall) {
        Write-Host "cairo runtime already present: $CairoDir"
        return
    }
    if ($Reinstall -and (Test-Path -LiteralPath $CairoDir)) {
        Remove-Item -LiteralPath $CairoDir -Recurse -Force
    }

    $asset = "GTK4_Gvsbuild_${Tag}_x64.zip"
    $archivePath = $GtkArchive
    if ($archivePath) {
        if (-not (Test-Path -LiteralPath $archivePath)) {
            throw "gvsbuild archive not found: $archivePath"
        }
        $archivePath = (Resolve-Path -LiteralPath $archivePath).Path
    } else {
        New-Directory $DownloadDir
        $cached = Join-Path $DownloadDir $asset
        if ($Reinstall -and (Test-Path -LiteralPath $cached)) {
            Remove-Item -LiteralPath $cached -Force
        }
        if (-not (Test-Path -LiteralPath $cached)) {
            $url = "https://github.com/wingtk/gvsbuild/releases/download/$Tag/$asset"
            Save-Url -Uri $url -Destination $cached
        }
        if ($Tag -eq $PINNED_VERSION) {
            $hash = (Get-FileHash -LiteralPath $cached -Algorithm SHA256).Hash.ToLowerInvariant()
            if ($hash -ne $PINNED_SHA256) {
                Remove-Item -LiteralPath $cached -Force
                throw "gvsbuild archive checksum mismatch for $asset (got $hash)."
            }
        }
        $archivePath = $cached
    }

    Write-Host "Extracting the minimal cairo runtime to $CairoDir ..."
    $tempDir = "$CairoDir.tmp-" + [guid]::NewGuid().ToString("N")
    New-Directory $tempDir
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    try {
        $wanted = @{}
        foreach ($dll in $CairoDlls) {
            $wanted["bin/$dll"] = $true
        }
        $foundWheel = $false
        $zip = [System.IO.Compression.ZipFile]::OpenRead($archivePath)
        try {
            foreach ($entry in $zip.Entries) {
                $name = $entry.FullName
                $isWheel = $name -match "^wheels/pycairo-[^/]+-win_amd64\.whl$"
                if (-not $isWheel -and -not $wanted.ContainsKey($name)) {
                    continue
                }
                $destination = Join-Path $tempDir ($name -replace "/", "\")
                New-Directory (Split-Path -Parent $destination)
                [System.IO.Compression.ZipFileExtensions]::ExtractToFile(
                    $entry, $destination, $true)
                if ($isWheel) {
                    $foundWheel = $true
                }
            }
        } finally {
            $zip.Dispose()
        }
        foreach ($dll in $CairoDlls) {
            if (-not (Test-Path -LiteralPath (Join-Path $tempDir "bin\$dll"))) {
                throw "The archive does not look like a gvsbuild runtime (missing bin\$dll)."
            }
        }
        if (-not $foundWheel) {
            throw "The archive does not contain a pycairo Windows wheel."
        }
        if (Test-Path -LiteralPath $CairoDir) {
            Remove-Item -LiteralPath $CairoDir -Recurse -Force
        }
        Move-Item -LiteralPath $tempDir -Destination $CairoDir
    } catch {
        if (Test-Path -LiteralPath $tempDir) {
            Remove-Item -LiteralPath $tempDir -Recurse -Force
        }
        throw
    }
    Set-Content -LiteralPath (Join-Path $CairoDir ".neo-eyes-gvsbuild") -Value $Tag -Encoding ASCII
}

function Get-WheelPythonTag {
    $wheelsDir = Join-Path $CairoDir "wheels"
    $wheel = Get-ChildItem -LiteralPath $wheelsDir -Filter "pycairo-*-win_amd64.whl" `
        -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $wheel) {
        throw "No pycairo Windows wheel found in $wheelsDir."
    }
    if ($wheel.Name -match "-cp(\d+)-") {
        return $Matches[1]
    }
    throw "Could not read the Python tag from $($wheel.Name)."
}

function Test-PythonMatch {
    param([string]$Exe, [string]$Tag, [string[]]$Prefix = @())
    $oldErrorAction = $ErrorActionPreference
    try {
        $ErrorActionPreference = "Continue"
        $probeArgs = @()
        if ($Prefix) {
            $probeArgs += $Prefix
        }
        $probeArgs += @(
            "-c",
            "import sys; print('%d%d' % sys.version_info[:2]); print(64 if sys.maxsize > 2**32 else 32); print(sys.executable)"
        )
        $output = & $Exe @probeArgs 2>$null
        if ($LASTEXITCODE -ne 0) {
            return $null
        }
        $lines = @($output | ForEach-Object { $_.ToString().Trim() })
        if ($lines.Count -lt 3) {
            return $null
        }
        if ($lines[0] -eq $Tag -and $lines[1] -eq "64") {
            return $lines[2]
        }
    } catch {
        return $null
    } finally {
        $ErrorActionPreference = $oldErrorAction
    }
    return $null
}

function Find-CompatiblePython {
    param([string]$Tag)
    if ($Python) {
        if (-not (Test-Path -LiteralPath $Python)) {
            throw "Python executable not found: $Python"
        }
        $found = Test-PythonMatch -Exe $Python -Tag $Tag
        if (-not $found) {
            throw "The Python at $Python is not 64-bit CPython cp$Tag, which the cairo runtime wheel needs."
        }
        Write-Host "Using Python $found"
        return $found
    }
    $major = [int]($Tag.Substring(0, 1))
    $minor = $Tag.Substring(1)
    $version = "$major.$minor"
    $localPython = Join-Path $InstallRoot "python-$Tag\python.exe"
    $candidates = @(
        @{ Exe = "py"; Prefix = @("-$version") },
        @{ Exe = "py"; Prefix = @("-3") },
        @{ Exe = "python"; Prefix = @() },
        @{ Exe = "python3"; Prefix = @() },
        @{ Exe = $localPython; Prefix = @() }
    )
    foreach ($candidate in $candidates) {
        $exe = [string]($candidate.Exe)
        if (-not (Test-Path -LiteralPath $exe)) {
            if (-not (Get-Command $exe -ErrorAction SilentlyContinue)) {
                continue
            }
        }
        $found = Test-PythonMatch -Exe $exe -Tag $Tag -Prefix $candidate.Prefix
        if ($found) {
            Write-Host "Using Python $found"
            return $found
        }
    }
    return $null
}

function Install-CompatiblePython {
    param([string]$Tag)
    $major = [int]($Tag.Substring(0, 1))
    $minor = $Tag.Substring(1)
    $cycle = "$major.$minor"
    $version = $null
    try {
        $cycles = Invoke-RestMethod `
            -Uri "https://endoflife.date/api/python.json" `
            -Headers @{ "User-Agent" = "neo-eyes-installer" }
        foreach ($row in @($cycles)) {
            if ([string]($row.cycle) -eq $cycle -and $row.latest) {
                $version = [string]($row.latest)
                break
            }
        }
    } catch {
    }
    if (-not $version) {
        $fallbacks = @{ "315" = "3.15.3" }
        if ($fallbacks.ContainsKey($Tag)) {
            $version = $fallbacks[$Tag]
        } else {
            throw "No 64-bit CPython $cycle was found. Install it, then rerun with -Python C:\Path\to\python.exe."
        }
    }

    $pythonDir = Join-Path $InstallRoot "python-$Tag"
    $pythonExe = Join-Path $pythonDir "python.exe"
    if (Test-Path -LiteralPath $pythonExe) {
        $found = Test-PythonMatch -Exe $pythonExe -Tag $Tag
        if ($found) {
            return $found
        }
    }

    New-Directory $DownloadDir
    $installer = Join-Path $DownloadDir "python-$version-amd64.exe"
    if (-not (Test-Path -LiteralPath $installer)) {
        Save-Url -Uri "https://www.python.org/ftp/python/$version/python-$version-amd64.exe" `
            -Destination $installer
    }
    if (Test-Path -LiteralPath $pythonDir) {
        Remove-Item -LiteralPath $pythonDir -Recurse -Force
    }
    Write-Host "Installing Python $version for this user in $pythonDir ..."
    $arguments = @(
        "/quiet",
        "InstallAllUsers=0",
        "TargetDir=`"$pythonDir`"",
        "AssociateFiles=0",
        "PrependPath=0",
        "Include_launcher=0",
        "Include_test=0",
        "Include_doc=0",
        "Include_tcltk=0",
        "Include_pip=1",
        "Shortcuts=0"
    )
    $process = Start-Process -FilePath $installer -ArgumentList $arguments -Wait -PassThru
    if ($process.ExitCode -ne 0) {
        throw "The Python $version installer exited with code $($process.ExitCode)."
    }
    if (-not (Test-Path -LiteralPath $pythonExe)) {
        throw "Python $version was installed but $pythonExe was not found."
    }
    Write-Host "Using Python $pythonExe"
    return $pythonExe
}

New-Directory $InstallRoot
New-Directory $DownloadDir

$Tag = Resolve-GtkTag -Requested $GtkVersion
Install-CairoRuntime -Tag $Tag
$PythonTag = Get-WheelPythonTag
Write-Host "cairo wheel Python tag: cp$PythonTag"

if ($Reinstall -and (Test-Path -LiteralPath $VenvDir)) {
    Remove-Item -LiteralPath $VenvDir -Recurse -Force
}

$venvReady = $false
if (Test-Path -LiteralPath $VenvPython) {
    if (Test-PythonMatch -Exe $VenvPython -Tag $PythonTag) {
        $venvReady = $true
    }
}
if (-not $venvReady) {
    if (Test-Path -LiteralPath $VenvDir) {
        Write-Host "Replacing virtual environment at $VenvDir ..."
        Remove-Item -LiteralPath $VenvDir -Recurse -Force
    }
    $pythonExe = Find-CompatiblePython -Tag $PythonTag
    if (-not $pythonExe) {
        $pythonExe = Install-CompatiblePython -Tag $PythonTag
    }
    Write-Host "Creating virtual environment at $VenvDir ..."
    & $pythonExe -m venv $VenvDir
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $VenvPython)) {
        throw "Could not create the virtual environment with $pythonExe."
    }
}

$wheelDir = Join-Path $CairoDir "wheels"
Write-Host "Installing pycairo from $wheelDir ..."
& $VenvPython -m pip install --disable-pip-version-check --no-index `
    "--find-links=$wheelDir" --force-reinstall pycairo
if ($LASTEXITCODE -ne 0) {
    throw "Installing the pycairo wheel failed."
}
Write-Host "Installing PySide6-Essentials ..."
& $VenvPython -m pip install --disable-pip-version-check "PySide6-Essentials>=6.8"
if ($LASTEXITCODE -ne 0) {
    throw "Installing PySide6-Essentials failed."
}

Remove-Item Env:NEO_EYES_GTK_ROOT -ErrorAction SilentlyContinue
$env:NEO_EYES_CAIRO_ROOT = $CairoDir
Write-Host "Checking cairo, Qt and the neo-eyes selfcheck ..."
& $VenvPython $EntryScript --selfcheck
if ($LASTEXITCODE -ne 0) {
    throw "neo-eyes --selfcheck failed; see the error above."
}
$probe = "import sys; sys.path.insert(0, r'$RepoRoot'); from neo.bootstrap import preload; preload([], ''); import cairo; from PySide6 import QtCore; print('  cairo', cairo.version, '| Qt', QtCore.qVersion())"
& $VenvPython -c $probe
if ($LASTEXITCODE -ne 0) {
    throw "The Qt/cairo import check failed; see the error above."
}

Write-Host ""
Write-Host "neo-eyes is ready (Qt backend, cairo renderer)."
Write-Host "  Run:      $RepoRoot\neo_eyes.cmd"
Write-Host "  Control:  $RepoRoot\neo_eyes.cmd ctl status"
Write-Host "  Startup:  $RepoRoot\neo_eyes.cmd autostart install startup"
$AppData = $env:APPDATA
if (-not $AppData) {
    $AppData = Join-Path $HOME "AppData\Roaming"
}
Write-Host "  Config:   $(Join-Path $AppData 'neo-eyes\config.toml')"
