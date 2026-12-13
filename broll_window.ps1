# The b-roll list: every moment the expert named, with the pictures the free libraries returned for it.
# Click a picture to choose it for that moment (click again to un-choose). Nothing is put in the video and nothing
# is downloaded until you press "Use the chosen pictures". Writes approved.json in <edit>\broll.
#   powershell -ExecutionPolicy Bypass -File broll_window.ps1 "<edit folder>"
param([Parameter(Mandatory = $true)][string]$Edit, [string]$Test = "")
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
$dir = Join-Path $Edit "broll"
$file = Join-Path $dir "broll.json"
if (-not (Test-Path $file)) { Write-Host "BROLL there is no b-roll list in this folder yet: $Edit. Run the b-roll research first."; exit 1 }
$data = Get-Content $file -Raw -Encoding UTF8 | ConvertFrom-Json
$moments = @($data.moments | Where-Object { @($_.candidates).Count -gt 0 })
if ($moments.Count -eq 0) { Write-Host "BROLL the research found no usable picture for any moment."; exit 0 }
$out = Join-Path $dir "approved.json"
$old = @{}
if (Test-Path $out) { foreach ($d in (Get-Content $out -Raw -Encoding UTF8 | ConvertFrom-Json).approved) { $old[("{0:0.00}" -f [double]$d.t0)] = $d.candidate.id } }

function Get-Clock($t) { "{0}:{1:00.0}" -f [math]::Floor($t / 60), ($t % 60) }
$green = [Drawing.Color]::FromArgb(40, 170, 90); $plain = [Drawing.Color]::FromArgb(60, 60, 60)
$licence = @{ pd = "Public domain"; cc0 = "CC0 (no rights reserved)"; by = "CC BY: must be credited"; "by-sa" = "CC BY-SA: must be credited, shared alike" }

$form = New-Object Windows.Forms.Form
$form.Text = "B-roll: choose the pictures. Nothing is added until you approve."
$form.Size = New-Object Drawing.Size(1180, 820); $form.StartPosition = "CenterScreen"
$form.Font = New-Object Drawing.Font("Segoe UI", 10); $form.BackColor = [Drawing.Color]::FromArgb(28, 28, 28); $form.ForeColor = [Drawing.Color]::White
$panel = New-Object Windows.Forms.FlowLayoutPanel
$panel.Dock = "Fill"; $panel.AutoScroll = $true; $panel.FlowDirection = "TopDown"; $panel.WrapContents = $false; $panel.Padding = New-Object Windows.Forms.Padding(14)

$head = New-Object Windows.Forms.Label
$head.Text = "The expert's note: " + $data.note + "`r`n`r`nFor each moment below, click the picture you want (or none: your face stays). While it shows, you carry on talking in a circle in the corner.`r`nEvery picture here is marked free to use by its library" + $(if ($data.with_credit) { ", some with a credit line that will be written for you" } else { " (public domain or CC0)" }) + ". Look at each one before you publish."
$head.MaximumSize = New-Object Drawing.Size(1100, 0); $head.AutoSize = $true; $head.Margin = New-Object Windows.Forms.Padding(0, 0, 0, 14)
$panel.Controls.Add($head)

