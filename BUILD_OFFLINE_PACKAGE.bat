@echo off
setlocal EnableExtensions
cd /d "%~dp0"
echo [1/5] Checking build tools
where python >nul 2>&1 || (echo Python missing & exit /b 1)
where npm >nul 2>&1 || (echo Node.js/npm missing & exit /b 1)
if not exist ".venv-offline\Scripts\python.exe" (
    python -m venv .venv-offline || exit /b 1
)
set "PY=.venv-offline\Scripts\python.exe"
"%PY%" -m pip install --disable-pip-version-check -r requirements.txt pyinstaller pytest || exit /b 1
echo [2/5] Installing frontend dependencies
call npm ci || exit /b 1
echo [3/5] Building frontend
call npm run build || exit /b 1
echo [4/5] Generating local demo grid if needed
if not exist "maps\demo.mbtiles" (
    "%PY%" tools\generate_demo_map.py || exit /b 1
)
echo [5/5] Bundling portable application
"%PY%" -m PyInstaller -y --distpath release DroneOversight.spec || exit /b 1
if not exist "release\DroneOversight\maps" mkdir "release\DroneOversight\maps"
for %%M in (demo street dark satellite terrain) do (
    if exist "maps\%%M.mbtiles" (
        copy /y "maps\%%M.mbtiles" "release\DroneOversight\maps\%%M.mbtiles" >nul || exit /b 1
    )
)
copy /y RUN_OFFLINE.bat "release\DroneOversight\RUN_OFFLINE.bat" >nul || exit /b 1
copy /y OFFLINE_MAPS.md "release\DroneOversight\OFFLINE_MAPS.md" >nul || exit /b 1
if /i "%~1"=="--installer-only" exit /b 0
powershell -NoProfile -Command "Compress-Archive -Path 'release\DroneOversight\*' -DestinationPath 'release\DroneAnalytics_Offline_Windows.zip' -Force" || exit /b 1
echo SUCCESS: release\DroneAnalytics_Offline_Windows.zip
endlocal
