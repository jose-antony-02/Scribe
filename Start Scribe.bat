@echo off
title Scribe - meeting notes
cd /d "%~dp0"
set /p TITLE="Meeting title (Enter for 'Daily Meeting'): "
if "%TITLE%"=="" set TITLE=Daily Meeting
python meeting_notes.py --title "%TITLE%"
pause
