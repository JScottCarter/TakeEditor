# One-time setup for the Take Editor. Run it from the TakeEditor folder:
#
#     powershell -ExecutionPolicy Bypass -File setup.ps1 -Blender "C:\Path\To\blender.exe"
#
# What it does, in order:
#   1. makes a Python environment in  tts\.venv  (inside this folder)
#   2. installs PyTorch (NVIDIA build by default, -Cpu for a PC without an NVIDIA card)
#   3. installs the packages in requirements.txt
#   4. downloads the three models (about 2.2 GB) into  tts\hf-cache
#   5. remembers where Blender is (the user environment variable TELEPROMPTER_BLENDER)
#
# It changes nothing outside this folder except that one environment variable, and only when -Blender is given.
# Run it again at any time: finished steps are skipped.
param(
    [string]$Blender = "",
    [switch]$Cpu,
    [string]$Python = ""
)
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$tts = Join-Path $here 'tts'
$venv = Join-Path $tts '.venv'
$py = Join-Path $venv 'Scripts\python.exe'
$cache = Join-Path $tts 'hf-cache'

function Step($t) { Write-Host ""; Write-Host "== $t" -ForegroundColor Cyan }

# ---- 1. Python environment
Step "1 of 5  Python environment"
if (Test-Path $py) { Write-Host "already there: $venv" }
else {
    $base = $Python
    if (-not $base) {
        foreach ($v in '3.13', '3.12', '3.11') {
            try { $p = & py "-$v" -c "import sys; print(sys.executable)" 2>$null; if ($LASTEXITCODE -eq 0 -and $p) { $base = $p.Trim(); break } } catch { }
        }
    }
    if (-not $base) { try { $base = (Get-Command python -ErrorAction Stop).Source } catch { } }
    if (-not $base) { throw "Python 3.11, 3.12 or 3.13 was not found. Install it from python.org, or give its path: -Python C:\...\python.exe" }
    $ver = & $base -c "import sys; print('%d.%d' % sys.version_info[:2])"
    if ($ver -notin '3.11', '3.12', '3.13') { throw "Python $ver was found at $base. The editor needs 3.11, 3.12 or 3.13: give one with -Python." }
    Write-Host "using Python $ver at $base"
    New-Item -ItemType Directory -Force $tts | Out-Null
    & $base -m venv $venv
    if (-not (Test-Path $py)) { throw "The Python environment could not be made in $venv" }
}
& $py -m pip install --upgrade pip --quiet

# ---- 2. PyTorch
Step "2 of 5  PyTorch"
$hasTorch = $false
try { & $py -c "import torch" 2>$null; $hasTorch = ($LASTEXITCODE -eq 0) } catch { }
if ($hasTorch) { Write-Host "already installed" }
elseif ($Cpu) { & $py -m pip install torch --index-url https://download.pytorch.org/whl/cpu }
else { & $py -m pip install torch --index-url https://download.pytorch.org/whl/cu128 }
if ($LASTEXITCODE -ne 0) { throw "PyTorch did not install. See INSTALL.md, 'If PyTorch does not install'." }
$gpu = & $py -c "import torch; print('yes' if torch.cuda.is_available() else 'no')"
if ($gpu -eq 'yes') { Write-Host "graphics card found: the slow steps will run on it" }
else { Write-Host "no NVIDIA card in use: everything works, but depth and speech steps run several times slower" -ForegroundColor Yellow }

# ---- 3. the other packages
Step "3 of 5  Packages"
& $py -m pip install -r (Join-Path $here 'requirements.txt') --quiet
if ($LASTEXITCODE -ne 0) { throw "The packages in requirements.txt did not install." }
Write-Host "done"

# ---- 4. models
Step "4 of 5  Models (about 2.2 GB the first time)"
New-Item -ItemType Directory -Force $cache | Out-Null
$env:HF_HOME = $cache
$env:HF_HUB_OFFLINE = '0'
$code = @'
from huggingface_hub import snapshot_download
T = ["*.json", "*.txt"]
for name, what, files in (("openai/whisper-small.en", "speech to text, 0.9 GB", T + ["model.safetensors"]),
                          ("facebook/wav2vec2-large-960h-lv60-self", "word-for-word second hearing, 1.2 GB", T + ["pytorch_model.bin"]),
                          ("depth-anything/Depth-Anything-V2-Small-hf", "depth for the background blur, 0.1 GB", T + ["model.safetensors"])):
    print("  %s (%s)" % (name, what), flush=True)
    snapshot_download(name, allow_patterns=files)
'@
& $py -c $code
if ($LASTEXITCODE -ne 0) { throw "A model did not download. Check the internet connection and run setup.ps1 again; finished ones are kept." }
Write-Host "done: after this the editor never goes online for its models"

# ---- 5. Blender
Step "5 of 5  Blender"
$beside = Join-Path $here '..\Blender\blender-5.2.3\blender.exe'
if ($Blender) {
    if (-not (Test-Path $Blender)) { throw "No blender.exe at $Blender" }
    [Environment]::SetEnvironmentVariable('TELEPROMPTER_BLENDER', (Resolve-Path $Blender).Path, 'User')
    Write-Host "remembered: TELEPROMPTER_BLENDER = $((Resolve-Path $Blender).Path)"
    Write-Host "(a user environment variable; remove it in Windows' 'Edit environment variables for your account')"
}
elseif ($env:TELEPROMPTER_BLENDER -and (Test-Path $env:TELEPROMPTER_BLENDER)) { Write-Host "already set: $env:TELEPROMPTER_BLENDER" }
elseif (Test-Path $beside) { Write-Host "found beside this folder: $((Resolve-Path $beside).Path)" }
else {
    Write-Host "Blender is not set up yet. Download Blender 5.2 LTS from blender.org, then run:" -ForegroundColor Yellow
    Write-Host '    powershell -ExecutionPolicy Bypass -File setup.ps1 -Blender "C:\Path\To\blender.exe"' -ForegroundColor Yellow
}

Write-Host ""
Write-Host "Setup finished. Double-click 'Take Editor.bat' to start (sign out and in once if Blender was just set)." -ForegroundColor Green
