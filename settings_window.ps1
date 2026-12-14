# Settings, in a window: everything that used to need editor_settings.json edited by hand.
#   powershell -ExecutionPolicy Bypass -File settings_window.ps1 [-Beside "<folder that holds the takes folder>"]
# Saved in editor_settings.json: the one in -Beside when that folder already has one, else the one in the editor's folder.
# Only the settings shown here are written; anything else in the file stays. No key is asked for or stored.
# -Test "shot=<png>;model=opus;off=colorist;rounds=2;budget=150000;second=1;credit=1;music=<folder>;save=1" is for
# checking the window without a person: it sets those controls as a person would, saves a picture, and saves or cancels.
param([string]$Beside = "", [string]$Test = "")
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
try { Add-Type -Namespace TakeEditor -Name SDpi -MemberDefinition '[DllImport("user32.dll")] public static extern bool SetProcessDPIAware();'; [void][TakeEditor.SDpi]::SetProcessDPIAware() } catch {}
[Windows.Forms.Application]::EnableVisualStyles()
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$setFiles = @((Join-Path $here "editor_settings.json"))
if ($Beside -and (Test-Path -LiteralPath $Beside)) { $setFiles += (Join-Path $Beside "editor_settings.json") }
$setFile = $setFiles[0]; if ($setFiles.Count -gt 1 -and (Test-Path -LiteralPath $setFiles[1])) { $setFile = $setFiles[1] }
$SET = @{}
foreach ($f in $setFiles) { if (Test-Path -LiteralPath $f) { try { $o = Get-Content -LiteralPath $f -Raw -Encoding UTF8 | ConvertFrom-Json; foreach ($p in $o.PSObject.Properties) { $SET[$p.Name] = $p.Value } } catch {} } }
$defaultMusic = Join-Path $env:USERPROFILE "Music\Video Music"

$ink = [Drawing.Color]::FromArgb(30, 34, 38); $dim = [Drawing.Color]::FromArgb(105, 112, 120); $coral = [Drawing.Color]::FromArgb(196, 68, 40)
$form = New-Object Windows.Forms.Form
$form.Text = "Take Editor settings"; $form.StartPosition = "CenterScreen"; $form.BackColor = [Drawing.Color]::White; $form.TopMost = $true
$g = $form.CreateGraphics(); $k = $g.DpiX / 96.0; $g.Dispose()
$area = [Windows.Forms.Screen]::PrimaryScreen.WorkingArea
$form.ClientSize = New-Object Drawing.Size([int][math]::Min(860 * $k, $area.Width - 80), [int][math]::Min(760 * $k, $area.Height - 80))
$form.MinimumSize = New-Object Drawing.Size([int](640 * $k), [int](520 * $k))
$wide = $form.ClientSize.Width - [int](90 * $k)
$tip = New-Object Windows.Forms.ToolTip; $tip.AutoPopDelay = 20000
function New-Font($size, $bold) { $st = [Drawing.FontStyle]::Regular; if ($bold) { $st = [Drawing.FontStyle]::Bold }; New-Object Drawing.Font("Segoe UI", $size, $st) }
function New-Small($text) { $l = New-Object Windows.Forms.Label; $l.Text = $text; $l.AutoSize = $true; $l.ForeColor = $ink; $l.Font = New-Font 10 $false; $l.Margin = New-Object Windows.Forms.Padding(0, 6, 6, 0); $l }
function New-Note($text) { $l = New-Object Windows.Forms.Label; $l.Text = $text; $l.AutoSize = $true; $l.ForeColor = $dim; $l.Font = New-Font 9 $false; $l.MaximumSize = New-Object Drawing.Size($wide, 0); $l.Margin = New-Object Windows.Forms.Padding(0, 4, 0, 0); $l }
function New-Row { $r = New-Object Windows.Forms.FlowLayoutPanel; $r.AutoSize = $true; $r.Dock = "Fill"; $r.WrapContents = $true; $r.Margin = New-Object Windows.Forms.Padding(0, 2, 0, 0); $r }
function New-Group($title, $rows) {
    $b = New-Object Windows.Forms.GroupBox; $b.Text = $title; $b.Dock = "Top"; $b.AutoSize = $true; $b.Font = New-Font 9.5 $false; $b.ForeColor = $dim
    $b.Margin = New-Object Windows.Forms.Padding(0, 0, 0, 10); $b.Padding = New-Object Windows.Forms.Padding(10, 6, 10, 8)
    $t = New-Object Windows.Forms.TableLayoutPanel; $t.Dock = "Fill"; $t.AutoSize = $true; $t.ColumnCount = 1; $t.RowCount = $rows.Count
    for ($i = 0; $i -lt $rows.Count; $i++) { $t.Controls.Add($rows[$i], 0, $i) }
    $b.Controls.Add($t); $b
}
function New-Button($text) { $b = New-Object Windows.Forms.Button; $b.Text = $text; $b.AutoSize = $true; $b.Font = New-Font 9.5 $false; $b.ForeColor = $ink; $b.Margin = New-Object Windows.Forms.Padding(6, 2, 0, 0); $b }

