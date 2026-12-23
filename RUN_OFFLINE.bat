@echo off
setlocal
cd /d "%~dp0"
if exist "DroneOversight.exe" (
    "DroneOversight.exe" --offline
    exit /b
)
if exist "release\DroneOversight\DroneOversight.exe" (
    "release\DroneOversight\DroneOversight.exe" --offline
    exit /b
)
if exist ".venv-offline\Scripts\python.exe" (
    ".venv-offline\Scripts\python.exe" run.py --offline
    exit /b
)
if not exist ".venv\Scripts\python.exe" (
    echo Offline runtime is missing. Build the portable Windows package on a connected computer first.
    pause
    exit /b 1
)
".venv\Scripts\python.exe" run.py --offline
pause
