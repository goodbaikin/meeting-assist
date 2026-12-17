@echo off
cd /d "%~dp0"
.venv\Scripts\python.exe -m meeting_assist %*
