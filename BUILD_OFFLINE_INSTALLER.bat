@echo off
setlocal EnableExtensions
cd /d "%~dp0"
call BUILD_OFFLINE_PACKAGE.bat --installer-only || exit /b 1
echo Compiling Windows installer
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
