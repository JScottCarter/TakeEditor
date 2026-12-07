# The review, in a window: what it will do, how far it is, what would be sent, and a Send and a Don't send button.
# Nothing is sent to any AI before Send is clicked. The work itself is review_run.py (--gui); this only shows it.
#   powershell -ExecutionPolicy Bypass -File review_window.ps1 "<edit folder>" [-Take <take name>]
# -Take says which take when the folder holds the videos of more than one (the Teleprompter passes the one picked).
# -Test y|n and -Shot <file base> are for checking the window without a person: it clicks for you and saves pictures.
param([Parameter(Mandatory = $true)][string]$Edit, [string]$Take = "", [string]$Test = "", [string]$Shot = "")
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
try { Add-Type -Namespace TakeEditor -Name Dpi -MemberDefinition '[DllImport("user32.dll")] public static extern bool SetProcessDPIAware();'; [void][TakeEditor.Dpi]::SetProcessDPIAware() } catch {}
[Windows.Forms.Application]::EnableVisualStyles()

$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$Edit = (Resolve-Path -LiteralPath $Edit).Path.TrimEnd("\")
$py = @((Join-Path $here "..\Blender\tts\.venv\Scripts\python.exe"), (Join-Path $here "tts\.venv\Scripts\python.exe")) | Where-Object { Test-Path $_ } | Select-Object -First 1
$workDir = Join-Path $env:LOCALAPPDATA "TakeEditor\work"
New-Item -ItemType Directory -Force $workDir | Out-Null
$logFile = Join-Path $workDir ("review_window_{0}.log" -f [guid]::NewGuid().ToString("N").Substring(0, 8))

$ink = [Drawing.Color]::FromArgb(30, 34, 38); $dim = [Drawing.Color]::FromArgb(105, 112, 120)
$coral = [Drawing.Color]::FromArgb(196, 68, 40); $green = [Drawing.Color]::FromArgb(20, 120, 80)
function New-Text($text, $size, $bold, $color) {
    $l = New-Object Windows.Forms.Label
    $l.Text = $text; $l.AutoSize = $true; $l.Dock = "Fill"; $l.ForeColor = $color
    $style = [Drawing.FontStyle]::Regular; if ($bold) { $style = [Drawing.FontStyle]::Bold }
    $l.Font = New-Object Drawing.Font("Segoe UI", $size, $style); $l.Margin = New-Object Windows.Forms.Padding(0, 0, 0, 6)
    $l
}
function New-Button($text) {
    $b = New-Object Windows.Forms.Button
    $b.Text = $text; $b.AutoSize = $true; $b.AutoSizeMode = "GrowAndShrink"; $b.Padding = New-Object Windows.Forms.Padding(14, 6, 14, 6)
    $b.Font = New-Object Drawing.Font("Segoe UI", 10.5); $b.Margin = New-Object Windows.Forms.Padding(0, 0, 10, 0); $b.Visible = $false
    $b
}

$form = New-Object Windows.Forms.Form
$form.Text = "Review this edit"; $form.StartPosition = "CenterScreen"; $form.BackColor = [Drawing.Color]::White
$g = $form.CreateGraphics(); $k = $g.DpiX / 96.0; $g.Dispose()          # sizes below are for 100%; the screen may be at 150%
$area = [Windows.Forms.Screen]::PrimaryScreen.WorkingArea
$form.ClientSize = New-Object Drawing.Size([int][math]::Min(900 * $k, $area.Width - 80), [int][math]::Min(780 * $k, $area.Height - 80))
$form.MinimumSize = New-Object Drawing.Size([int](640 * $k), [int](560 * $k))
$grid = New-Object Windows.Forms.TableLayoutPanel
$grid.Dock = "Fill"; $grid.ColumnCount = 1; $grid.Padding = New-Object Windows.Forms.Padding(22, 18, 22, 16)
[void]$grid.ColumnStyles.Add((New-Object Windows.Forms.ColumnStyle("Percent", 100)))

$title = New-Text "Review this edit" 16 $true $ink
$whereText = $Edit; if ($Take) { $whereText = "Take:  " + $Take + "     in  " + $Edit }
$where = New-Text $whereText 9 $false $dim
$intro = New-Text "Your own AI reads the measurements of this edit and lists what to fix. The video and the edit are not changed." 10.5 $false $ink
$s1 = New-Text "1.  This PC checks the finished video (a few minutes, only if it has not been checked yet). Nothing leaves the PC." 10.5 $false $dim
$s2 = New-Text "2.  You see exactly what would be sent, and choose Send or Don't send. Nothing is sent before you click Send." 10.5 $false $dim
$s3 = New-Text "3.  The AI's notes are saved in this edit's review folder, and you can open them here." 10.5 $false $dim
$steps = @($s1, $s2, $s3)
$status = New-Text "Starting..." 12 $true $ink
$status.Margin = New-Object Windows.Forms.Padding(0, 12, 0, 6)
$sent = New-Text "" 10.5 $false $ink
$sent.Visible = $false; $sent.BackColor = [Drawing.Color]::FromArgb(246, 244, 236); $sent.Padding = New-Object Windows.Forms.Padding(12, 10, 12, 10)
$row = New-Object Windows.Forms.FlowLayoutPanel
$row.AutoSize = $true; $row.Dock = "Fill"; $row.Margin = New-Object Windows.Forms.Padding(0, 10, 0, 10)
$send = New-Button "Send"; $nosend = New-Button "Don't send"; $stop = New-Button "Stop"; $notes = New-Button "Open the notes"; $folder = New-Button "Open the review folder"; $close = New-Button "Close"
$send.BackColor = [Drawing.Color]::FromArgb(7, 94, 92); $send.ForeColor = [Drawing.Color]::White; $send.FlatStyle = "Flat"
$row.Controls.AddRange(@($send, $nosend, $notes, $folder, $stop, $close))
$detailsLabel = New-Text "What the editor did, step by step (for troubleshooting):" 9 $false $dim
$details = New-Object Windows.Forms.TextBox
$details.Multiline = $true; $details.ReadOnly = $true; $details.ScrollBars = "Both"; $details.WordWrap = $false; $details.Dock = "Fill"
$details.MinimumSize = New-Object Drawing.Size(0, [int](110 * $k))
$details.Font = New-Object Drawing.Font("Consolas", 9); $details.BackColor = [Drawing.Color]::FromArgb(248, 248, 248); $details.ForeColor = $dim
$all = @($title, $where, $intro, $s1, $s2, $s3, $status, $sent, $row, $detailsLabel, $details)
$grid.RowCount = $all.Count
for ($i = 0; $i -lt $all.Count; $i++) {
    if ($i -eq $all.Count - 1) { [void]$grid.RowStyles.Add((New-Object Windows.Forms.RowStyle("Percent", 100))) } else { [void]$grid.RowStyles.Add((New-Object Windows.Forms.RowStyle("AutoSize"))) }
    $grid.Controls.Add($all[$i], 0, $i)
}
$form.Controls.Add($grid)

$S = @{ pos = 0L; rest = ""; asked = $false; answered = $false; done = $false; notes = ""; summary = ""; last = ""; sentLines = @(); experts = 0; shotAsk = $false; t0 = Get-Date; phase = 0 }
function Set-Step($n) {
    $S.phase = $n
    for ($i = 0; $i -lt 3; $i++) {
        $style = [Drawing.FontStyle]::Regular; $c = $dim
        if ($i + 1 -eq $n) { $style = [Drawing.FontStyle]::Bold; $c = $ink }
        $steps[$i].Font = New-Object Drawing.Font("Segoe UI", 10.5, $style); $steps[$i].ForeColor = $c
    }
}
function Set-Status($text, $color) { $status.Text = $text; $status.ForeColor = $color }
function Save-Shot($tag) {
    if (-not $Shot) { return }
    $bmp = New-Object Drawing.Bitmap($form.Width, $form.Height)
    $form.DrawToBitmap($bmp, (New-Object Drawing.Rectangle(0, 0, $form.Width, $form.Height))); $bmp.Save("$Shot`_$tag.png"); $bmp.Dispose()
}

$proc = $null
# One window per edit and take: a second click on "Review this edit" must not start a second review beside the first.
$md5 = [Security.Cryptography.MD5]::Create()
$mName = "TakeEditorReview_" + [BitConverter]::ToString($md5.ComputeHash([Text.Encoding]::UTF8.GetBytes(($Edit + "|" + $Take).ToLower()))).Replace("-", "")
$isFirst = $false
$mutex = New-Object Threading.Mutex($true, $mName, [ref]$isFirst)
if (-not $isFirst) { if ($Test) { Write-Host "REVIEW WINDOW already open for this edit" }; exit 0 }
if (-not $py) { Set-Status "The editor's Python was not found (looked for ..\Blender\tts\.venv beside the editor). Nothing was run." $coral; $close.Visible = $true; $S.done = $true }
else {
    $takeArg = ""; if ($Take) { $takeArg = ' --take "' + ($Take -replace '"', "") + '"' }
    $psi = New-Object Diagnostics.ProcessStartInfo
    $psi.FileName = $env:ComSpec
    $psi.Arguments = '/s /c ""{0}" -u "{1}" "{2}" --gui{4} > "{3}" 2>&1"' -f $py, (Join-Path $here "review_run.py"), $Edit, $logFile, $takeArg
    $psi.UseShellExecute = $false; $psi.CreateNoWindow = $true; $psi.RedirectStandardInput = $true; $psi.WorkingDirectory = $here
    $psi.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8"; $psi.EnvironmentVariables["PYTHONUNBUFFERED"] = "1"
    $proc = [Diagnostics.Process]::Start($psi)
    $stop.Visible = $true; Set-Step 1; Set-Status "Getting ready on this PC. Nothing is being sent." $ink
}
function Stop-Work { if ($proc -and -not $proc.HasExited) { & taskkill.exe /PID $proc.Id /T /F 2>$null | Out-Null } }
function Send-Answer($a) {
    if ($S.answered -or -not $proc -or $proc.HasExited) { return }
    $S.answered = $true; $proc.StandardInput.WriteLine($a); $proc.StandardInput.Flush()
    $send.Visible = $false; $nosend.Visible = $false
    if ($a -eq "y") { $stop.Visible = $true; Set-Step 3; $S.t0 = Get-Date; Set-Status "Sent. Your AI is reading. This usually takes two to five minutes." $ink }
}
function Read-Line($ln) {
    if ($ln -like "REVIEW the measurements for the reviewers could not be put together*" -and $S.last -like "PACKET *") { return }     # the PACKET line before it says why
    $S.last = $ln
    if ($ln -like "PACKET *checking the video first*") { Set-Step 1; $S.t0 = Get-Date; Set-Status "Step 1: checking the finished video on this PC. A few minutes. Nothing is being sent." $ink }
    elseif ($ln -like "PACKET wrote*") { Set-Status "Measurements are ready. Working out what would be sent..." $ink }
    elseif ($ln -match "^REVIEW will send to (.+?): (\d+) reviewer\(s\), (.+?), about (\d+) words of reading in all \(your AI plan or bill counts that as about (\d+) tokens\)") {
        $pics = "Text only, no pictures."; if ($Matches[3] -ne "text only") { $pics = "With small still frames of the video (" + $Matches[3] + ")." }
        $S.sentLines += "Who it would go to:  " + $Matches[1]
        $S.sentLines += ("How much:  {0} reviewer(s) each read it. {1} About {2:N0} words of reading in all at the most. Your AI plan or bill counts that as about {3:N0} tokens." -f $Matches[2], $pics, [int]$Matches[4], [int]$Matches[5])
    }
    elseif ($ln -like "REVIEW also: *") { $S.sentLines += "Also:  " + (($ln.Substring(13).Trim() -replace " That is counted in the figure above.*$", " These are counted in the figure above.") -replace "^w", "W") }
    elseif ($ln -like "REVIEW what leaves this PC*" -or $ln -like "REVIEW where it goes*") { $S.sentLines += ($ln.Substring(7).Trim() -replace "^what leaves this PC:", "What leaves this PC: " -replace "^where it goes", "Where it goes") }
    elseif ($ln -eq "REVIEW ASK") {
        $S.asked = $true; Set-Step 2; $sent.Text = ($S.sentLines -join "`r`n"); $sent.Visible = $true
        $stop.Visible = $false; $send.Visible = $true; $nosend.Visible = $true; $form.AcceptButton = $null
        Set-Status "Step 2: nothing has been sent yet. Send this to your AI?" $ink; $form.Activate()
    }
    elseif ($ln -match "^REVIEW (\S+)\s+(ok|FAILED)") { $S.experts++; if ($S.answered) { Set-Status ("Step 3: your AI is reading. {0} reviewer(s) have answered so far." -f $S.experts) $ink } }
    elseif ($ln -match "^REVIEW \d+ finding") { $S.summary = $ln.Substring(7) }
    elseif ($ln -like "REVIEW wrote *") { $S.notes = $ln.Substring(13).Trim() }
}
function Finish {
    $S.done = $true; $stop.Visible = $false; $send.Visible = $false; $nosend.Visible = $false; $close.Visible = $true; Set-Step 0
    $rev = Join-Path $Edit "review"
    if (Test-Path $rev) { $folder.Visible = $true }
    if ($S.notes -and (Test-Path -LiteralPath $S.notes)) { $notes.Visible = $true; Set-Status ("Done. " + $S.summary) $green }
    elseif ($S.last -like "*REVIEW nothing sent*") { Set-Status "Nothing was sent. The measurements stay in this edit's review folder." $ink }
    elseif ($S.stopped) { Set-Status "Stopped. Nothing more will run." $ink }
    else { Set-Status ("It stopped before finishing: " + ($S.last -replace "^(REVIEW|PACKET|QA)\s+", "")) $coral }
    if ($Test) { Save-Shot "end"; $form.Close() }
}

$send.Add_Click({ Send-Answer "y" })
$nosend.Add_Click({ Send-Answer "n" })
$stop.Add_Click({ $S.stopped = $true; Stop-Work })
$close.Add_Click({ $form.Close() })
$notes.Add_Click({ $form.TopMost = $false; Start-Process -FilePath "notepad.exe" -ArgumentList ('"' + $S.notes + '"') })      # .md has no program on many PCs; Notepad always opens it
$folder.Add_Click({ $form.TopMost = $false; Start-Process -FilePath (Join-Path $Edit "review") })
$form.Add_FormClosing({ $timer.Stop(); Stop-Work })

$timer = New-Object Windows.Forms.Timer
$timer.Interval = 300
$timer.Add_Tick({
    if ($S.done -or -not $proc) { return }
    $gone = $proc.HasExited                                      # read it before the file, so the last lines are not missed
    if (Test-Path -LiteralPath $logFile) {
        $fs = New-Object IO.FileStream($logFile, [IO.FileMode]::Open, [IO.FileAccess]::Read, [IO.FileShare]::ReadWrite)
        try {
            if ($fs.Length -gt $S.pos) {
                [void]$fs.Seek($S.pos, "Begin"); $buf = New-Object byte[] ($fs.Length - $S.pos); $n = $fs.Read($buf, 0, $buf.Length); $S.pos += $n
                $text = $S.rest + [Text.Encoding]::UTF8.GetString($buf, 0, $n)
                $lines = $text -split "`r?`n"; $S.rest = $lines[-1]
                $whole = @($lines | Select-Object -SkipLast 1)
                if ($whole.Count) { $details.AppendText((($whole -join "`r`n") + "`r`n")); foreach ($ln in $whole) { Read-Line $ln.TrimEnd() } }
            }
        } finally { $fs.Dispose() }
    }
    if ($S.phase -ne 2 -and -not $gone) {
        $sec = [int]((Get-Date) - $S.t0).TotalSeconds
        $form.Text = "Review this edit   ({0}:{1:00})" -f [math]::Floor($sec / 60), ($sec % 60)
    }
    if ($S.asked -and -not $S.answered -and $Test) { if (-not $S.shotAsk) { $S.shotAsk = $true; Save-Shot "ask" }; if ($Test -eq "y") { $send.PerformClick() } else { $nosend.PerformClick() } }
    if ($gone) { if ($S.rest) { $details.AppendText($S.rest); Read-Line $S.rest.TrimEnd(); $S.rest = "" }; Finish }
})
# The Teleprompter's windows stay on top of everything, so this one must too, or it opens hidden behind them (seen Dec 7).
$form.TopMost = $true
$form.Add_Shown({ $form.Activate(); $form.BringToFront() })
$timer.Start()
[void]$form.ShowDialog()
