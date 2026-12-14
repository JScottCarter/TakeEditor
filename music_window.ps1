# The music list: every place the mixer suggests music or a sound, with the track, its level and its licence note.
# Tick what you want. "Play the track" opens it in your own player so you can hear it first.
# Nothing is put in the video until you press "Use the ticked music". Writes approved.json in <edit>\music.
#   powershell -ExecutionPolicy Bypass -File music_window.ps1 "<edit folder>"
param([Parameter(Mandatory = $true)][string]$Edit, [string]$Test = "")
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
$dir = Join-Path $Edit "music"
$file = Join-Path $dir "music.json"
if (-not (Test-Path $file)) { Write-Host "MUSIC there is no music list in this folder yet: $Edit. Run the music suggestions first."; exit 1 }
$data = Get-Content $file -Raw -Encoding UTF8 | ConvertFrom-Json
$cues = @($data.cues)
$out = Join-Path $dir "approved.json"
function Get-Clock($t) { "{0}:{1:00.0}" -f [math]::Floor($t / 60), ($t % 60) }

$form = New-Object Windows.Forms.Form
$form.Text = "Music: tick what you want. Nothing is added until you approve."
$form.Size = New-Object Drawing.Size(1040, 720); $form.StartPosition = "CenterScreen"
$form.Font = New-Object Drawing.Font("Segoe UI", 10); $form.BackColor = [Drawing.Color]::FromArgb(28, 28, 28); $form.ForeColor = [Drawing.Color]::White
$panel = New-Object Windows.Forms.FlowLayoutPanel
$panel.Dock = "Fill"; $panel.AutoScroll = $true; $panel.FlowDirection = "TopDown"; $panel.WrapContents = $false; $panel.Padding = New-Object Windows.Forms.Padding(14)
$head = New-Object Windows.Forms.Label
$txt = "The mixer's note: " + $data.note + "`r`n`r`nThe mixer cannot hear the tracks: it chose by folder and name. Play each one before you tick it.`r`nYour voice is not changed. The music goes under it, in a new video beside yours."
if ($cues.Count -eq 0) { $txt += "`r`n`r`nThe mixer suggests no music for this video." }
if (@($data.refused).Count -gt 0) { $txt += "`r`n`r`nNot offered, because they have no usable licence note: " + ((@($data.refused) | ForEach-Object { $_.track + " (" + $_.why + ")" }) -join "; ") }
$head.Text = $txt; $head.MaximumSize = New-Object Drawing.Size(960, 0); $head.AutoSize = $true; $head.Margin = New-Object Windows.Forms.Padding(0, 0, 0, 14)
$panel.Controls.Add($head)
$boxes = @()
foreach ($c in $cues) {
    $cb = New-Object Windows.Forms.CheckBox
    $cb.Text = ("{0} to {1}   {2}   ({3})" -f (Get-Clock $c.t0), (Get-Clock $c.t1), $c.track, $c.role)
    $cb.AutoSize = $true; $cb.Font = New-Object Drawing.Font("Segoe UI", 11, [Drawing.FontStyle]::Bold); $cb.ForeColor = [Drawing.Color]::FromArgb(244, 214, 111); $cb.Tag = $c
    $lb = New-Object Windows.Forms.Label
    $where = $(if ($c.under_speech) { "under your voice" } else { "where nobody speaks" })
    $lb.Text = ("{0}`r`n{1} dB quieter than your voice, {2}. Fades in over {3} s, out over {4} s.`r`nLicence: {5}.  Source: {6}{7}" -f $c.why, $c.db_under_voice, $where, $c.fade_in, $c.fade_out, $c.license, $c.source, $(if ($c.credit) { "`r`nMust be credited: " + $c.credit } else { "" }))
    $lb.MaximumSize = New-Object Drawing.Size(940, 0); $lb.AutoSize = $true; $lb.Margin = New-Object Windows.Forms.Padding(22, 2, 0, 4)
    $play = New-Object Windows.Forms.Button
    $play.Text = "Play the track"; $play.Size = New-Object Drawing.Size(150, 30); $play.Margin = New-Object Windows.Forms.Padding(22, 0, 0, 18); $play.ForeColor = [Drawing.Color]::Black; $play.BackColor = [Drawing.Color]::Gainsboro
    $play.Tag = $c.file
    $play.Add_Click({ param($s, $e) if (Test-Path -LiteralPath $s.Tag) { Start-Process -FilePath $s.Tag } })
    $panel.Controls.Add($cb); $panel.Controls.Add($lb); $panel.Controls.Add($play); $boxes += $cb
}
$bar = New-Object Windows.Forms.Panel; $bar.Dock = "Bottom"; $bar.Height = 60; $bar.BackColor = [Drawing.Color]::FromArgb(40, 40, 40)
$use = New-Object Windows.Forms.Button; $use.Text = "Use the ticked music"; $use.Size = New-Object Drawing.Size(240, 38); $use.Location = New-Object Drawing.Point(14, 11)
$use.BackColor = [Drawing.Color]::FromArgb(40, 170, 90); $use.ForeColor = [Drawing.Color]::White; $use.FlatStyle = "Flat"; $use.Enabled = ($cues.Count -gt 0)
$none = New-Object Windows.Forms.Button; $none.Text = "Close: no music"; $none.Size = New-Object Drawing.Size(200, 38); $none.Location = New-Object Drawing.Point(266, 11); $none.ForeColor = [Drawing.Color]::Black; $none.BackColor = [Drawing.Color]::Gainsboro
$save = {
    $ap = @(foreach ($cb in $boxes) { if ($cb.Checked) { $cb.Tag } })
    if ($ap.Count -eq 0) { $form.Close(); return }
    $json = [ordered]@{ approved_at = (Get-Date -Format "yyyy-MM-dd HH:mm"); video = $data.video; approved = $ap } | ConvertTo-Json -Depth 6
    [IO.File]::WriteAllText($out, $json, (New-Object Text.UTF8Encoding($false)))
    $form.Tag = "saved:" + $ap.Count; $form.Close()
}
$use.Add_Click($save); $none.Add_Click({ $form.Close() })
$bar.Controls.Add($use); $bar.Controls.Add($none)
$form.Controls.Add($panel); $form.Controls.Add($bar)
if ($Test) {
    # for a check without a person: -Test "shot=<png>;tick=all" ticks every suggestion, saves a picture of the window, approves
    $o = @{}; foreach ($kv in $Test.Split(";")) { $p = $kv.Split("=", 2); if ($p.Count -eq 2) { $o[$p[0]] = $p[1] } }
    $form.Add_Shown({
        if ($o.tick) { foreach ($cb in $boxes) { $cb.Checked = $true } }
        $form.Refresh(); [Windows.Forms.Application]::DoEvents()
        if ($o.shot) { $bmp = New-Object Drawing.Bitmap($form.Width, $form.Height); $form.DrawToBitmap($bmp, (New-Object Drawing.Rectangle(0, 0, $form.Width, $form.Height))); $bmp.Save($o.shot); $bmp.Dispose() }
        if ($o.tick) { & $save } else { $form.Close() }
    })
}
[void]$form.ShowDialog()
if ("$($form.Tag)".StartsWith("saved")) { Write-Host "MUSIC approved $("$($form.Tag)".Substring(6)) piece(s): $out" } else { Write-Host "MUSIC nothing approved" }