# ---------------------------------------------------------------- your AI
$PROVIDERS = @(@("off", "No AI: everything stays on this PC"), @("claude_code", "Claude Code (your Claude login)"), @("anthropic_api", "Anthropic API (your own key file)"), @("openai_api", "OpenAI, or a model on this PC"))
$MODELS = @(@("sonnet", "Sonnet: balanced (the usual choice)"), @("opus", "Opus: strongest, slower, costs more"), @("haiku", "Haiku: fastest and cheapest, least careful"))
$provBox = New-Object Windows.Forms.ComboBox; $provBox.DropDownStyle = "DropDownList"; $provBox.Width = [int](270 * $k); $provBox.Font = New-Font 10 $false
foreach ($p in $PROVIDERS) { [void]$provBox.Items.Add($p[1]) }
$modelLabel = New-Small "   Model:"
$modelBox = New-Object Windows.Forms.ComboBox; $modelBox.DropDownStyle = "DropDownList"; $modelBox.Width = [int](290 * $k); $modelBox.Font = New-Font 10 $false
foreach ($m in $MODELS) { [void]$modelBox.Items.Add($m[1]) }
$modelText = New-Object Windows.Forms.TextBox; $modelText.Width = [int](190 * $k); $modelText.Font = New-Font 10 $false
$urlLabel = New-Small "Address of a model on this PC (leave empty for OpenAI):"; $urlText = New-Object Windows.Forms.TextBox; $urlText.Width = [int](260 * $k); $urlText.Font = New-Font 10 $false
$tip.SetToolTip($provBox, "Where a review, the picture search and the music suggestions are sent. Each of them still asks before it sends anything.")
$tip.SetToolTip($modelBox, "One model reads for every reviewer. A stronger model reads more carefully and costs more.")
$tip.SetToolTip($modelText, "The model's name exactly as that service or program lists it.")
$tip.SetToolTip($urlText, "Ollama: http://localhost:11434/v1     LM Studio: http://localhost:1234/v1")
$rowA = New-Row; $rowA.Controls.AddRange(@((New-Small "Send to:"), $provBox, $modelLabel, $modelBox, $modelText))
$rowA2 = New-Row; $rowA2.Controls.AddRange(@($urlLabel, $urlText))
$aiNote = New-Note ""
$aiGroup = New-Group "Your AI" @($rowA, $rowA2, $aiNote)

# ---------------------------------------------------------------- the reviewers
$REVIEWERS = @(
    @("copy-editor", "Copy editor", "Captions against your script and the words you said. Text only."),
    @("mastering-engineer", "Mastering engineer", "The sound, from measurements: tone, sharp S, sentence levels, noise in the gaps. Text only. It cannot hear."),
    @("picture-editor", "Picture editor", "Cuts, framing and shot sizes. Text and small still frames."),
    @("colorist", "Colorist", "The look, skin and the match between cameras. Text and small still frames."),
    @("showrunner", "Showrunner", "Reads the others' findings and decides when two of them disagree. Without it a disagreement is listed and neither order is carried out."),
    @("qa", "Quality gate", "The last, independent check of everything. Text and small still frames. Without it nothing re-checks the others."))
