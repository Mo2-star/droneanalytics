# DroneAnalytics — offline Windows edition

This integration keeps the current GitHub code (including live MAVLink and camera
features), uses local raster MBTiles by default, with an explicit OpenStreetMap online option during a normal launch,
and adds a Windows installer workflow. Running the application does not require
an internet connection. A physical MAVLink connection to a drone may still use
an isolated local network or UDP/TCP and is not the same as internet access.

## 1. Get the source

Clone this repository (or pull the branch that includes Offline Map Manager):

```powershell
git clone https://github.com/Mo2-star/droneanalytics.git
cd droneanalytics
```

See [OFFLINE_MAPS.md](OFFLINE_MAPS.md) for the map manager and conversion guide.

## 2. Build the installer (on an internet-connected Windows development PC)

Install Python 3.11, Node.js 22, and Inno Setup 6. Run
`BUILD_OFFLINE_INSTALLER.bat` (or let GitHub Actions build it for you).
The resulting file is **`release/DroneAnalytics_Setup.exe`**.

The build automatically produces `maps/demo.mbtiles`, a *coordinate-grid*
background covering northern and central Israel, not roads or imagery.
This permits offline testing even if no real map packages are supplied.
Optionally add licensed raster packages before building; otherwise import them directly into the installed application. For a portable ZIP instead, run `BUILD_OFFLINE_PACKAGE.bat`; it creates `release/DroneAnalytics_Offline_Windows.zip`.

## 3. GitHub Actions automated setup.exe

On GitHub open **Actions > Windows Offline Installer > Run workflow**.
After a green run open its **Artifacts** section and download
`DroneAnalytics-Offline-Windows-Setup`. The ZIP contains
`DroneAnalytics_Setup.exe`. This workflow runs on GitHub's Windows runner,
so it needs internet/build services; the resulting installer runs offline.

## 4. Runtime

- Run the installed **DroneOversight.exe** via the shortcut; it serves
  `http://127.0.0.1:8000` and opens the dashboard in a local browser.
- Choose Map > **Offline grid** to show sample grid tiles, or choose light,
  dark, satellite, terrain if real MBTiles were installed.
- Use **Maps · Offline** to import, inspect, replace or remove licensed local map packages. Imports are validated before replacement.
- Choose Map > **No basemap** to show GPS tracks, coverage and overlays
  without geographical tiles.
- Select **OpenStreetMap Online** only when connected to the internet. Its tile requests reveal the viewed map area to the provider.
- Local styles never fall back to an internet tile provider. Choose the installed **DroneAnalytics (Offline Only)** shortcut or `RUN_OFFLINE.bat` to disable online map requests completely. The normal shortcut can select online or local maps.
- Uploaded telemetry and image mission registrations are snapshotted to
  `%LOCALAPPDATA%\DroneAnalytics\offline_state.sqlite3` after successful
  uploads; live command logs are stored under
  `%LOCALAPPDATA%\DroneAnalytics`. Back these up separately from the map directory.
- Set `DRONE_MAPS_DIR` to a local directory for removable map packages.
- Set `DRONE_DATA_DIR` for an alternate persistent user-data location.
- Telemetry snapshotting can grow large for very large flight logs. This
  edition is intended for individual local installations, not concurrent
  multi-user deployments.

## Limitations / validation

- **No licensed street/satellite datasets** are distributed with this upgrade.
- The demo grid **is not a navigation map** and has no roads or imagery.
- No EXE can be cross-compiled here; Windows and air-gap installation must be
  verified on a real Windows machine or VM.
- Full offline checks should cover upload, map selection, restart persistence,
  image preview/export, and no outbound internet requests.
- The live drone control feature can send real commands; use appropriate
  hardware safeguards and a test vehicle before using live flight controls.
