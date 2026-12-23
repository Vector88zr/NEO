# Native Windows setup for neo-eyes: GTK 4 runtime, PyGObject, pycairo, venv.
#
# Run from the repository root with:
#
#     install_windows.cmd
#
# or directly:
#
#     powershell -ExecutionPolicy Bypass -File tools\install_windows.ps1
#
# It needs no MSYS2 shell and no administrator rights.  The GTK 4 runtime
# comes from the official gvsbuild GTK4 zip and is extracted to
# %LOCALAPPDATA%\neo-eyes\gtk4.  If no installed 64-bit CPython matches the
# PyGObject wheel bundled with that runtime, the matching python.org version
# is downloaded and installed for the current user under
# %LOCALAPPDATA%\neo-eyes\python-<tag>.  A .venv in the checkout receives the
# wheels; afterwards neo_eyes.cmd runs from cmd.exe, PowerShell or Explorer.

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
$GtkDir = Join-Path $InstallRoot "gtk4"
$DownloadDir = Join-Path $InstallRoot "downloads"
$VenvDir = Join-Path $RepoRoot ".venv"
$VenvPython = Join-Path $VenvDir "Scripts\python.exe"

$PINNED_VERSION = "2026.12.0"
$PINNED_SHA256 = "f79c14dd320d1afd62baf2652d62ee96a589a418b43ed4f3772c70fc9df92610"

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

function Install-GtkRuntime {
    param([string]$Tag)
    $ready = (Test-Path -LiteralPath (Join-Path $GtkDir "bin\gtk-4-1.dll")) -and `
             (Test-Path -LiteralPath (Join-Path $GtkDir "lib\girepository-1.0\Gtk-4.0.typelib"))
    if ($ready -and -not $Reinstall) {
        Write-Host "GTK 4 runtime already present: $GtkDir"
        return
    }
    if ($Reinstall -and (Test-Path -LiteralPath $GtkDir)) {
        Remove-Item -LiteralPath $GtkDir -Recurse -Force
    }

    $asset = "GTK4_Gvsbuild_${Tag}_x64.zip"
    $archivePath = $GtkArchive
    if ($archivePath) {
        if (-not (Test-Path -LiteralPath $archivePath)) {
            throw "GTK archive not found: $archivePath"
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
                throw "GTK archive checksum mismatch for $asset (got $hash)."
            }
        }
        $archivePath = $cached
    }

    Write-Host "Extracting GTK 4 runtime to $GtkDir ..."
    $tempDir = "$GtkDir.tmp-" + [guid]::NewGuid().ToString("N")
    New-Directory $tempDir
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    try {
        [System.IO.Compression.ZipFile]::ExtractToDirectory($archivePath, $tempDir)
        $gtkDll = Join-Path $tempDir "bin\gtk-4-1.dll"
        if (-not (Test-Path -LiteralPath $gtkDll)) {
            throw "The archive does not look like a gvsbuild GTK4 runtime (no bin\gtk-4-1.dll)."
        }
        if (Test-Path -LiteralPath $GtkDir) {
            Remove-Item -LiteralPath $GtkDir -Recurse -Force
        }
        Move-Item -LiteralPath $tempDir -Destination $GtkDir
    } catch {
        if (Test-Path -LiteralPath $tempDir) {
            Remove-Item -LiteralPath $tempDir -Recurse -Force
        }
        throw
    }
    Set-Content -LiteralPath (Join-Path $GtkDir ".neo-eyes-gvsbuild") -Value $Tag -Encoding ASCII
}

function Get-WheelPythonTag {
    $wheelsDir = Join-Path $GtkDir "wheels"
    $wheel = Get-ChildItem -LiteralPath $wheelsDir -Filter "pygobject-*-win_amd64.whl" `
        -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $wheel) {
        throw "No PyGObject Windows wheel found in $wheelsDir."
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
            throw "The Python at $Python is not 64-bit CPython cp$Tag, which the GTK runtime wheels need."
        }
        Write-Host "Using Python $found"
        return $found
    }
    $major = [int]($Tag.Substring(0, 1))
    $minor = $Tag.Substring(1)
    $version = "$major.$minor"
    $localPython = Join-Path $InstallRoot ("python-" + $Tag) "python.exe"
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

    $pythonDir = Join-Path $InstallRoot ("python-" + $Tag)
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
Install-GtkRuntime -Tag $Tag
$PythonTag = Get-WheelPythonTag
Write-Host "GTK runtime wheel tag: cp$PythonTag"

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

$wheelDir = Join-Path $GtkDir "wheels"
Write-Host "Installing PyGObject and pycairo from $wheelDir ..."
& $VenvPython -m pip install --disable-pip-version-check --no-index `
    "--find-links=$wheelDir" --force-reinstall pygobject pycairo
if ($LASTEXITCODE -ne 0) {
    throw "Installing the PyGObject/pycairo wheels failed."
}

$env:NEO_EYES_GTK_ROOT = $GtkDir
Write-Host "Checking GTK 4 and the neo-eyes selfcheck ..."
& $VenvPython $EntryScript --selfcheck
if ($LASTEXITCODE -ne 0) {
    throw "neo-eyes --selfcheck failed; see the error above."
}

Write-Host ""
Write-Host "neo-eyes is ready."
Write-Host "  Run:      $RepoRoot\neo_eyes.cmd"
Write-Host "  Control:  $RepoRoot\neo_eyes.cmd ctl status"
Write-Host "  Startup:  $RepoRoot\neo_eyes.cmd autostart install startup"
$AppData = $env:APPDATA
if (-not $AppData) {
    $AppData = Join-Path $HOME "AppData\Roaming"
}
Write-Host "  Config:   $(Join-Path $AppData 'neo-eyes\config.toml')"
