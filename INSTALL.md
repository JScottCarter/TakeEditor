# Installing the Take Editor

Windows 10 or 11 only. The editor uses Windows' own face detector and C# compiler, so it does not run on macOS or Linux.

## What you need

| | | |
|---|---|---|
| **Windows** | 10 or 11 | PowerShell and .NET Framework come with it |
| **Python** | 3.11, 3.12 or 3.13 | from [python.org](https://www.python.org/downloads/windows/) |
| **Blender** | 5.2 LTS | from [blender.org](https://www.blender.org/download/lts/). The portable .zip is fine; no add-ons needed |
| **Graphics card** | NVIDIA, 6 GB or more, recommended | without one everything still works, several times slower |
| **Disk** | about 8 GB | 3 GB PyTorch, 2.2 GB models, Blender, room for working files |

Optional:

- **Claude Code**, signed in, for the AI review. Without it the editor still makes, checks and fixes videos on the PC alone.
- **ffmpeg**, only for the alternative renderer and the timeline export. Blender carries its own for normal use.

## Setup

1. Download this repository (green **Code** button, **Download ZIP**) and unzip it, or clone it:

   ```powershell
   git clone https://github.com/JScottCarter/TakeEditor.git
   ```

2. Install Python and unpack Blender if you have not already. Note where `blender.exe` is.

3. Open PowerShell in the TakeEditor folder and run the setup script with the path to your `blender.exe`:

   ```powershell
   powershell -ExecutionPolicy Bypass -File setup.ps1 -Blender "C:\Tools\blender-5.2\blender.exe"
   ```

   On a PC without an NVIDIA card add `-Cpu`.

   The script takes 10 to 20 minutes, most of it downloading. It:

   1. makes a Python environment in `tts\.venv` inside the TakeEditor folder
   2. installs PyTorch
   3. installs the packages in `requirements.txt`
   4. downloads three models (2.2 GB) into `tts\hf-cache`
   5. saves the Blender path in the user environment variable `TELEPROMPTER_BLENDER`

   Nothing else on the PC is changed. Running it again skips what is already done.

4. Sign out of Windows and back in once, so the Blender path is seen.

5. Double-click **Take Editor.bat**.

## First video

1. In the window, click **Choose a file...** and pick any video of someone talking to the camera.
2. Leave **Make the video** selected. Tick **Wide**, **Tall** or both.
3. For a first try set Look to **No look**. It is much quicker.
4. Click **Make the video**.

Allow about three minutes for each minute of video the first time. The result, the captions and the check's report
land in an `edit` folder beside the video's folder.

## The models

All three run on your PC. After setup the editor never goes online for them.

| Model | Used for | Size | License |
|---|---|---|---|
| `openai/whisper-small.en` | speech to text, word times | 0.9 GB | Apache-2.0 |
| `facebook/wav2vec2-large-960h-lv60-self` | a second, word-for-word hearing | 1.2 GB | Apache-2.0 |
| `depth-anything/Depth-Anything-V2-Small-hf` | depth for the background blur | 0.1 GB | Apache-2.0 |

English only for now: both speech models are English models.

## Where things are found

The editor looks in these places, in this order. An environment variable always wins.

| What | Environment variable | Otherwise |
|---|---|---|
| Python environment | `TAKEEDITOR_PYTHON` (python.exe), `TELEPROMPTER_TTS` (the folder holding `.venv` and `hf-cache`) | `tts\` in this folder, then `..\tts\`, then `..\Blender\tts\` |
| Blender | `TELEPROMPTER_BLENDER` (blender.exe) | `..\Blender\blender-5.2.3\blender.exe` |
| ffmpeg (optional) | `TAKEEDITOR_FFMPEG` (ffmpeg.exe) | `..\TakeEditor_tools\ffmpeg\*\bin`, then the PATH |
| Depth frames (large, temporary) | `TELEPROMPTER_DEPTH` | `%LOCALAPPDATA%\Teleprompter\depth` |
| Takes listed in the window | | `Documents\Teleprompter` |

The names say "Teleprompter" because the editor began as part of the
[Teleprompter](https://github.com/JScottCarter/Teleprompter). It does not need it.

## If something goes wrong

**"Blender was not found"**
Run setup again with `-Blender "<path to blender.exe>"`, then sign out and in.

**If PyTorch does not install**
The script installs the CUDA 12.8 build, which suits NVIDIA 20-series cards and newer with a current driver. For
another card pick the command for it at [pytorch.org](https://pytorch.org/get-started/locally/), run it with
`tts\.venv\Scripts\python.exe -m pip install ...`, then run setup again.

**Windows blocks a program (Smart App Control)**
The editor has no .exe of its own, which is why it starts through `Take Editor.bat`. If Smart App Control blocks
Python itself, install Python from python.org or the Microsoft Store rather than a third-party build.

**A model did not download**
Run setup again. Finished downloads are kept.

**The window opens and closes at once**
Run this in PowerShell from the TakeEditor folder to see the reason:

```powershell
powershell -ExecutionPolicy Bypass -File TakeEditor.ps1
```

## Removing it

Delete the TakeEditor folder. Then, if you set it, remove `TELEPROMPTER_BLENDER` in Windows' "Edit environment
variables for your account", and delete `%LOCALAPPDATA%\Teleprompter` and `%LOCALAPPDATA%\TakeEditor`.
