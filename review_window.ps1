# The review, in a window: what it will do, how far it is, what would be sent, and a Send and a Don't send button.
# Nothing is sent to any AI before Send is clicked. The work itself is review_run.py (--gui); this only shows it.
#   powershell -ExecutionPolicy Bypass -File review_window.ps1 "<edit folder>" [-Take <take name>]
# -Take says which take when the folder holds the videos of more than one (the Teleprompter passes the one picked).
# -Test y|n and -Shot <file base> are for checking the window without a person: it clicks for you and saves pictures.
#   -Test "n;model=haiku;off=colorist,qa" first changes those choices in the window (as a person would), then answers.
# The choices in the window (which AI, which model, which reviewers) are saved in editor_settings.json, the same file
# the fix loop reads: the one beside the takes folder when there is one, else the one in the editor's folder.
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

# ---------------------------------------------------------------- the choices: which AI, which model, which reviewers
$setFiles = @((Join-Path $here "editor_settings.json"), (Join-Path (Split-Path -Parent $Edit) "editor_settings.json"))
$setFile = $setFiles[0]; if (Test-Path -LiteralPath $setFiles[1]) { $setFile = $setFiles[1] }
$SET = @{}
foreach ($f in $setFiles) { if (Test-Path -LiteralPath $f) { try { $o = Get-Content -LiteralPath $f -Raw -Encoding UTF8 | ConvertFrom-Json; foreach ($p in $o.PSObject.Properties) { $SET[$p.Name] = $p.Value } } catch {} } }
$REVIEWERS = @(
    @("copy-editor", "Copy editor", "Captions against your script and the words you said. Text only."),
    @("mastering-engineer", "Mastering engineer", "The sound, from measurements: tone, sharp S, sentence levels, noise in the gaps. Text only. It cannot hear."),
    @("picture-editor", "Picture editor", "Cuts, framing and shot sizes. Text and small still frames."),
    @("colorist", "Colorist", "The look, skin and the match between cameras. Text and small still frames."),
    @("showrunner", "Showrunner", "Reads the others' findings and decides when two of them disagree. Without it a disagreement is listed and neither order is carried out."),
    @("qa", "Quality gate", "The last, independent check of everything. Text and small still frames. Without it nothing re-checks the others."))
