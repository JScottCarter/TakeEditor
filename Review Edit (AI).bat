@echo off
rem Drag an edit folder onto this file: your own AI reviews it (the same experts as "Edit Take (with review)"),
rem a window shows what it is doing and asks before anything is sent,
rem you get REVIEW.md in the edit's review folder, and a window with a tick box for each fix that would change the words.
rem Nothing in the edit is changed here. To apply the fixes afterwards:
rem   agent_edit.py <take> --from <this edit folder> --review <this edit folder>\review\round_N -- <the options it was built with>
rem Which AI: "ai" in editor_settings.json beside this file (see READ ME.txt). With no setting it uses Claude Code.
if "%~1"=="" (echo Drag an edit folder onto this file. & pause & exit /b)
start "" powershell -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "%~dp0review_window.ps1" "%~1"