$script:chosen = @{}          # moment index -> candidate
$script:tiles = @{}           # moment index -> list of tile panels
$mi = 0
foreach ($m in $moments) {
    $idx = $mi; $mi++
    $t = New-Object Windows.Forms.Label
    $t.Text = ("{0} to {1}   ({2:0.0} s)" -f (Get-Clock $m.t0), (Get-Clock $m.t1), ($m.t1 - $m.t0))
    $t.Font = New-Object Drawing.Font("Segoe UI", 12, [Drawing.FontStyle]::Bold); $t.AutoSize = $true; $t.ForeColor = [Drawing.Color]::FromArgb(244, 214, 111)
    $l = New-Object Windows.Forms.Label
    $l.Text = "You say: `"" + $m.line + "`"`r`nShow: " + $m.show
    $l.MaximumSize = New-Object Drawing.Size(1100, 0); $l.AutoSize = $true; $l.Margin = New-Object Windows.Forms.Padding(3, 2, 0, 6)
    $row = New-Object Windows.Forms.FlowLayoutPanel
    $row.AutoSize = $true; $row.WrapContents = $true; $row.MaximumSize = New-Object Drawing.Size(1110, 0); $row.Margin = New-Object Windows.Forms.Padding(0, 0, 0, 18)
    $script:tiles[$idx] = New-Object System.Collections.ArrayList
    foreach ($c in @($m.candidates)) {
        $tile = New-Object Windows.Forms.Panel
        $tile.Size = New-Object Drawing.Size(264, 262); $tile.Padding = New-Object Windows.Forms.Padding(4); $tile.BackColor = $plain; $tile.Margin = New-Object Windows.Forms.Padding(0, 0, 10, 10)
        $pb = New-Object Windows.Forms.PictureBox
        $pb.Size = New-Object Drawing.Size(256, 160); $pb.Location = New-Object Drawing.Point(4, 4); $pb.SizeMode = "Zoom"; $pb.BackColor = [Drawing.Color]::Black; $pb.Cursor = "Hand"
        try { $bytes = [IO.File]::ReadAllBytes((Join-Path $dir $c.thumb_file)); $pb.Image = [Drawing.Image]::FromStream((New-Object IO.MemoryStream(, $bytes))) } catch { }
        $cap = New-Object Windows.Forms.Label
        $kind = $(if ($c.video) { "FILM  " } else { "" })
        $cap.Text = $kind + $c.title
        $cap.Location = New-Object Drawing.Point(6, 168); $cap.Size = New-Object Drawing.Size(252, 40); $cap.Font = New-Object Drawing.Font("Segoe UI", 8.5); $cap.BackColor = $plain
        $lic = New-Object Windows.Forms.Label
        $lt = $licence[[string]$c.licence]; if (-not $lt) { $lt = $c.licence }
        $lic.Text = $lt + "  |  " + @{ commons = "Wikimedia Commons"; loc = "Library of Congress"; nasa = "NASA"; archive = "Internet Archive" }[[string]$c.source]
        $lic.Location = New-Object Drawing.Point(6, 210); $lic.Size = New-Object Drawing.Size(252, 18); $lic.Font = New-Object Drawing.Font("Segoe UI", 8); $lic.ForeColor = [Drawing.Color]::FromArgb(170, 220, 180); $lic.BackColor = $plain
        $lnk = New-Object Windows.Forms.LinkLabel
        $lnk.Text = "Open its page (licence and source)"; $lnk.Location = New-Object Drawing.Point(6, 232); $lnk.Size = New-Object Drawing.Size(252, 20); $lnk.Font = New-Object Drawing.Font("Segoe UI", 8); $lnk.LinkColor = [Drawing.Color]::FromArgb(140, 190, 255); $lnk.BackColor = $plain
        $lnk.Tag = $c.page
        $lnk.Add_LinkClicked({ param($s, $e) if ($s.Tag -match '^https://') { Start-Process $s.Tag } })
        $tile.Tag = @{ m = $idx; c = $c }
        $pick = {
            param($s, $e)
            $tl = $s; while ($tl -and -not ($tl.Tag -is [hashtable])) { $tl = $tl.Parent }
            $k = $tl.Tag.m
            $was = $script:chosen[$k]
            foreach ($o in $script:tiles[$k]) { $o.BackColor = $plain }
            if ($was -and $was.id -eq $tl.Tag.c.id) { $script:chosen.Remove($k) } else { $script:chosen[$k] = $tl.Tag.c; $tl.BackColor = $green }
            $n = $script:chosen.Count
            $use.Text = $(if ($n -eq 0) { "Use the chosen pictures" } elseif ($n -eq 1) { "Use the 1 chosen picture" } else { "Use the $n chosen pictures" }); $use.Enabled = ($n -gt 0)
        }
        $pb.Add_Click($pick); $cap.Add_Click($pick); $tile.Add_Click($pick)
        $tile.Controls.Add($pb); $tile.Controls.Add($cap); $tile.Controls.Add($lic); $tile.Controls.Add($lnk)
        [void]$script:tiles[$idx].Add($tile); $row.Controls.Add($tile)
        if ($old[("{0:0.00}" -f [double]$m.t0)] -eq $c.id) { $script:chosen[$idx] = $c; $tile.BackColor = $green }
    }
    $panel.Controls.Add($t); $panel.Controls.Add($l); $panel.Controls.Add($row)
}
$bar = New-Object Windows.Forms.Panel; $bar.Dock = "Bottom"; $bar.Height = 60; $bar.BackColor = [Drawing.Color]::FromArgb(40, 40, 40)
$use = New-Object Windows.Forms.Button; $use.Text = "Use the chosen pictures"; $use.Size = New-Object Drawing.Size(260, 38); $use.Location = New-Object Drawing.Point(14, 11); $use.Enabled = ($script:chosen.Count -gt 0)
$use.BackColor = $green; $use.ForeColor = [Drawing.Color]::White; $use.FlatStyle = "Flat"
$none = New-Object Windows.Forms.Button; $none.Text = "Close: no b-roll"; $none.Size = New-Object Drawing.Size(200, 38); $none.Location = New-Object Drawing.Point(286, 11); $none.ForeColor = [Drawing.Color]::Black; $none.BackColor = [Drawing.Color]::Gainsboro
$say = New-Object Windows.Forms.Label; $say.Text = "Approving downloads only the pictures you chose, then makes a new video beside the old one."; $say.AutoSize = $true; $say.Location = New-Object Drawing.Point(504, 21)
$save = {
    $ap = @(foreach ($k in ($script:chosen.Keys | Sort-Object)) { $m = $moments[$k]; [ordered]@{ t0 = $m.t0; t1 = $m.t1; line = $m.line; show = $m.show; candidate = $script:chosen[$k] } })
    $json = [ordered]@{ approved_at = (Get-Date -Format "yyyy-MM-dd HH:mm"); video = $data.video; approved = $ap } | ConvertTo-Json -Depth 8
    [IO.File]::WriteAllText($out, $json, (New-Object Text.UTF8Encoding($false)))
    $form.Tag = "saved"; $form.Close()
}
$use.Add_Click($save)
$none.Add_Click({ $form.Close() })
$bar.Controls.Add($use); $bar.Controls.Add($none); $bar.Controls.Add($say)
$form.Controls.Add($panel); $form.Controls.Add($bar)
if ($Test) {
    # for a check without a person: -Test "shot=<png>;pick=1,1,1" picks the Nth picture of each moment, saves a picture of the window, approves
    $o = @{}; foreach ($kv in $Test.Split(";")) { $p = $kv.Split("=", 2); if ($p.Count -eq 2) { $o[$p[0]] = $p[1] } }
    $form.Add_Shown({
        $form.Refresh(); [Windows.Forms.Application]::DoEvents()
        if ($o.pick) { $n = 0; foreach ($v in $o.pick.Split(",")) { $i = [int]$v; if ($i -gt 0 -and $n -lt $script:tiles.Count -and $i -le $script:tiles[$n].Count) { & $pick $script:tiles[$n][$i - 1] $null }; $n++ } }
        $form.Refresh(); [Windows.Forms.Application]::DoEvents()
        if ($o.shot) { $bmp = New-Object Drawing.Bitmap($form.Width, $form.Height); $form.DrawToBitmap($bmp, (New-Object Drawing.Rectangle(0, 0, $form.Width, $form.Height))); $bmp.Save($o.shot); $bmp.Dispose() }
        if ($o.pick) { & $save } else { $form.Close() }
    })
}
[void]$form.ShowDialog()
if ($form.Tag -eq "saved") { Write-Host "BROLL approved $($script:chosen.Count) picture(s): $out" } else { Write-Host "BROLL nothing approved" }