$rowB = New-Row; $ticks = @{}
foreach ($r in $REVIEWERS) {
    $cb = New-Object Windows.Forms.CheckBox; $cb.Text = $r[1]; $cb.AutoSize = $true; $cb.ForeColor = $ink; $cb.Font = New-Font 10 $false
    $cb.Margin = New-Object Windows.Forms.Padding(0, 4, 14, 0); $tip.SetToolTip($cb, $r[2]); $rowB.Controls.Add($cb); $ticks[$r[0]] = $cb
}
$revGroup = New-Group "Reviewers (untick one to leave it out; point at a name to see what it does)" @($rowB)

# ---------------------------------------------------------------- the fix loop and limits
function New-Number($min, $max, $step, $value) { $n = New-Object Windows.Forms.NumericUpDown; $n.Minimum = $min; $n.Maximum = $max; $n.Increment = $step; $n.Value = [math]::Max($min, [math]::Min($max, $value)); $n.Width = [int](110 * $k); $n.Font = New-Font 10 $false; $n.ThousandsSeparator = $true; $n }
function Get-Int($key, $default) { $v = 0; if ([int]::TryParse("$($SET[$key])", [ref]$v)) { $v } else { $default } }
$roundsBox = New-Number 1 8 1 (Get-Int "rounds" 3)
$budgetBox = New-Number 20000 2000000 10000 (Get-Int "token_budget" 200000)
$secondBox = New-Object Windows.Forms.CheckBox; $secondBox.Text = "After the fixes, the quality gate looks once more at what changed"; $secondBox.AutoSize = $true; $secondBox.ForeColor = $ink; $secondBox.Font = New-Font 10 $false
$secondBox.Checked = ((Get-Int "ai_rounds" 1) -ge 2)
$tip.SetToolTip($roundsBox, "How many times the editor may rebuild the video to carry out fixes. A round that makes the check worse is thrown away. More rounds take longer: each is a full render.")
$tip.SetToolTip($budgetBox, "The most reading one review may send, counted the way your AI plan or bill counts it. A review over this is not sent and the window says so. A two-minute video with all six reviewers is about 86,000.")
$tip.SetToolTip($secondBox, "A second, small review of only the changed stretches. It caught a jump cut that a fix had made. It costs a little more each run.")
$rowC = New-Row; $rowC.Controls.AddRange(@((New-Small "Fix rounds at the most:"), $roundsBox, (New-Small "      The most one review may send (tokens):"), $budgetBox))
$rowC2 = New-Row; $rowC2.Controls.Add($secondBox)
$fixGroup = New-Group "Fixing and limits" @($rowC, $rowC2)

# ---------------------------------------------------------------- music
$musicText = New-Object Windows.Forms.TextBox; $musicText.Width = [int](470 * $k); $musicText.Font = New-Font 10 $false
$musicText.Text = "$($SET['music_folder'])"; if (-not $musicText.Text) { $musicText.Text = $defaultMusic }
$musicPick = New-Button "Choose..."; $musicOpen = New-Button "Open it"; $musicMake = New-Button "Make its folders"
$tip.SetToolTip($musicMake, "Makes the folder with calm, upbeat, intro, ending and effects inside it, a READ ME and an example note. Nothing is downloaded.")
$rowM = New-Row; $rowM.Controls.AddRange(@((New-Small "Folder:"), $musicText, $musicPick, $musicOpen, $musicMake))
$musicNote = New-Note "Add music uses only tracks from this folder, and only a track with a note beside it (same name, .txt) that names its source and licence."
$musicGroup = New-Group "Music" @($rowM, $musicNote)

# ---------------------------------------------------------------- pictures
$creditBox = New-Object Windows.Forms.CheckBox; $creditBox.Text = "Also offer pictures that must be credited (CC BY, CC BY-SA)"; $creditBox.AutoSize = $true; $creditBox.ForeColor = $ink; $creditBox.Font = New-Font 10 $false
$creditBox.Checked = [bool]$SET['broll_with_credit']
$picNote = New-Note "Unticked: only public-domain pictures are offered, and nothing has to be credited. Ticked: more pictures to choose from, and the credit lines in the credits file MUST go in your description. Pictures marked non-commercial or no-changes are never offered."
$rowP = New-Row; $rowP.Controls.Add($creditBox)
$picGroup = New-Group "Pictures (b-roll)" @($rowP, $picNote)

