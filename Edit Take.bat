@echo off
rem Drag one or more takes onto this file: a first-pass edit of each, in the "edit" folder beside the takes folder.
rem   <take>_16x9.mp4 (YouTube, subtitles in <take>_16x9.srt) and <take>_9x16.mp4 (Shorts/Reels/TikTok, captions burned in)
rem Punch-in cuts follow your face and land where sentences start; the look is the one picked in the Look window
rem (its name is in looks\_active.txt; "evening" if none was picked).
rem To remove a stumble, run make_edit.py from a command line with --cut 45.6-51.1 (take seconds).
if "%~1"=="" (echo Drag one or more takes onto this file. & pause & exit /b)
set "PY=%~dp0..\Blender\tts\.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=%~dp0tts\.venv\Scripts\python.exe"
rem A dragged path with an ampersand in it and no space arrives cut in two (Windows does not quote it). The whole
rem command line is still in CMDCMDLINE: drop_args.py reads the dragged paths from there. Typed at a prompt, %* is used.
setlocal EnableDelayedExpansion
set "TE_DROP=!cmdcmdline!"
set "TE_BAT=%~nx0"
if "!TE_DROP:%~nx0=!"=="!TE_DROP!" goto typed
"%PY%" "%~dp0drop_args.py" make_edit.py
echo.
pause
rem "exit", not "exit /b": the rest of a path cut at an ampersand must not be run as a command after this file ends.
exit
:typed
setlocal DisableDelayedExpansion
"%PY%" "%~dp0make_edit.py" %*
echo.
pause
