@echo off
rem Take Editor: double-click. A window opens where you pick a take and what to make.
start "" powershell.exe -NoProfile -STA -WindowStyle Hidden -ExecutionPolicy Bypass -File "%~dp0TakeEditor.ps1"