# ---------------------------------------------------------------- layout
$title = New-Object Windows.Forms.Label; $title.Text = "Settings"; $title.AutoSize = $true; $title.Font = New-Font 16 $true; $title.ForeColor = $ink; $title.Dock = "Top"; $title.Margin = New-Object Windows.Forms.Padding(0, 0, 0, 2)
$where = New-Note ("Saved in " + $setFile); $where.Dock = "Top"; $where.Margin = New-Object Windows.Forms.Padding(0, 0, 0, 10)
$body = New-Object Windows.Forms.TableLayoutPanel; $body.Dock = "Fill"; $body.AutoScroll = $true; $body.ColumnCount = 1; $body.Padding = New-Object Windows.Forms.Padding(22, 16, 22, 6)
[void]$body.ColumnStyles.Add((New-Object Windows.Forms.ColumnStyle("Percent", 100)))
$parts = @($title, $where, $aiGroup, $revGroup, $fixGroup, $musicGroup, $picGroup)
$body.RowCount = $parts.Count + 1
for ($i = 0; $i -lt $parts.Count; $i++) { [void]$body.RowStyles.Add((New-Object Windows.Forms.RowStyle("AutoSize"))); $parts[$i].Dock = "Fill"; $body.Controls.Add($parts[$i], 0, $i) }
$bar = New-Object Windows.Forms.FlowLayoutPanel; $bar.Dock = "Bottom"; $bar.Height = [int](58 * $k); $bar.Padding = New-Object Windows.Forms.Padding(22, 10, 22, 8); $bar.BackColor = [Drawing.Color]::FromArgb(246, 244, 236); $bar.WrapContents = $false
$save = New-Object Windows.Forms.Button; $save.Text = "Save"; $save.AutoSize = $true; $save.Padding = New-Object Windows.Forms.Padding(16, 5, 16, 5); $save.Font = New-Font 10.5 $false
$save.BackColor = [Drawing.Color]::FromArgb(7, 94, 92); $save.ForeColor = [Drawing.Color]::White; $save.FlatStyle = "Flat"
$cancel = New-Object Windows.Forms.Button; $cancel.Text = "Cancel"; $cancel.AutoSize = $true; $cancel.Padding = New-Object Windows.Forms.Padding(12, 5, 12, 5); $cancel.Font = New-Font 10.5 $false; $cancel.Margin = New-Object Windows.Forms.Padding(10, 3, 0, 0)
$reset = New-Object Windows.Forms.Button; $reset.Text = "Back to the usual choices"; $reset.AutoSize = $true; $reset.Padding = New-Object Windows.Forms.Padding(12, 5, 12, 5); $reset.Font = New-Font 10.5 $false; $reset.Margin = New-Object Windows.Forms.Padding(10, 3, 0, 0)
$barNote = New-Object Windows.Forms.Label; $barNote.AutoSize = $true; $barNote.Font = New-Font 9.5 $false; $barNote.ForeColor = $coral; $barNote.Margin = New-Object Windows.Forms.Padding(14, 10, 0, 0)
$bar.Controls.AddRange(@($save, $cancel, $reset, $barNote))
$form.Controls.Add($body); $form.Controls.Add($bar)

