@echo off
rem Drag an edit folder onto this file: it writes the review packet and tells you what to paste into your AI chat
rem app. Nothing is sent from here. After saving the replies, drag the folder here again: you get REVIEW.md and a
rem window with a tick box for each fix that would change the words. Then, to apply the fixes:
rem   agent_edit.py <take> --from <this edit folder> --review <this edit folder>\review\round_1 -- <the options it was built with>
if "%~1"=="" (echo Drag an edit folder onto this file. & pause & exit /b)
set "PY=%~dp0..\Blender\tts\.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=%~dp0tts\.venv\Scripts\python.exe"
"%PY%" "%~dp0review_run.py" "%~1" --provider manual
if exist "%~1\review\round_1\findings_*.json" (
  "%PY%" "%~dp0review_run.py" "%~1" --merge-only
  powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0review_decide.ps1" "%~1\review\round_1"
)
echo.
pause
