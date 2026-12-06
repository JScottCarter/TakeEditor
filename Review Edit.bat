@echo off
rem Drag an edit folder onto this file: it writes the review packet and tells you what to paste into your AI chat
rem app. Nothing is sent from here. After saving the replies, drag the folder here again to get REVIEW.md.
if "%~1"=="" (echo Drag an edit folder onto this file. & pause & exit /b)
set "PY=%~dp0..\Blender\tts\.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=%~dp0tts\.venv\Scripts\python.exe"
"%PY%" "%~dp0review_run.py" "%~1" --provider manual
if exist "%~1\review\round_1\findings_*.json" "%PY%" "%~dp0review_run.py" "%~1" --merge-only
echo.
pause
