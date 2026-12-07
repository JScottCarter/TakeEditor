# The yes/no list: the reviewers' fixes that would change the words (a cut, a caption's wording, a line to record
# again). Nothing here is done until you tick it. Writes decisions.json in the round folder.
#   powershell -ExecutionPolicy Bypass -File review_decide.ps1 "<edit>\review\round_1"
param([Parameter(Mandatory = $true)][string]$Round)
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
$file = Join-Path $Round "findings.json"
if (-not (Test-Path $file)) { Write-Host "DECIDE there are no review answers in this folder yet: $Round. Run the review first (Review Edit.bat)."; exit 1 }
$all = (Get-Content $file -Raw -Encoding UTF8 | ConvertFrom-Json).findings
$items = @($all | Where-Object { $_.group -eq "yes" })
if ($items.Count -eq 0) { Write-Host "DECIDE nothing needs your yes"; exit 0 }
$out = Join-Path $Round "decisions.json"
$old = @{}
if (Test-Path $out) { foreach ($d in (Get-Content $out -Raw -Encoding UTF8 | ConvertFrom-Json).decisions) { $old[$d.key] = $d.answer } }

function Get-Key($f) { "{0}@{1:0.0}" -f $f.action.type, [double]$f.t0 }
function Get-Clock($t) { "{0}:{1:00.0}" -f [math]::Floor($t / 60), ($t % 60) }
function Get-Ask($f) {
    switch ($f.action.type) {
        "cut" { "Cut {0} to {1} out of the video" -f (Get-Clock $f.action.t0), (Get-Clock $f.action.t1) }
        "caption_text" { "Change the caption at {0} to: {1}" -f (Get-Clock $f.action.t), ($f.action.text -replace "`n", " / ") }
        "pickup_needed" { "Record {0} to {1} again (it is only noted: you record it)" -f (Get-Clock $f.action.t0), (Get-Clock $f.action.t1) }
        default { $f.action.type }
    }
}

$form = New-Object Windows.Forms.Form
$form.Text = "Review: these change the words. Tick the ones you want."
$form.Size = New-Object Drawing.Size(980, 640); $form.StartPosition = "CenterScreen"; $form.TopMost = $true
$form.Font = New-Object Drawing.Font("Segoe UI", 10)
$panel = New-Object Windows.Forms.FlowLayoutPanel
$panel.Dock = "Fill"; $panel.AutoScroll = $true; $panel.FlowDirection = "TopDown"; $panel.WrapContents = $false; $panel.Padding = New-Object Windows.Forms.Padding(12)
$boxes = @()
foreach ($f in $items) {
    $cb = New-Object Windows.Forms.CheckBox
    $cb.Text = "YES:  " + (Get-Ask $f); $cb.AutoSize = $true; $cb.Font = New-Object Drawing.Font("Segoe UI", 10, [Drawing.FontStyle]::Bold)
    $cb.Checked = ($old[(Get-Key $f)] -eq "yes"); $cb.Tag = $f
    $lb = New-Object Windows.Forms.Label
    $sev = @{ fail = "a fault"; warn = "a warning"; note = "a note" }[[string]$f.severity]; if (-not $sev) { $sev = $f.severity }
    $lb.Text = ("{0}, {1}:  {2}" -f ($f.by -join " + "), $sev, $f.what)
    $lb.MaximumSize = New-Object Drawing.Size(900, 0); $lb.AutoSize = $true; $lb.Margin = New-Object Windows.Forms.Padding(22, 0, 0, 14)
    $panel.Controls.Add($cb); $panel.Controls.Add($lb); $boxes += $cb
}
$bar = New-Object Windows.Forms.Panel; $bar.Dock = "Bottom"; $bar.Height = 56
$save = New-Object Windows.Forms.Button; $save.Text = "Save my answers"; $save.Size = New-Object Drawing.Size(180, 36); $save.Location = New-Object Drawing.Point(12, 10)
$none = New-Object Windows.Forms.Button; $none.Text = "Close without saving"; $none.Size = New-Object Drawing.Size(180, 36); $none.Location = New-Object Drawing.Point(204, 10)
$save.Add_Click({
    $dec = @(foreach ($cb in $boxes) { $f = $cb.Tag; [ordered]@{ key = (Get-Key $f); answer = $(if ($cb.Checked) { "yes" } else { "no" }); ask = (Get-Ask $f); action = $f.action } })
    $json = [ordered]@{ decided = (Get-Date -Format "yyyy-MM-dd HH:mm"); decisions = $dec } | ConvertTo-Json -Depth 6
    [IO.File]::WriteAllText($out, $json, (New-Object Text.UTF8Encoding($false)))
    $form.Tag = "saved"; $form.Close()
})
$none.Add_Click({ $form.Close() })
$bar.Controls.Add($save); $bar.Controls.Add($none)
$form.Controls.Add($panel); $form.Controls.Add($bar)
[void]$form.ShowDialog()
if ($form.Tag -eq "saved") { Write-Host "DECIDE saved $out" } else { Write-Host "DECIDE nothing saved" }
