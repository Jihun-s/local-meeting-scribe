# Copyright (c) 2026 Jihun-s. Additional terms: see NOTICE
# SPDX-License-Identifier: GPL-3.0-or-later
# Meeting Scribe - the window and the tray icon of the Windows shell app.
#
# This file is never run as a script file. scribe_shell.pyw reads it and hands it to Windows PowerShell as text on
# standard input, after one line that sets $ScribeUrl. ASCII only: the words people see come in SCRIBE_SHELL_TEXT.
# It compiles nothing, downloads nothing and changes no setting. When the user asks for an update it runs the installed
# get.ps1 once, hidden, only to ask for the version of the latest release (SCRIBE_LATEST=1).
#
# In (environment): SCRIBE_SHELL_MODE window|tray, _DLL (WebView2 libraries), _DATA (WebView2 user data folder), _ICON,
#   _TEXT (JSON), _WHY (why there is no window, tray mode), _SHOW / _QUIT (named events), _PARENT (process id),
#   _UPDATE (the installed get.ps1; empty: do not ask, just pass the request on), _VERSION (the installed version),
#   _PAGE (the release page, opened when the latest version is not known), _APPID (the name of the app for the taskbar),
#   _SELFTEST 1, SCRIBE_SELFTEST_JS (a snippet to run in the page; its answer is reported as "probe <JSON>"),
#   SCRIBE_SELFTEST_UPDATE go|cancel|page (the button to press in the update window),
#   SCRIBE_SELFTEST_SCREENS "<scaling> <width> <height>;..." (screens to tell the window sizes for).
# Out (standard output, UTF-8): lines "@shell <word> <rest>" - ready, state <s>, show, relaunch, update, probe <json>,
#   quit, error <text>, closed. Selftest only: appid <id>, latest <v> have <v>, shown <json> (the update window), back,
#   updateclosed, outside <address>, sizes <window w h> <page w h> <smallest w h>.
# The page talks to the shell through window.webkit.messageHandlers.scribe, the same name as in the Mac app; this script
# puts that object into every document. The shell talks to the page with shellCommand('start'|'stop'|'quit').

$ErrorActionPreference = 'Stop'
$Out = New-Object IO.StreamWriter([Console]::OpenStandardOutput(), (New-Object Text.UTF8Encoding($false)))
$Out.AutoFlush = $true
function Say([string]$text) { try { $Out.WriteLine('@shell ' + $text) } catch { } }

