@echo off
rem Drag a take onto this file: it is edited, checked, and the faults a computer can fix are fixed (never a word).
rem Each try is its own folder beside the takes folder; the best one is copied to WATCH with a REVIEW text.
if "%~1"=="" (echo Drag a take onto this file. & pause & exit /b)
set "PY=%~dp0..\Blender\tts\.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=%~dp0tts\.venv\Scripts\python.exe"
rem --ai off: this file never uses an AI, whatever editor_settings.json says. Nothing leaves the PC.
rem A dragged path with an ampersand in it and no space arrives cut in two (Windows does not quote it). The whole
rem command line is still in CMDCMDLINE: drop_args.py reads the dragged paths from there. Typed at a prompt, %* is used.
setlocal EnableDelayedExpansion
set "TE_DROP=!cmdcmdline!"
set "TE_BAT=%~nx0"
if "!TE_DROP:%~nx0=!"=="!TE_DROP!" goto typed
"%PY%" "%~dp0drop_args.py" agent_edit.py --ai off
echo.
pause
rem "exit", not "exit /b": the rest of a path cut at an ampersand must not be run as a command after this file ends.
exit
:typed
setlocal DisableDelayedExpansion
"%PY%" "%~dp0agent_edit.py" --ai off %*
echo.
pause
