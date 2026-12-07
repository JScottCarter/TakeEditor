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
"%PY%" "%~dp0agent_edit.py" --ai-default claude_code --ask %*
echo.
pause