$PROVIDERS = @(@("claude_code", "Claude Code (your Claude login)"), @("anthropic_api", "Anthropic API (your own key file)"), @("openai_api", "OpenAI, or a model on this PC"))
$MODELS = @(@("sonnet", "Sonnet: balanced (the usual choice)"), @("opus", "Opus: strongest, slower, costs more"), @("haiku", "Haiku: fastest and cheapest, least careful"))
$tip = New-Object Windows.Forms.ToolTip; $tip.AutoPopDelay = 20000
function New-Small($text) { $l = New-Object Windows.Forms.Label; $l.Text = $text; $l.AutoSize = $true; $l.ForeColor = $ink; $l.Font = New-Object Drawing.Font("Segoe UI", 10); $l.Margin = New-Object Windows.Forms.Padding(0, 6, 6, 0); $l }
$box = New-Object Windows.Forms.GroupBox
$box.Text = "Your AI and the reviewers"; $box.Dock = "Fill"; $box.AutoSize = $true; $box.Font = New-Object Drawing.Font("Segoe UI", 9.5); $box.ForeColor = $dim
$box.Margin = New-Object Windows.Forms.Padding(0, 4, 0, 8); $box.Padding = New-Object Windows.Forms.Padding(10, 6, 10, 8)
$boxGrid = New-Object Windows.Forms.TableLayoutPanel; $boxGrid.Dock = "Fill"; $boxGrid.AutoSize = $true; $boxGrid.ColumnCount = 1
$rowA = New-Object Windows.Forms.FlowLayoutPanel; $rowA.AutoSize = $true; $rowA.Dock = "Fill"; $rowA.WrapContents = $true
$provBox = New-Object Windows.Forms.ComboBox; $provBox.DropDownStyle = "DropDownList"; $provBox.Width = [int](250 * $k); $provBox.Font = New-Object Drawing.Font("Segoe UI", 10)
foreach ($p in $PROVIDERS) { [void]$provBox.Items.Add($p[1]) }
$modelBox = New-Object Windows.Forms.ComboBox; $modelBox.DropDownStyle = "DropDownList"; $modelBox.Width = [int](290 * $k); $modelBox.Font = New-Object Drawing.Font("Segoe UI", 10)
foreach ($m in $MODELS) { [void]$modelBox.Items.Add($m[1]) }
$modelText = New-Object Windows.Forms.TextBox; $modelText.Width = [int](170 * $k); $modelText.Font = New-Object Drawing.Font("Segoe UI", 10)
$urlLabel = New-Small "Address:"; $urlText = New-Object Windows.Forms.TextBox; $urlText.Width = [int](230 * $k); $urlText.Font = New-Object Drawing.Font("Segoe UI", 10)
$useBtn = New-Object Windows.Forms.Button; $useBtn.Text = "Use these"; $useBtn.AutoSize = $true; $useBtn.Font = New-Object Drawing.Font("Segoe UI", 9.5)
$tip.SetToolTip($provBox, "Where the review is sent. Claude Code uses the Claude login on this PC. The API choices use a key file that you make yourself: this window never asks for a key.")
$tip.SetToolTip($modelBox, "One model reads for every reviewer. A stronger model reads more carefully and costs more.")
$tip.SetToolTip($modelText, "The model's name exactly as that service or program lists it.")
$tip.SetToolTip($urlText, "Leave empty for OpenAI. For a model on this PC: http://localhost:11434/v1 (Ollama) or http://localhost:1234/v1 (LM Studio).")
$rowA.Controls.AddRange(@((New-Small "Send to:"), $provBox, (New-Small "   Model:"), $modelBox, $modelText, $urlLabel, $urlText, $useBtn))
$rowB = New-Object Windows.Forms.FlowLayoutPanel; $rowB.AutoSize = $true; $rowB.Dock = "Fill"; $rowB.WrapContents = $true; $rowB.Margin = New-Object Windows.Forms.Padding(0, 6, 0, 0)
$rowB.Controls.Add((New-Small "Reviewers:"))
$ticks = @{}
foreach ($r in $REVIEWERS) {
    $cb = New-Object Windows.Forms.CheckBox; $cb.Text = $r[1]; $cb.AutoSize = $true; $cb.Tag = $r[0]; $cb.ForeColor = $ink; $cb.Font = New-Object Drawing.Font("Segoe UI", 10)
    $cb.Margin = New-Object Windows.Forms.Padding(4, 5, 10, 0); $tip.SetToolTip($cb, $r[2]); $rowB.Controls.Add($cb); $ticks[$r[0]] = $cb
}
$choiceNote = New-Object Windows.Forms.Label; $choiceNote.AutoSize = $true; $choiceNote.Dock = "Fill"; $choiceNote.ForeColor = $dim; $choiceNote.Font = New-Object Drawing.Font("Segoe UI", 9); $choiceNote.Margin = New-Object Windows.Forms.Padding(0, 6, 0, 0)
$choiceNote.MaximumSize = New-Object Drawing.Size(($form.ClientSize.Width - [int](90 * $k)), 0)
$boxGrid.RowCount = 3; $boxGrid.Controls.Add($rowA, 0, 0); $boxGrid.Controls.Add($rowB, 0, 1); $boxGrid.Controls.Add($choiceNote, 0, 2)
$box.Controls.Add($boxGrid)
$C = @{ loading = $true; dirty = $false }
function Show-Choices {
    # the settings -> the controls
    $C.loading = $true
    $ai = "$($SET['ai'])"; $pi = 0; for ($i = 0; $i -lt $PROVIDERS.Count; $i++) { if ($PROVIDERS[$i][0] -eq $ai) { $pi = $i } }
    $provBox.SelectedIndex = $pi
    $m = "$($SET['ai_model'])"; $mi = -1; for ($i = 0; $i -lt $MODELS.Count; $i++) { if ($MODELS[$i][0] -eq $m) { $mi = $i } }
    if ($mi -lt 0) { $mi = 0; if ($PROVIDERS[$pi][0] -eq "anthropic_api") { $mi = 1 } }
    $modelBox.SelectedIndex = $mi; $modelText.Text = $m; $urlText.Text = "$($SET['ai_url'])"
    $want = @(); $e = $SET['ai_experts']
    if ($e -is [string]) { $want = @($e.Split(",") | ForEach-Object { $_.Trim() }) } elseif ($e) { $want = @($e | ForEach-Object { "$_" }) }
    $textOnly = ("$($SET['ai_tier'])" -eq "text")
    foreach ($r in $REVIEWERS) {
        if ($want.Count) { $ticks[$r[0]].Checked = ($want -contains $r[0]) }
        else { $ticks[$r[0]].Checked = -not ($textOnly -and (@("picture-editor", "colorist", "qa") -contains $r[0])) }
    }
    Show-ProviderParts; $C.loading = $false
}
function Show-ProviderParts {
    $open = ($PROVIDERS[$provBox.SelectedIndex][0] -eq "openai_api")
    $modelBox.Visible = -not $open; $modelText.Visible = $open; $urlLabel.Visible = $open; $urlText.Visible = $open; $useBtn.Visible = $open
    $p = $PROVIDERS[$provBox.SelectedIndex][0]
    if ($p -eq "claude_code") { $choiceNote.Text = "Uses the Claude login on this PC. Measured: Sonnet with all six reviewers on a two-minute video took under two minutes and about half a dollar of use. Point at a name to see what that reviewer does. Your choices are remembered." }
    elseif ($p -eq "anthropic_api") { $choiceNote.Text = "Uses a key file you make yourself: " + (Join-Path $env:USERPROFILE ".takeeditor\anthropic_key.txt") + ". This window never asks for a key." }
    else { $choiceNote.Text = "Type the model's name, and the address for a model on this PC, then click Use these. For OpenAI the key file is " + (Join-Path $env:USERPROFILE ".takeeditor\openai_key.txt") + "." }
}
function Save-Choices {
    $p = $PROVIDERS[$provBox.SelectedIndex][0]
    $SET['ai'] = $p
    if ($p -eq "openai_api") { $SET['ai_model'] = $modelText.Text.Trim(); if ($urlText.Text.Trim()) { $SET['ai_url'] = $urlText.Text.Trim() } else { $SET.Remove('ai_url') } }
    else { $SET['ai_model'] = $MODELS[$modelBox.SelectedIndex][0] }
    $on = @($REVIEWERS | Where-Object { $ticks[$_[0]].Checked } | ForEach-Object { $_[0] })
    $SET['ai_experts'] = $on
    $SET['ai_tier'] = "text"; foreach ($n in $on) { if (@("picture-editor", "colorist", "qa") -contains $n) { $SET['ai_tier'] = "pictures" } }
    # only this window's keys are written; whatever else is in the file stays
    $o = New-Object PSObject
    if (Test-Path -LiteralPath $setFile) { try { $o = Get-Content -LiteralPath $setFile -Raw -Encoding UTF8 | ConvertFrom-Json } catch { $o = New-Object PSObject } }
    foreach ($key in @('ai', 'ai_model', 'ai_url', 'ai_experts', 'ai_tier')) {
        if ($SET.ContainsKey($key)) { $o | Add-Member -NotePropertyName $key -NotePropertyValue $SET[$key] -Force } elseif ($o.PSObject.Properties[$key]) { $o.PSObject.Properties.Remove($key) }
    }
    [IO.File]::WriteAllText($setFile, ($o | ConvertTo-Json -Depth 5), (New-Object Text.UTF8Encoding($false)))
}
function Set-ChoicesEnabled($on) { foreach ($c in @($provBox, $modelBox, $modelText, $urlText, $useBtn) + @($ticks.Values)) { $c.Enabled = $on } }
function Update-Choice {
    # a choice was changed by the person: save it, and work out again what would be sent
    if ($C.loading -or $S.answered) { return }
    if (-not @($ticks.Values | Where-Object { $_.Checked }).Count) { $choiceNote.Text = "At least one reviewer must be ticked. Don't send is the way to send nothing."; $choiceNote.ForeColor = $coral; return }
    $choiceNote.ForeColor = $dim
    if ($PROVIDERS[$provBox.SelectedIndex][0] -eq "openai_api" -and -not $modelText.Text.Trim()) { $send.Visible = $false; Set-Status "Type the model's name above, then click Use these." $ink; return }
    Save-Choices
    if ($proc -and -not $proc.HasExited -and -not $S.asked) { $C.dirty = $true; return }     # the check is still running: it is not thrown away
    Start-Run
}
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
$all = @($title, $where, $intro, $box, $s1, $s2, $s3, $status, $sent, $row, $detailsLabel, $details)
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
function Stop-Work { if ($proc -and -not $proc.HasExited) { & taskkill.exe /PID $proc.Id /T /F 2>$null | Out-Null } }
function Start-Run {
    # (again) from the start: the check is kept from the first time, so a second start only works out what would be sent
    Stop-Work
    $script:logFile = Join-Path $workDir ("review_window_{0}.log" -f [guid]::NewGuid().ToString("N").Substring(0, 8))
    $S.pos = 0L; $S.rest = ""; $S.asked = $false; $S.answered = $false; $S.done = $false; $S.stopped = $false; $S.sentLines = @(); $S.experts = 0; $S.last = ""; $S.t0 = Get-Date; $C.dirty = $false
    $sent.Visible = $false; $send.Visible = $false; $nosend.Visible = $false; $close.Visible = $false; $notes.Visible = $false; $folder.Visible = $false
    $takeArg = ""; if ($Take) { $takeArg = ' --take "' + ($Take -replace '"', "") + '"' }
    $psi = New-Object Diagnostics.ProcessStartInfo
    $psi.FileName = $env:ComSpec
    $psi.Arguments = '/s /c ""{0}" -u "{1}" "{2}" --gui{4} > "{3}" 2>&1"' -f $py, (Join-Path $here "review_run.py"), $Edit, $logFile, $takeArg
    $psi.UseShellExecute = $false; $psi.CreateNoWindow = $true; $psi.RedirectStandardInput = $true; $psi.WorkingDirectory = $here
    $psi.EnvironmentVariables["PYTHONIOENCODING"] = "utf-8"; $psi.EnvironmentVariables["PYTHONUNBUFFERED"] = "1"
    $script:proc = [Diagnostics.Process]::Start($psi)
    $stop.Visible = $true; Set-Step 1; Set-Status "Getting ready on this PC. Nothing is being sent." $ink
}
Show-Choices
$provBox.Add_SelectionChangeCommitted({ Show-ProviderParts; Update-Choice })
$modelBox.Add_SelectionChangeCommitted({ Update-Choice })
$useBtn.Add_Click({ Update-Choice })
foreach ($cb in $ticks.Values) { $cb.Add_Click({ Update-Choice }) }
if (-not $py) { Set-Status "The editor's Python was not found (looked for ..\Blender\tts\.venv beside the editor). Nothing was run." $coral; $close.Visible = $true; $S.done = $true; Set-ChoicesEnabled $false }
else {
    if ("$($SET['ai'])" -eq "off") { $SET['ai'] = "claude_code"; $S.wasOff = $true }
    if ($S.wasOff) { Set-Step 0; $S.done = $true; $close.Visible = $true; Set-Status "The AI is switched off in your settings, so nothing runs. To use one, pick it above: that switches it on." $ink }
    else { Start-Run }
}
function Send-Answer($a) {
    if ($S.answered -or -not $proc -or $proc.HasExited) { return }
    $S.answered = $true; $proc.StandardInput.WriteLine($a); $proc.StandardInput.Flush()
    $send.Visible = $false; $nosend.Visible = $false
    if ($a -eq "y") { Set-ChoicesEnabled $false }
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
    elseif ($ln -eq "REVIEW ASK" -and $C.dirty) { Start-Run }          # a choice was changed while the check ran: work it out again with it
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
    if ($S.asked -and -not $S.answered -and $Test) {
        $tparts = $Test.Split(";")
        if (-not $S.shotAsk) {
            $S.shotAsk = $true; Save-Shot "ask"
            $changed = $false
            foreach ($tp in ($tparts | Select-Object -Skip 1)) {
                $kv = $tp.Split("=", 2)
                if ($kv[0] -eq "model") { for ($i = 0; $i -lt $MODELS.Count; $i++) { if ($MODELS[$i][0] -eq $kv[1]) { $modelBox.SelectedIndex = $i; $changed = $true } } }
                if ($kv[0] -eq "off") { foreach ($n in $kv[1].Split(",")) { if ($ticks[$n]) { $ticks[$n].Checked = $false; $changed = $true } } }
            }
            if ($changed) { $S.testAgain = $true; Update-Choice; return }
        }
        if ($S.testAgain) { $S.testAgain = $false; Save-Shot "ask2" }
        if ($tparts[0] -eq "y") { $send.PerformClick() } else { $nosend.PerformClick() }
    }
    if ($gone) { if ($S.rest) { $details.AppendText($S.rest); Read-Line $S.rest.TrimEnd(); $S.rest = "" }; Finish }
})
# The Teleprompter's windows stay on top of everything, so this one must too, or it opens hidden behind them (seen Dec 7).
$form.TopMost = $true
$form.Add_Shown({ $form.Activate(); $form.BringToFront() })
$timer.Start()
[void]$form.ShowDialog()