function Show-Parts {
    $p = $PROVIDERS[$provBox.SelectedIndex][0]; $open = ($p -eq "openai_api"); $off = ($p -eq "off")
    $modelLabel.Visible = -not $off; $modelBox.Visible = (-not $open -and -not $off); $modelText.Visible = $open; $rowA2.Visible = $open
    foreach ($c in @($ticks.Values) + @($budgetBox, $secondBox)) { $c.Enabled = -not $off }
    if ($off) { $aiNote.Text = "Nothing is ever sent. Make the video and the check still work, and the fix loop still makes the fixes the check itself points to. There is no review, no picture search and no music suggestion." }
    elseif ($p -eq "claude_code") { $aiNote.Text = "Uses the Claude login on this PC. Measured: Sonnet with all six reviewers on a two-minute video took under two minutes and about half a dollar of use. Every send still asks first." }
    elseif ($p -eq "anthropic_api") { $aiNote.Text = "Uses a key file that you make yourself: " + (Join-Path $env:USERPROFILE ".takeeditor\anthropic_key.txt") + ". The editor never asks for a key and never stores one." }
    else { $aiNote.Text = "Type the model's name as the service lists it. For OpenAI the key file you make yourself is " + (Join-Path $env:USERPROFILE ".takeeditor\openai_key.txt") + ". A model on this PC needs no key." }
}
function Show-Settings($from) {
    $ai = "$($from['ai'])"; if (-not $ai) { $ai = "claude_code" }
    $pi = 1; for ($i = 0; $i -lt $PROVIDERS.Count; $i++) { if ($PROVIDERS[$i][0] -eq $ai) { $pi = $i } }
    $provBox.SelectedIndex = $pi
    $m = "$($from['ai_model'])"; $mi = -1; for ($i = 0; $i -lt $MODELS.Count; $i++) { if ($MODELS[$i][0] -eq $m) { $mi = $i } }
    if ($mi -lt 0) { $mi = 0; if ($ai -eq "anthropic_api") { $mi = 1 } }
    $modelBox.SelectedIndex = $mi; if ($ai -eq "openai_api") { $modelText.Text = $m } else { $modelText.Text = "" }; $urlText.Text = "$($from['ai_url'])"
    $want = @(); $e = $from['ai_experts']
    if ($e -is [string]) { $want = @($e.Split(",") | ForEach-Object { $_.Trim() }) } elseif ($e) { $want = @($e | ForEach-Object { "$_" }) }
    $textOnly = ("$($from['ai_tier'])" -eq "text")
    foreach ($r in $REVIEWERS) {
        if ($want.Count) { $ticks[$r[0]].Checked = ($want -contains $r[0]) } else { $ticks[$r[0]].Checked = -not ($textOnly -and (@("picture-editor", "colorist", "qa") -contains $r[0])) }
    }
    Show-Parts
}
function Save-Settings {
    $p = $PROVIDERS[$provBox.SelectedIndex][0]
    if ($p -ne "off" -and -not @($ticks.Values | Where-Object { $_.Checked }).Count) { $barNote.Text = "Tick at least one reviewer, or pick No AI."; return $false }
    if ($p -eq "openai_api" -and -not $modelText.Text.Trim()) { $barNote.Text = "Type the model's name first."; return $false }
    $mf = $musicText.Text.Trim().Trim('"')
    if ($mf -and -not [IO.Path]::IsPathRooted($mf)) { $barNote.Text = "The music folder must be a full path, for example " + $defaultMusic; return $false }
    $new = [ordered]@{ ai = $p }
    if ($p -eq "openai_api") { $new.ai_model = $modelText.Text.Trim(); $new.ai_url = $urlText.Text.Trim() }
    elseif ($p -ne "off") { $new.ai_model = $MODELS[$modelBox.SelectedIndex][0]; $new.ai_url = "" }
    $on = @($REVIEWERS | Where-Object { $ticks[$_[0]].Checked } | ForEach-Object { $_[0] })
    if ($on.Count) { $new.ai_experts = $on; $new.ai_tier = "text"; foreach ($n in $on) { if (@("picture-editor", "colorist", "qa") -contains $n) { $new.ai_tier = "pictures" } } }
    $new.rounds = [int]$roundsBox.Value; $new.token_budget = [int]$budgetBox.Value; $new.ai_rounds = 1; if ($secondBox.Checked) { $new.ai_rounds = 2 }
    $new.music_folder = ""; if ($mf -and ($mf.TrimEnd("\") -ne $defaultMusic)) { $new.music_folder = $mf }
    $new.broll_with_credit = [bool]$creditBox.Checked
    $o = New-Object PSObject
    if (Test-Path -LiteralPath $setFile) { try { $o = Get-Content -LiteralPath $setFile -Raw -Encoding UTF8 | ConvertFrom-Json } catch { $o = New-Object PSObject } }
    foreach ($key in $new.Keys) {
        if ($new[$key] -is [string] -and $new[$key] -eq "" -and $key -ne "ai") { if ($o.PSObject.Properties[$key]) { $o.PSObject.Properties.Remove($key) } }
        else { $o | Add-Member -NotePropertyName $key -NotePropertyValue $new[$key] -Force }
    }
    [IO.File]::WriteAllText($setFile, ($o | ConvertTo-Json -Depth 5), (New-Object Text.UTF8Encoding($false)))
    return $true
}
$provBox.Add_SelectedIndexChanged({ if ($provBox.SelectedIndex -ge 0) { Show-Parts } })
$musicPick.Add_Click({
    $d = New-Object Windows.Forms.FolderBrowserDialog; $d.Description = "The folder that holds your music for videos"
    if (Test-Path -LiteralPath $musicText.Text) { $d.SelectedPath = $musicText.Text }
    if ($d.ShowDialog($form) -eq "OK") { $musicText.Text = $d.SelectedPath }
})
$musicOpen.Add_Click({ if (Test-Path -LiteralPath $musicText.Text) { $form.TopMost = $false; Start-Process -FilePath $musicText.Text } else { $barNote.Text = "That folder is not there yet. Make its folders makes it." } })
$musicMake.Add_Click({
    $py = @((Join-Path $here "..\Blender\tts\.venv\Scripts\python.exe"), (Join-Path $here "tts\.venv\Scripts\python.exe")) | Where-Object { Test-Path $_ } | Select-Object -First 1
    if (-not $py) { $barNote.Text = "The editor's Python was not found, so the folders were not made."; return }
    $out = & $py (Join-Path $here "music_find.py") --make-folder --folder $musicText.Text.Trim() 2>&1 | Select-Object -Last 1
    $barNote.ForeColor = $dim; $barNote.Text = ("$out" -replace "^MUSIC ", "")
})
$reset.Add_Click({ Show-Settings @{}; $roundsBox.Value = 3; $budgetBox.Value = 200000; $secondBox.Checked = $false; $musicText.Text = $defaultMusic; $creditBox.Checked = $false; $barNote.ForeColor = $dim; $barNote.Text = "The usual choices are shown. Nothing is saved until you click Save." })
$save.Add_Click({ $barNote.ForeColor = $coral; if (Save-Settings) { $form.Tag = "saved"; $form.Close() } })
$cancel.Add_Click({ $form.Close() })
Show-Settings $SET
if ($Test) {
    $o = @{}; foreach ($kv in $Test.Split(";")) { $p = $kv.Split("=", 2); if ($p.Count -eq 2) { $o[$p[0]] = $p[1] } }
    $form.Add_Shown({
        if ($o.ai) { for ($i = 0; $i -lt $PROVIDERS.Count; $i++) { if ($PROVIDERS[$i][0] -eq $o.ai) { $provBox.SelectedIndex = $i } } }
        if ($o.model) { for ($i = 0; $i -lt $MODELS.Count; $i++) { if ($MODELS[$i][0] -eq $o.model) { $modelBox.SelectedIndex = $i } } }
        if ($o.off) { foreach ($n in $o.off.Split(",")) { if ($ticks[$n]) { $ticks[$n].Checked = $false } } }
        if ($o.rounds) { $roundsBox.Value = [int]$o.rounds }; if ($o.budget) { $budgetBox.Value = [int]$o.budget }
        if ($o.second) { $secondBox.Checked = ($o.second -eq "1") }; if ($o.credit) { $creditBox.Checked = ($o.credit -eq "1") }
        if ($o.music) { $musicText.Text = $o.music }; if ($o.makemusic) { $musicMake.PerformClick() }
        $form.Refresh(); [Windows.Forms.Application]::DoEvents()
        if ($o.shot) { $bmp = New-Object Drawing.Bitmap($form.Width, $form.Height); $form.DrawToBitmap($bmp, (New-Object Drawing.Rectangle(0, 0, $form.Width, $form.Height))); $bmp.Save($o.shot); $bmp.Dispose() }
        if ($o.save -eq "1") { $save.PerformClick() } else { $form.Close() }
    })
}
[void]$form.ShowDialog()
if ("$($form.Tag)" -eq "saved") { Write-Host "SETTINGS saved: $setFile" } else { Write-Host "SETTINGS not changed" }
