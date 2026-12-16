@echo off
rem Voice control loop. Close this window to quit. Extra flags are passed on to "freefall run".
title Freefall
cd /d "%~dp0"
:loop
".venv\Scripts\python.exe" "scripts\freefall_env.py" run --voice --live --yes-live --provider anthropic:claude-haiku-5-5 --stt parakeet:v3 %*
timeout /t 2 >nul
goto loop
