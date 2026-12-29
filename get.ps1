# Meeting Scribe (local-meeting-scribe): install or update on Windows, in one line.
# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE in the repository.
# SPDX-License-Identifier: GPL-3.0-or-later
# Official page: https://github.com/Jihun-s/local-meeting-scribe
#
#   powershell -c "irm https://github.com/Jihun-s/local-meeting-scribe/releases/latest/download/get.ps1 | iex"
#
# ASCII only. This text is piped into iex, and Windows PowerShell 5.1 misreads anything else.
# The Korean messages are the \u escapes in the JSON below (ConvertFrom-Json turns them back into text).
# To change one: python -c "import json; print(json.dumps('...'))"
#
# What it does: checks the PC, fetches the bundle and checks its hash, unpacks it into <program>\.incoming,
# fetches a private Python (the signed python.org build, from nuget.org) into <program>\.tools\python,
# and hands over to tools\win\install.py. Running it again updates.
# What it never does: ask for administrator rights, touch PATH, the registry, the execution policy or any
# security setting, look for or run a Python that is already on the PC, or remove the "from the web" mark.
#
# Environment: SCRIBE_DIR (program folder), SCRIBE_ARGS (options for install.py, e.g. "--no-models --no-open"),
#   SCRIBE_BASE_URL, SCRIBE_PACKAGE (a local bundle zip; its .sha256 beside it), SCRIBE_PYTHON_PACKAGE (a local
#   python nupkg), SCRIBE_PYTHON (use this python.exe and fetch none), SCRIBE_FROM_APP=1 (the app asked for it),
#   SCRIBE_LATEST=1 (install nothing: write the version of the latest release, or nothing and LASTEXITCODE 1 when it
#   is not known; the app asks this before an update), SCRIBE_RELEASES (the address of the releases, for tests).

