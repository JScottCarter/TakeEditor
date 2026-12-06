@echo off
rem Drag a take onto this file: it is edited, checked, and the faults a computer can fix are fixed (never a word).
rem Each try is its own folder beside the takes folder; the best one is copied to WATCH with a REVIEW text.
if "%~1"=="" (echo Drag a take onto this file. & pause & exit /b)
set "PY=%~dp0..\Blender\tts\.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=%~dp0tts\.venv\Scripts\python.exe"
"%PY%" "%~dp0agent_edit.py" %*
echo.
pause
