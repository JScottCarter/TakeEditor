@echo off
rem Drag the chosen takes (one per segment) onto this file. They are joined in FILE-NAME order,
rem trimmed to the first and last word, cleaned with the Sound check's voice settings (voice_profile.json beside the
rem takes), pauses tightened (the list is in podcast_pauses.txt, with possible misspeaks to check by ear; add
rem --no-trim to the last line to keep the pauses as spoken), set to -16 LUFS, and saved as podcast.wav + podcast.mp3
rem in a "podcast" folder beside the takes folder. Music: also drop a file named music... (played on its own after
rem part 1) and / or bed... (quietly under the voice); set where and how loud on the MUSIC line below.
rem Name segment scripts part1, part2, ... so the order is right.
if "%~1"=="" (echo Drag one take per segment onto this file. & pause & exit /b)
set "BL=%~dp0..\Blender\blender-5.2.3\blender.exe"
rem Runs Blender through run_fast.ps1 (no Windows power throttling, Above Normal priority) when it is there.
rem This folder, kept now: the "shift" in the loop below also moves %0, and after it %~dp0 is the takes folder.
set "HERE=%~dp0"
set "RUN="
if exist "%HERE%..\Blender\tools\run_fast.ps1" set RUN=powershell -NoProfile -ExecutionPolicy Bypass -File "%HERE%..\Blender\tools\run_fast.ps1"
set MUSIC=--music-after 1 --music-start 0 --music-len 600 --music-db -2 --bed-db -24
set ARGS=
:loop
if "%~1"=="" goto run
set ARGS=%ARGS% --seg "%~1"
shift
goto loop
:run
rem --python-exit-code: without it Blender reports success even when the script stopped on an error.
%RUN% "%BL%" -b --factory-startup --python-exit-code 1 -P "%HERE%edit_podcast.py" -- --sort --clean %MUSIC% %ARGS%
set "RC=%errorlevel%"
echo.
if not "%RC%"=="0" (echo It did not finish: see the lines above. No podcast was made.) else (echo Done. Check the length line above against 7-9 minutes.)
pause