function Get-LatestMeetingScribe {
    # From where releases/latest points (.../tag/v<version>). Not the API: no sign-in, no rate limit. A private repository answers 404.
    $found = ''
    try {
        if ($env:SCRIBE_PACKAGE) {
            if (Test-Path -LiteralPath $env:SCRIBE_PACKAGE -PathType Leaf) {
                Add-Type -AssemblyName System.IO.Compression, System.IO.Compression.FileSystem
                $zip = [IO.Compression.ZipFile]::OpenRead((Resolve-Path -LiteralPath $env:SCRIBE_PACKAGE).ProviderPath)
                try {
                    $entry = $zip.GetEntry('VERSION')
                    if ($entry) { $reader = New-Object IO.StreamReader($entry.Open()); $found = $reader.ReadToEnd().Trim(); $reader.Dispose() }
                } finally { $zip.Dispose() }
            }
        } elseif (-not $env:SCRIBE_BASE_URL) {
            $releases = if ($env:SCRIBE_RELEASES) { $env:SCRIBE_RELEASES.TrimEnd('/') } else { 'https://github.com/Jihun-s/local-meeting-scribe/releases' }
            [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
            $at = [Uri]($releases + '/latest')
            for ($i = 0; $at -and $i -lt 5; $i++) {   # a repository that was renamed first points to releases/latest under its new name
                $ask = [Net.WebRequest]::Create($at)
                $ask.Method = 'HEAD'
                $ask.AllowAutoRedirect = $false
                $ask.Timeout = 10000
                $answer = $ask.GetResponse()
                try { $to = [string]$answer.Headers['Location'] } finally { $answer.Close() }
                if ($to -match '/tag/v([^/]+)$') { $found = $Matches[1]; break }
                $at = if ($to) { New-Object Uri($at, $to) }
            }
        }
    } catch { $found = '' }
    if ($found -match '^[0-9]+(\.[0-9]+)*$') { $found } else { $global:LASTEXITCODE = 1 }
}

function Install-MeetingScribe {
    $ErrorActionPreference = 'Stop'   # local to this function
    $ProgressPreference = 'SilentlyContinue'
    $T = ConvertFrom-Json @'
{
  "start": "Meeting Scribe\ub97c \uc124\uce58\ud569\ub2c8\ub2e4 \u2192",
  "arch": "64\ube44\ud2b8(x64) Windows\uc5d0\uc11c\ub9cc \uc124\uce58\ud560 \uc218 \uc788\uc2b5\ub2c8\ub2e4.",
  "os": "Windows 10 (1809) \uc774\uc0c1\uc774 \ud544\uc694\ud569\ub2c8\ub2e4.",
  "ps": "Windows PowerShell 5.1 \uc774\uc0c1\uc774 \ud544\uc694\ud569\ub2c8\ub2e4.",
  "git": "\uc774 \ud3f4\ub354\ub294 git \uc800\uc7a5\uc18c\uc785\ub2c8\ub2e4. git \uc800\uc7a5\uc18c\uc5d0\ub294 \uc124\uce58\ud558\uc9c0 \uc54a\uc2b5\ub2c8\ub2e4. \uc5c5\ub370\uc774\ud2b8\ud558\ub824\uba74 git pull\uc744 \uc2e4\ud589\ud558\uc138\uc694:",
  "other": "\ub2e4\ub978 \ud30c\uc77c\uc774 \ub4e4\uc5b4 \uc788\ub294 \ud3f4\ub354\uc785\ub2c8\ub2e4. \ube48 \ud3f4\ub354\ub098 \uc774 \ud504\ub85c\uadf8\ub7a8\uc774 \uc774\ubbf8 \uc124\uce58\ub41c \ud3f4\ub354\ub97c \uc9c0\uc815\ud558\uc138\uc694(SCRIBE_DIR):",
  "running": "\uc571\uc774 \ucf1c\uc838 \uc788\uc2b5\ub2c8\ub2e4. \uc54c\ub9bc \uc601\uc5ed\uc758 \uc544\uc774\ucf58\uc744 \uc624\ub978\ucabd \ud074\ub9ad\ud574 \u300c\ub05d\ub0b4\uae30\u300d\ub97c \ub204\ub978 \ub4a4 \ub2e4\uc2dc \uc2e4\ud589\ud558\uc138\uc694.",
  "fetch": "\ub0b4\ub824\ubc1b\ub294 \uc911:",
  "nofetch": "\ub0b4\ub824\ubc1b\uc9c0 \ubabb\ud588\uc2b5\ub2c8\ub2e4:",
  "badhash": "\ub0b4\ub824\ubc1b\uc740 \ud30c\uc77c\uc774 \uc6d0\ubcf8\uacfc \ub2e4\ub985\ub2c8\ub2e4(\uccb4\ud06c\uc12c\uc774 \ub9de\uc9c0 \uc54a\uc2b5\ub2c8\ub2e4). \uc544\ubb34\uac83\ub3c4 \uc124\uce58\ud558\uc9c0 \uc54a\uc558\uc2b5\ub2c8\ub2e4:",
  "notbundle": "\ub0b4\ub824\ubc1b\uc740 \ud30c\uc77c\uc774 \uc774 \ud504\ub85c\uadf8\ub7a8\uc758 Windows\uc6a9 \uc124\uce58 \ud30c\uc77c\uc774 \uc544\ub2d9\ub2c8\ub2e4. \uc544\ubb34\uac83\ub3c4 \uc124\uce58\ud558\uc9c0 \uc54a\uc558\uc2b5\ub2c8\ub2e4.",
  "python": "Python\uc744 \ub0b4\ub824\ubc1b\uc2b5\ub2c8\ub2e4(python.org \ubc84\uc804, \uc57d 15MB). \uc774 \ud504\ub85c\uadf8\ub7a8\uc5d0\uc11c\ub9cc \uc0ac\uc6a9\ud569\ub2c8\ub2e4:",
  "badsign": "\ub0b4\ub824\ubc1b\uc740 Python\uc758 \uc11c\uba85\uc774 \uc62c\ubc14\ub974\uc9c0 \uc54a\uc544 \uc0ac\uc6a9\ud558\uc9c0 \uc54a\uc2b5\ub2c8\ub2e4. \uc544\ubb34\uac83\ub3c4 \uc124\uce58\ud558\uc9c0 \uc54a\uc558\uc2b5\ub2c8\ub2e4.",
  "nopython": "SCRIBE_PYTHON\uc5d0 \uc9c0\uc815\ud55c Python\uc774 \uc5c6\uc2b5\ub2c8\ub2e4:",
  "failed": "\uc124\uce58\uac00 \ub05d\ub098\uc9c0 \uc54a\uc558\uc2b5\ub2c8\ub2e4. \uc704\uc758 \ub0b4\uc6a9\uc744 \ud655\uc778\ud558\uc138\uc694."
}
'@
    $App = 'local-meeting-scribe'
    $Zip = 'local-meeting-scribe-win-x64.zip'
    $Releases = if ($env:SCRIBE_RELEASES) { $env:SCRIBE_RELEASES.TrimEnd('/') } else { 'https://github.com/Jihun-s/local-meeting-scribe/releases' }
    $Base = if ($env:SCRIBE_BASE_URL) { $env:SCRIBE_BASE_URL.TrimEnd('/') } else { $Releases + '/latest/download' }
    function Stop-Here([string]$text) { Write-Host ('[install] ' + $text); $global:LASTEXITCODE = 1 }
    function Get-Sha256([string]$path) { return (Get-FileHash -Algorithm SHA256 -LiteralPath $path).Hash.ToLower() }
    function Get-Remote([string]$address, [string]$target) {
        Write-Host ('  ' + $T.fetch + ' ' + $address)
        try { Invoke-WebRequest -UseBasicParsing -Uri $address -OutFile $target; return $true } catch { Write-Host ('  ' + $T.nofetch + ' ' + $address + ' (' + $_.Exception.Message + ')'); return $false }
    }

    # 1. The PC
    $arch = if ($env:PROCESSOR_ARCHITEW6432) { $env:PROCESSOR_ARCHITEW6432 } else { $env:PROCESSOR_ARCHITECTURE }
    if ($arch -ne 'AMD64') { Stop-Here $T.arch; return }
    if ([Environment]::OSVersion.Version.Major -lt 10 -or [Environment]::OSVersion.Version.Build -lt 17763) { Stop-Here $T.os; return }
    if ($PSVersionTable.PSVersion -lt [Version]'5.1') { Stop-Here $T.ps; return }
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12

    # 2. The program folder
    $Dir = if ($env:SCRIBE_DIR) { $env:SCRIBE_DIR } else { Join-Path $env:LOCALAPPDATA $App }
    $Dir = [IO.Path]::GetFullPath($Dir)
    if (Test-Path -LiteralPath (Join-Path $Dir '.git')) { Stop-Here ($T.git + ' ' + $Dir); return }
    if (Test-Path -LiteralPath $Dir) {
        $ours = (Test-Path -LiteralPath (Join-Path $Dir 'VERSION')) -and (Test-Path -LiteralPath (Join-Path $Dir 'scribe\cli.py'))
        $else = @(Get-ChildItem -LiteralPath $Dir -Force | Where-Object { @('.venv', '.tools', '.incoming', 'Cache') -notcontains $_.Name })
        if (-not $ours -and $else.Count -gt 0) { Stop-Here ($T.other + ' ' + $Dir); return }
    }
    $name = 'Local\' + $(if ($env:SCRIBE_SHELL_NAME) { $env:SCRIBE_SHELL_NAME } else { $App }) + '-shell'
    $wait = if ($env:SCRIBE_FROM_APP -eq '1') { 60 } else { 0 }   # the app closes itself after asking for an update
    for ($i = 0; ; $i++) {
        $mutex = $null
        if (-not [Threading.Mutex]::TryOpenExisting($name, [ref]$mutex)) { break }
        $mutex.Dispose()
        if ($i -ge $wait) { Stop-Here $T.running; return }
        Start-Sleep -Milliseconds 500
    }
    Write-Host ($T.start + ' ' + $Dir)

    $Work = Join-Path $Dir '.incoming'
    if (Test-Path -LiteralPath $Work) { Remove-Item -LiteralPath $Work -Recurse -Force }
    New-Item -ItemType Directory -Force -Path $Work | Out-Null
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    try {
        # 3. The bundle
        $package = $env:SCRIBE_PACKAGE
        if (-not $package) {
            $package = Join-Path $Work $Zip
            if (-not (Get-Remote ($Base + '/' + $Zip) $package)) { $global:LASTEXITCODE = 1; return }
            if (-not (Get-Remote ($Base + '/' + $Zip + '.sha256') ($package + '.sha256'))) { $global:LASTEXITCODE = 1; return }
        }
        if (-not ((Test-Path -LiteralPath $package) -and (Test-Path -LiteralPath ($package + '.sha256')))) { Stop-Here ($T.nofetch + ' ' + $package); return }
        $wanted = ((Get-Content -LiteralPath ($package + '.sha256') -TotalCount 1) -split '\s+')[0].ToLower()
        if ((Get-Sha256 $package) -ne $wanted) { Stop-Here ($T.badhash + ' ' + $package); return }
        $Bundle = Join-Path $Work 'bundle'
        try { [IO.Compression.ZipFile]::ExtractToDirectory($package, $Bundle) } catch { Stop-Here $T.notbundle; return }
        $installer = Join-Path $Bundle 'tools\win\install.py'
        $pinFile = Join-Path $Bundle 'tools\win\pins.json'
        if (-not ((Test-Path -LiteralPath $installer) -and (Test-Path -LiteralPath $pinFile))) { Stop-Here $T.notbundle; return }

        # 4. Python: a private copy of the pinned python.org build. Nothing on the PC is looked for or run.
        $Py = $env:SCRIBE_PYTHON
        if ($Py) {
            if (-not (Test-Path -LiteralPath $Py)) { Stop-Here ($T.nopython + ' ' + $Py); return }
        } else {
            $pin = (Get-Content -Raw -LiteralPath $pinFile | ConvertFrom-Json).python
            $PyDir = Join-Path $Dir '.tools\python'
            $Py = Join-Path $PyDir 'python.exe'
            $mark = Join-Path $PyDir 'scribe-python-version.txt'
            $have = (Test-Path -LiteralPath $Py) -and (Test-Path -LiteralPath $mark) -and ((Get-Content -Raw -LiteralPath $mark).Trim() -eq $pin.version)
            if (-not $have) {
                Write-Host ($T.python + ' ' + $pin.version)
                $nupkg = $env:SCRIBE_PYTHON_PACKAGE
                if (-not $nupkg) {
                    $nupkg = Join-Path $Work 'python.nupkg'
                    $address = 'https://api.nuget.org/v3-flatcontainer/python/' + $pin.version + '/python.' + $pin.version + '.nupkg'
                    if (-not (Get-Remote $address $nupkg)) { $global:LASTEXITCODE = 1; return }
                }
                if (-not (Test-Path -LiteralPath $nupkg)) { Stop-Here ($T.nofetch + ' ' + $nupkg); return }
                if ((Get-Sha256 $nupkg) -ne $pin.sha256.ToLower()) { Stop-Here ($T.badhash + ' ' + $nupkg); return }
                $unpacked = Join-Path $Work 'python'
                try { [IO.Compression.ZipFile]::ExtractToDirectory($nupkg, $unpacked) } catch { Stop-Here ($T.badhash + ' ' + $nupkg); return }
                $signature = Get-AuthenticodeSignature -LiteralPath (Join-Path $unpacked 'tools\python.exe')
                if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Subject -notlike '*Python Software Foundation*') { Stop-Here $T.badsign; return }
                if (Test-Path -LiteralPath $PyDir) { Remove-Item -LiteralPath $PyDir -Recurse -Force }
                New-Item -ItemType Directory -Force -Path (Split-Path -Parent $PyDir) | Out-Null
                Move-Item -LiteralPath (Join-Path $unpacked 'tools') -Destination $PyDir
                Set-Content -LiteralPath $mark -Value $pin.version -Encoding ASCII
            }
        }

        # 5. The rest is install.py's
        $more = @()
        if ($env:SCRIBE_ARGS) { $more = @($env:SCRIBE_ARGS -split '\s+' | Where-Object { $_ }) }
        & $Py -I -X utf8 $installer --from $Bundle --dir $Dir @more
        if ($LASTEXITCODE -ne 0) { Write-Host ('[install] ' + $T.failed) }
    } finally {
        Remove-Item -LiteralPath $Work -Recurse -Force -ErrorAction SilentlyContinue
    }
}

# Not captured and no 'exit': install.py writes straight to the console, and a PowerShell window this was pasted into stays open.
$global:LASTEXITCODE = 0
if ($env:SCRIBE_LATEST -eq '1') { Get-LatestMeetingScribe } else { Install-MeetingScribe }
