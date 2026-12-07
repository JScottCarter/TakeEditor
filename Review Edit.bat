@echo off
rem Drag an edit folder onto this file: it writes the review packet and tells you what to paste into your AI chat
rem app. Nothing is sent from here. After saving the replies, drag the folder here again: you get REVIEW.md and a
rem window with a tick box for each fix that would change the words. Then, to apply the fixes:
rem   agent_edit.py <take> --from <this edit folder> --review <this edit folder>\review\round_N -- <the options it was built with>
rem One call does both visits: with no replies saved yet it writes the packet and the paste instructions; with the
rem replies saved it merges them and opens the tick-box window. A rebuilt edit gets a new round folder by itself.
rem A second word after the folder is the take's name, for a folder that holds the videos of more than one take.
if "%~1"=="" (echo Drag an edit folder onto this file. & pause & exit /b)
set "PY=%~dp0..\Blender\tts\.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=%~dp0tts\.venv\Scripts\python.exe"
if "%~2"=="" ("%PY%" "%~dp0review_run.py" "%~1" --provider manual --decide) else ("%PY%" "%~dp0review_run.py" "%~1" --provider manual --decide --take "%~2")
echo.
pause
