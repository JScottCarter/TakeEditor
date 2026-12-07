@echo off
rem Drag a take onto this file. It is edited and checked, the faults a computer can fix are fixed, and then the
rem expert reviewers (your own AI) read the measurements and ask for fixes. Fixes that change no words are made.
rem Anything that would change the words opens a window with a tick box for each: nothing is done without your yes.
rem Which AI: "ai" in editor_settings.json (see READ ME.txt). With no setting it uses Claude Code, signed in as you.
rem What is sent: the captions, the measurements and (only if you set the pictures tier) small stills. No video or sound.
if "%~1"=="" (echo Drag a take onto this file. & pause & exit /b)
set "PY=%~dp0..\Blender\tts\.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=%~dp0tts\.venv\Scripts\python.exe"
rem Before anything is built it says what would be sent and to whom, and asks y or n. With n it carries on with no AI.
rem A dragged path with an ampersand in it and no space arrives cut in two (Windows does not quote it). The whole
rem command line is still in CMDCMDLINE: drop_args.py reads the dragged paths from there. Typed at a prompt, %* is used.
setlocal EnableDelayedExpansion
set "TE_DROP=!cmdcmdline!"
set "TE_BAT=%~nx0"
if "!TE_DROP:%~nx0=!"=="!TE_DROP!" goto typed
"%PY%" "%~dp0drop_args.py" agent_edit.py --ai-default claude_code --ask
echo.
pause
rem "exit", not "exit /b": the rest of a path cut at an ampersand must not be run as a command after this file ends.
exit
:typed
setlocal DisableDelayedExpansion
"%PY%" "%~dp0agent_edit.py" --ai-default claude_code --ask %*
echo.
pause
