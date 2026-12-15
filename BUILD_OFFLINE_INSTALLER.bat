@echo off
setlocal EnableExtensions
cd /d "%~dp0"
echo [1/6] Checking build tools
where python >nul 2>&1 || (echo Python missing & exit /b 1)
where npm >nul 2>&1 || (echo Node.js/npm missing & exit /b 1)
if not exist ".venv-offline\Scripts\python.exe" (
    python -m venv .venv-offline || exit /b 1
)
set "PY=.venv-offline\Scripts\python.exe"
"%PY%" -m pip install --disable-pip-version-check -r requirements.txt pyinstaller pytest || exit /b 1
echo [2/6] Installing frontend dependencies
call npm ci || exit /b 1
echo [3/6] Building frontend
call npm run build || exit /b 1
echo [4/6] Generating local demo map if needed
if not exist "maps\demo.mbtiles" "%PY%" tools\generate_demo_map.py || exit /b 1
echo [5/6] Bundling executable
"%PY%" -m PyInstaller -y --distpath release DroneOversight.spec || exit /b 1
echo [6/6] Compiling Windows installer
set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" (
  echo Inno Setup 6 not installed. https://jrsoftware.org/isdl.php
  exit /b 1
)
"%ISCC%" installer\DroneAnalytics.iss || exit /b 1
if not exist "release\DroneAnalytics_Setup.exe" (
  echo Installer was not created & exit /b 1
)
echo SUCCESS: release\DroneAnalytics_Setup.exe
endlocal