try {
    $T = $env:SCRIBE_SHELL_TEXT | ConvertFrom-Json
    $Mode = $env:SCRIBE_SHELL_MODE
    $Selftest = $env:SCRIBE_SHELL_SELFTEST -eq '1'
    $Base = ([Uri]$ScribeUrl).GetLeftPart([UriPartial]::Authority) + '/'
    $ParentId = [int]$env:SCRIBE_SHELL_PARENT
    $global:Quitting = $false
    $global:Ready = $false        # the page has loaded
    $global:Talking = $false      # the page has told its state at least once
    $global:Busy = $false         # a recording is running
    $global:State = ''
    $global:ToldHidden = $false
    $global:Probed = $false
    $global:Ticks = 0
    $global:ReadyTick = 0
    $Form = $null
    $Web = $null
    $global:Ask = $null           # the update window
    $global:Asking = $null        # the hidden get.ps1 that looks up the latest version
    $global:AskedTick = 0
    $global:LeaveTick = 0         # Windows is signing out: end at this tick

    Add-Type -AssemblyName System.Windows.Forms, System.Drawing
    try {
        # Sharp text on scaled displays. The method is inside Windows Forms; nothing is compiled.
        $native = [Windows.Forms.Form].Assembly.GetType('System.Windows.Forms.SafeNativeMethods')
        [void]$native.GetMethod('SetProcessDPIAware', [Reflection.BindingFlags]'Static,Public,NonPublic').Invoke($null, @())
    } catch { }
    $g = [Drawing.Graphics]::FromHwnd([IntPtr]::Zero); $global:Scale = $g.DpiX / 96; $g.Dispose()   # 1 if the line above failed: Windows then does the scaling
    try {
        # A name of its own for the taskbar. Without it Windows goes by the program file, powershell.exe: its icon, in one group with
        # every other PowerShell window. Must come before the first window. The methods are inside WPF; nothing is compiled.
        Add-Type -AssemblyName PresentationFramework
        $own = [Windows.Window].Assembly.GetType('Standard.NativeMethods')
        $any = [Reflection.BindingFlags]'Static,Public,NonPublic'
        [void]$own.GetMethod('SetCurrentProcessExplicitAppUserModelID', $any).Invoke($null, @([string]$env:SCRIBE_SHELL_APPID))
        if ($Selftest) { $got = @($null); [void]$own.GetMethod('GetCurrentProcessExplicitAppUserModelID', $any).Invoke($null, $got); Say ('appid ' + $got[0]) }
    } catch { Say ('error appid: ' + $_.Exception.Message) }
    [Windows.Forms.Application]::EnableVisualStyles()

    $Icon = [Drawing.SystemIcons]::Application
    if ($env:SCRIBE_SHELL_ICON -and (Test-Path -LiteralPath $env:SCRIBE_SHELL_ICON)) { $Icon = New-Object Drawing.Icon($env:SCRIBE_SHELL_ICON) }
    $Show = New-Object Threading.EventWaitHandle($false, [Threading.EventResetMode]::AutoReset, $env:SCRIBE_SHELL_SHOW)
    $Quit = New-Object Threading.EventWaitHandle($false, [Threading.EventResetMode]::AutoReset, $env:SCRIBE_SHELL_QUIT)

    function Stop-Shell {
        if ($global:Quitting) { return }
        $global:Quitting = $true
        $Tray.Visible = $false
        [Windows.Forms.Application]::Exit()
    }

    function Open-Outside([string]$uri) {
        if ($uri -notmatch '^https?://') { return }
        if ($Selftest) { Say ('outside ' + ($uri -replace 'key=[A-Za-z0-9_-]+', 'key=...')) } else { Start-Process $uri }
    }

    function Show-Window {
        Say 'show'
        if (-not $Form) { Open-Outside $ScribeUrl; return }
        $Web.Visible = $true
        $Form.Show()
        if ($Selftest) { return }
        if ($Form.WindowState -eq [Windows.Forms.FormWindowState]::Minimized) { $Form.WindowState = [Windows.Forms.FormWindowState]::Normal }
        $Form.Activate()
    }

    function Send-Command([string]$name) {
        if ($global:Ready -and $Web) { [void]$Web.ExecuteScriptAsync("void shellCommand('" + $name + "')") }
    }

    # The page turns the border of its update button until the update screen is there. Here that is a window of its own and the page stays.
    function Stop-Turning {
        [void]$Web.ExecuteScriptAsync("document.querySelectorAll('.update-dot.busy').forEach((dot) => dot.classList.remove('busy'))")
    }

    function Start-Probe {
        if ($global:Probed) { return }
        $global:Probed = $true
        if (-not $env:SCRIBE_SELFTEST_JS) { Say 'done'; Stop-Shell; return }
        $js = "(async () => {`n" + $env:SCRIBE_SELFTEST_JS + "`n})().then(" +
              "(r) => window.chrome.webview.postMessage({ probe: JSON.stringify(r === undefined ? null : r) }), " +
              "(e) => window.chrome.webview.postMessage({ probeError: String(e) }))"
        [void]$Web.ExecuteScriptAsync($js)
    }

    function Read-State($m) {
        $state = [string]$m.state
        $global:Busy = ($state -ne 'idle')
        $ItemRecord.Text = $(if ($global:Busy) { $T.stop } else { $T.start })
        $ItemRecord.Enabled = ($global:Busy -or [bool]$m.available)
        $tip = $T.title
        if ($global:Busy) { $s = [int]$m.seconds; $tip = '{0} - {1} {2}:{3:00}' -f $T.title, $T.recording, [Math]::Floor($s / 60), ($s % 60) }
        if ($tip.Length -gt 63) { $tip = $tip.Substring(0, 63) }
        $Tray.Text = $tip
        if ($state -ne $global:State) { $global:State = $state; Say ('state ' + $state) }
        if (-not $global:Talking) { $global:Talking = $true; if ($Selftest) { Start-Probe } }
    }

    # --- the update window: is there a newer version? The app is not closed before the user presses "start" ---

    function Get-Parts([string]$text) {   # '0.10.2' -> 0,10,2 ; not a version -> nothing
        if ($text -match '^[0-9]{1,9}(\.[0-9]{1,9})*$') { return @($text.Split('.') | ForEach-Object { [int]$_ }) }
        return @()
    }

    function Test-Newer($a, $b) {
        for ($i = 0; $i -lt [Math]::Max($a.Count, $b.Count); $i++) {
            $x = 0; $y = 0
            if ($i -lt $a.Count) { $x = $a[$i] }
            if ($i -lt $b.Count) { $y = $b[$i] }
            if ($x -ne $y) { return ($x -gt $y) }
        }
        return $false
    }

    function Set-Ask($lines, $softLines, $buttons) {   # buttons: name, text; the first one is the default
        $panel = $global:Ask.Controls[0]
        $global:Ask.SuspendLayout()
        while ($panel.Controls.Count) { $old = $panel.Controls[0]; $panel.Controls.RemoveAt(0); $old.Dispose() }
        $wide = [int](430 * $global:Scale)
        $said = @()
        foreach ($part in @(@($lines | ForEach-Object { ,@($_, $false) }) + @($softLines | ForEach-Object { ,@($_, $true) }))) {
            if (-not $part[0]) { continue }
            $label = New-Object Windows.Forms.Label
            $label.AutoSize = $true
            $label.MaximumSize = New-Object Drawing.Size($wide, 0)
            $label.Margin = New-Object Windows.Forms.Padding(0, 0, 0, [int](10 * $global:Scale))
            $label.UseMnemonic = $false
            $label.Text = $part[0]
            if ($part[1]) { $label.ForeColor = [Drawing.SystemColors]::GrayText }
            $panel.Controls.Add($label)
            $said += $part[0]
        }
        $row = New-Object Windows.Forms.FlowLayoutPanel
        $row.AutoSize = $true
        $row.WrapContents = $false
        $row.Anchor = [Windows.Forms.AnchorStyles]::Right
        $row.Margin = New-Object Windows.Forms.Padding(0, [int](6 * $global:Scale), 0, 0)
        $global:Ask.AcceptButton = $null
        $global:Ask.CancelButton = $null
        foreach ($b in $buttons) {
            $button = New-Object Windows.Forms.Button
            $button.Name = $b[0]
            $button.Text = $b[1]
            $button.AutoSize = $true
            $button.Padding = New-Object Windows.Forms.Padding([int](10 * $global:Scale), [int](2 * $global:Scale), [int](10 * $global:Scale), [int](2 * $global:Scale))
            $button.Margin = New-Object Windows.Forms.Padding([int](8 * $global:Scale), 0, 0, 0)
            if ($b[0] -eq 'go') { $button.add_Click({ Invoke-Ask 'go' }) }
            elseif ($b[0] -eq 'page') { $button.add_Click({ Invoke-Ask 'page' }) }
            else { $button.add_Click({ Invoke-Ask 'cancel' }); $global:Ask.CancelButton = $button }
            $row.Controls.Add($button)
        }
        $panel.Controls.Add($row)
        $global:Ask.AcceptButton = $row.Controls[0]
        $global:Ask.ResumeLayout($true)
        [void]$row.Controls[0].Select()
        if ($Selftest) { Say ('shown ' + (@{ text = ($said -join ' '); buttons = @($buttons | ForEach-Object { $_[1] }) } | ConvertTo-Json -Compress)) }
    }

    function Stop-Asking {
        $p = $global:Asking
        $global:Asking = $null
        if ($p) { try { if (-not $p.HasExited) { $p.Kill() } } catch { }; $p.Dispose() }
    }

    function Invoke-Ask([string]$what) {
        if ($what -eq 'go') {
            if ($global:Busy) { Set-Ask @($T.updateBusy) @() @(,@('cancel', $T.close)); return }   # a recording has started since
            Say 'update'   # the parent closes the app and starts the installer
        }
        $global:Ask.Close()
        if ($what -eq 'page') { Open-Outside $env:SCRIBE_SHELL_PAGE }   # after closing: closing brings the app forward
    }

    function Start-Ask {
        if (-not $env:SCRIBE_SHELL_UPDATE -or -not $Form) { Say 'update'; return }   # run from a repository: the parent says what to do
        if ($global:Ask) { $global:Ask.Activate(); return }
        $global:Ask = New-Object Windows.Forms.Form
        $global:Ask.Text = $T.updateTitle
        $global:Ask.Icon = $Icon
        $global:Ask.Font = [Drawing.SystemFonts]::MessageBoxFont
        $global:Ask.FormBorderStyle = [Windows.Forms.FormBorderStyle]::FixedDialog
        $global:Ask.MaximizeBox = $false
        $global:Ask.MinimizeBox = $false
        $global:Ask.ShowInTaskbar = $false
        $global:Ask.AutoSize = $true
        $global:Ask.AutoSizeMode = [Windows.Forms.AutoSizeMode]::GrowAndShrink
        $global:Ask.StartPosition = [Windows.Forms.FormStartPosition]::Manual
        $panel = New-Object Windows.Forms.TableLayoutPanel
        $panel.ColumnCount = 1
        $panel.AutoSize = $true
        $panel.AutoSizeMode = [Windows.Forms.AutoSizeMode]::GrowAndShrink
        $panel.MinimumSize = New-Object Drawing.Size([int](470 * $global:Scale), 0)
        $panel.Padding = New-Object Windows.Forms.Padding([int](20 * $global:Scale))
        $global:Ask.Controls.Add($panel)
        # Go back to the app window first. Windows Forms cuts the tie to the owner before it destroys a window, and Windows then
        # brings forward whatever was used before the app.
        $global:Ask.add_FormClosing({ if (-not $global:Quitting) { $Form.Activate(); if ($Selftest) { Say 'back' } } })
        $global:Ask.add_FormClosed({ Stop-Asking; $global:Ask = $null; if ($Selftest) { Say 'updateclosed' } })
        if ($global:Busy) { Set-Ask @($T.updateBusy) @() @(,@('cancel', $T.close)) }
        else {
            Set-Ask @($T.updateChecking) @() @(,@('cancel', $T.cancel))
            $global:AskedTick = $global:Ticks
            try {
                $start = New-Object Diagnostics.ProcessStartInfo
                $start.FileName = Join-Path $PSHOME 'powershell.exe'
                $start.Arguments = '-NoProfile -NonInteractive -Command "iex (Get-Content -Raw -LiteralPath $env:SCRIBE_SHELL_UPDATE)"'
                $start.UseShellExecute = $false
                $start.CreateNoWindow = $true
                $start.RedirectStandardOutput = $true
                $start.EnvironmentVariables['SCRIBE_LATEST'] = '1'
                $global:Asking = [Diagnostics.Process]::Start($start)
            } catch { Say ('error update: ' + $_.Exception.Message); Show-Latest '' }
        }
        $global:Ask.Location = New-Object Drawing.Point([int]($Form.Left + ($Form.Width - $global:Ask.Width) / 2), [int]($Form.Top + $Form.Height / 4))
        $global:Ask.Show($Form)
    }

    function Show-Latest([string]$latest) {   # the answer: a newer version, already the latest, or not known
        $have = [string]$env:SCRIBE_SHELL_VERSION
        $there = @(Get-Parts $latest)
        $here = @(Get-Parts $have)
        if ($Selftest) { Say ('latest {0} have {1}' -f $(if ($there.Count) { $latest } else { 'unknown' }), $(if ($here.Count) { $have } else { 'unknown' })) }
        if ($there.Count -and $here.Count -and -not (Test-Newer $there $here)) {
            Set-Ask @($T.updateCurrent -f $have) @($T.updateAgain) @(@('cancel', $T.close), @('go', $T.reinstall))
        } elseif (-not $there.Count) {   # nothing is installed blindly: the user looks at the release page
            Set-Ask @($T.updateUnknown, $(if ($here.Count) { $T.updateHave -f $have })) @() @(@('page', $T.updatePage), @('cancel', $T.close))
        } else {
            $news = if ($here.Count) { $T.updateNewer -f $latest, $have } else { $T.updateNewerOnly -f $latest }
            Set-Ask @($news, $T.updateIntro) @($T.updateNote) @(@('go', $T.updateStart), @('cancel', $T.cancel))
        }
        if ($Selftest -and $env:SCRIBE_SELFTEST_UPDATE) { Invoke-Ask $env:SCRIBE_SELFTEST_UPDATE }
    }

    function Read-Asking {   # from the timer: has the hidden get.ps1 answered?
        $p = $global:Asking
        if (-not $p) { return }
        $late = ($global:Ticks - $global:AskedTick) -gt 66   # about 20 seconds
        if (-not $p.HasExited -and -not $late) { return }
        $latest = ''
        if ($p.HasExited -and $p.ExitCode -eq 0) { $latest = $p.StandardOutput.ReadToEnd().Trim() }
        Stop-Asking
        Show-Latest $latest
    }

    # --- the tray icon ---
    $Tray = New-Object Windows.Forms.NotifyIcon
    $Tray.Icon = $Icon
    $Tray.Text = $T.title
    $Menu = New-Object Windows.Forms.ContextMenuStrip
    $ItemOpen = $Menu.Items.Add($(if ($Mode -eq 'window') { $T.open } else { $T.browser }))
    $ItemRecord = $Menu.Items.Add($T.start)
    [void]$Menu.Items.Add('-')
    $ItemQuit = $Menu.Items.Add($T.quit)
    $ItemRecord.Enabled = $false
    $ItemRecord.Visible = ($Mode -eq 'window')
    $ItemOpen.add_Click({ Show-Window })
    $ItemRecord.add_Click({ if ($global:Busy) { Send-Command 'stop' } else { Send-Command 'start' } })
    $ItemQuit.add_Click({
        # The page decides (it asks first when something is running) and stops the server; the parent then closes this window.
        if ($global:Talking) { Show-Window; Send-Command 'quit' } else { Say 'quit'; Stop-Shell }
    })
    $Tray.ContextMenuStrip = $Menu
    $Tray.add_MouseClick({ param($s, $e) if ($e.Button -eq [Windows.Forms.MouseButtons]::Left) { Show-Window } })
    $Tray.Visible = (-not $Selftest)

    # --- the window ---

    # 1180 x 800 for the page and 640 x 480 for the smallest window are sizes on an unscaled display. Neither is larger than the
    # screen without the taskbar. $frame: what the borders and the title take. Gives width, height, smallest width, smallest height.
    function Get-WindowSizes([double]$scale, [Drawing.Size]$screen, [Drawing.Size]$frame) {
        [Math]::Min([int](1180 * $scale) + $frame.Width, $screen.Width)
        [Math]::Min([int](800 * $scale) + $frame.Height, $screen.Height)
        [Math]::Min([int](640 * $scale), $screen.Width)
        [Math]::Min([int](480 * $scale), $screen.Height)
    }

    if ($Mode -eq 'window') {
        Add-Type -Path (Join-Path $env:SCRIBE_SHELL_DLL 'Microsoft.Web.WebView2.Core.dll')
        Add-Type -Path (Join-Path $env:SCRIBE_SHELL_DLL 'Microsoft.Web.WebView2.WinForms.dll')
        [Microsoft.Web.WebView2.Core.CoreWebView2Environment]::SetLoaderDllFolderPath($env:SCRIBE_SHELL_DLL)

        $Form = New-Object Windows.Forms.Form
        $Form.Text = $T.title
        $Form.Icon = $Icon
        $frame = [Drawing.Size]::Subtract($Form.Size, $Form.ClientSize)
        $screen = [Windows.Forms.Screen]::FromPoint([Windows.Forms.Cursor]::Position).WorkingArea.Size   # CenterScreen goes by the pointer too
        $sizes = Get-WindowSizes $global:Scale $screen $frame
        $Form.Size = New-Object Drawing.Size($sizes[0], $sizes[1])
        $Form.MinimumSize = New-Object Drawing.Size($sizes[2], $sizes[3])
        if ($Selftest -and $env:SCRIBE_SELFTEST_SCREENS) {
            foreach ($one in $env:SCRIBE_SELFTEST_SCREENS.Split(';')) {
                $told = $one.Split(' ')
                $sizes = Get-WindowSizes $told[0] (New-Object Drawing.Size($told[1], $told[2])) $frame
                Say ('sizes {0} {1} {2} {3} {4} {5}' -f $sizes[0], $sizes[1], ($sizes[0] - $frame.Width), ($sizes[1] - $frame.Height), $sizes[2], $sizes[3])
            }
        }
        $Form.StartPosition = [Windows.Forms.FormStartPosition]::CenterScreen
        if ($Selftest) {   # out of sight, and not on the taskbar
            $Form.StartPosition = [Windows.Forms.FormStartPosition]::Manual
            $Form.Location = New-Object Drawing.Point(-30000, -30000)
            $Form.ShowInTaskbar = $false
        }
        $Web = New-Object Microsoft.Web.WebView2.WinForms.WebView2
        $Web.Dock = [Windows.Forms.DockStyle]::Fill
        $props = New-Object Microsoft.Web.WebView2.WinForms.CoreWebView2CreationProperties
        $props.UserDataFolder = $env:SCRIBE_SHELL_DATA
        $Web.CreationProperties = $props
        $Form.Controls.Add($Web)

        $Web.add_CoreWebView2InitializationCompleted({ param($s, $e)
            try {
                if (-not $e.IsSuccess) { Say ('error webview: ' + $e.InitializationException.Message); Stop-Shell; return }
                $core = $Web.CoreWebView2
                $core.Settings.AreDevToolsEnabled = $false
                $core.Settings.IsStatusBarEnabled = $false
                # SmartScreen would ask Microsoft about the addresses this window opens. It only ever shows this program's own page (see NavigationStarting).
                try { $core.Settings.IsReputationCheckingRequired = $false } catch { }   # an old runtime does not know it
                [void]$core.AddScriptToExecuteOnDocumentCreatedAsync(
                    'window.webkit = { messageHandlers: { scribe: { postMessage: (m) => window.chrome.webview.postMessage(m) } } };')
                $core.add_PermissionRequested({ param($s2, $a) $a.State = [Microsoft.Web.WebView2.Core.CoreWebView2PermissionState]::Deny })
                $core.add_NewWindowRequested({ param($s2, $a) $a.Handled = $true; Open-Outside $a.Uri })
                $core.add_NavigationStarting({ param($s2, $a)
                    if (-not $a.Uri.StartsWith($Base)) { $a.Cancel = $true; Open-Outside $a.Uri }
                })
                $core.add_NavigationCompleted({ param($s2, $a)
                    if ($a.IsSuccess) {
                        if (-not $global:Ready) { $global:Ready = $true; $global:ReadyTick = $global:Ticks; Say 'ready' }
                    } elseif (-not $global:Ready) { Say ('error page: ' + $a.WebErrorStatus) }
                })
                $core.add_WebMessageReceived({ param($s2, $a)
                    try {
                        if (-not $a.Source.StartsWith($Base)) { return }
                        $m = $a.WebMessageAsJson | ConvertFrom-Json
                        $names = @($m.PSObject.Properties.Name)
                        if ($names -contains 'probe') { if ($Selftest) { Say ('probe ' + $m.probe); Stop-Shell } }
                        elseif ($names -contains 'probeError') { if ($Selftest) { Say ('error probe: ' + $m.probeError); Stop-Shell } }
                        elseif ($names -contains 'command') { if ($m.command -eq 'relaunch') { Say 'relaunch' } elseif ($m.command -eq 'update') { Start-Ask; Stop-Turning } }
                        elseif ($names -contains 'state') { Read-State $m }
                    } catch { Say ('error message: ' + $_.Exception.Message) }
                })
                $core.Navigate($ScribeUrl)
            } catch { Say ('error setup: ' + $_.Exception.Message); Stop-Shell }
        })
        $Form.add_Shown({ [void]$Web.EnsureCoreWebView2Async($null) })
        $Form.add_FormClosing({ param($s, $e)
            if (-not $global:Quitting -and $e.CloseReason -eq [Windows.Forms.CloseReason]::UserClosing) {
                $e.Cancel = $true   # the close button hides the window; a recording goes on
                $Web.Visible = $false   # first: hiding the form alone does not tell the page, and its sound check would keep the microphone
                $Form.Hide()
                if (-not $global:ToldHidden) { $global:ToldHidden = $true; $Tray.ShowBalloonTip(5000, $T.title, $T.hidden, [Windows.Forms.ToolTipIcon]::Info) }
            } elseif (-not $global:Quitting) {
                # Closed from outside (Task Manager, Windows shutting down): the whole app ends, and the parent lets the server finish a recording.
                Say 'quit'
                # Windows asks every window before it signs out. One that goes away in between counts as a no, so all of them stay until they have answered.
                if ($e.CloseReason -eq [Windows.Forms.CloseReason]::WindowsShutDown) { $global:LeaveTick = $global:Ticks + 4 } else { Stop-Shell }
            }
        })
    }

    # --- what the parent asks, and whether it is still there ---
    $Timer = New-Object Windows.Forms.Timer
    $Timer.Interval = 300
    $Timer.add_Tick({
        try {
            $global:Ticks++
            if ($Quit.WaitOne(0) -or ($global:LeaveTick -and $global:Ticks -ge $global:LeaveTick)) { Stop-Shell; return }
            if ($Show.WaitOne(0)) { Show-Window }
            Read-Asking
            if ($global:Ticks % 10 -eq 0 -and -not (Get-Process -Id $ParentId -ErrorAction SilentlyContinue)) { Stop-Shell; return }
            if ($Selftest -and $global:Ready -and -not $global:Probed -and ($global:Ticks - $global:ReadyTick) -gt 20) { Start-Probe }
        } catch { Say ('error timer: ' + $_.Exception.Message) }
    })
    $Timer.Start()

    if ($Form) { $Form.Show() }
    else {
        Say 'ready'
        if ($Selftest) { Say 'done'; $global:Quitting = $true }
        else {
            Open-Outside $ScribeUrl
            if ($env:SCRIBE_SHELL_WHY) { $Tray.ShowBalloonTip(8000, $T.title, $env:SCRIBE_SHELL_WHY, [Windows.Forms.ToolTipIcon]::Info) }
        }
    }
    if (-not $global:Quitting) { [Windows.Forms.Application]::Run() }
    $Tray.Visible = $false
    $Tray.Dispose()
    Say 'closed'
} catch {
    Say ('error ' + $_.Exception.Message)
    exit 1
}
