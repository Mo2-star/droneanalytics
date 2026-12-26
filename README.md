# Drone Oversight Forensics System

Drone Oversight is a full-stack drone telemetry and imagery analysis project built around a FastAPI backend and a React/Vite dashboard. It supports mission footprint analysis, coverage heatmaps, mission planning, pixel-to-GPS projection, and EXIF-driven image mission previews.

The integrated version uses the tested image pipeline from GitHub `main`, with
local map-loading, upload, security and packaging fixes. See [REVIEW.md](REVIEW.md)
for verification results and the remaining limits of real-world validation.

## Quick start

**Prerequisites:** Python 3.11+, Node.js 22.12+ (or 20.19+), and an internet connection
for the map tiles.

**Windows:** double-click **RUN.bat**.

1. First run only (a few minutes): it creates `.venv`, installs the Python and npm
   packages.
2. It starts the API (http://localhost:8000) and the UI, and opens
   **http://localhost:5173** in your browser.
3. To stop, close the console window (or press Ctrl+C in it).

**Any other platform:**

```bash
python -m venv .venv
source .venv/bin/activate          # Windows PowerShell: .\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
npm ci
python run.py --dev                # API + UI, open http://localhost:5173
```

Launcher modes (`run.py`):

| Command | What it does |
|---|---|
| `python run.py --dev` | API with auto-reload + Vite dev server (UI on :5173). What `RUN.bat` uses. |
| `python run.py` | App mode: builds the UI if needed and serves everything from http://localhost:8000. |
| `python run.py --api` | Backend only (used internally by `npm start`). |
| add `--no-browser` | Do not open a browser window. |

## Using the dashboard

1. **Telemetry missions:** the bundled sample (`Drone_Forensics_Dataset.csv`) loads on start.
   Pick a mission in the header to see its flight path, camera footprints and coverage
   heatmap. *Upload CSV* (or *Telemetry files → + Add files* in the sidebar, which also accepts
   drag-and-drop) adds one or more CSV files (columns `Mission_ID`, `Latitude`, `Longitude`,
   `Altitude_m`, optional `Heading`, `Gimbal_Pitch`, `Gimbal_Yaw`) or DJI `.srt` files to the
   missions already loaded. Each file can be removed again with its *×* button.
2. **Mission planning:** draw a polygon on the map; the planner returns a lawnmower flight
   path. Choose a drone to get a feasibility check (flight time vs. battery). Areas that would
   need more than 50,000 waypoints are rejected with a hint to shrink the area or raise the altitude.
3. **Image missions (mosaic):** in the sidebar, upload geotagged JPGs (GPS EXIF required).
   The mosaic renders in the background; a progress bar with a Cancel button shows the stage.
   *Re-render* recomputes it, *Download Export* gives a ZIP (PNG + georeference files).
   The selected image mission is also drawn on the map in purple (layer *Image Mission*): one
   footprint and camera position per photo, with the camera direction read from DJI XMP
   (`GimbalYawDegree`, `GimbalPitchDegree`). Click a camera position to see what that photo covered.
   Each photo's field of view comes from its own EXIF (`FocalLengthIn35mmFilm` and pixel size), its
   height from XMP `RelativeAltitude` (height above take-off) when present, and its time from GPS
   time or `DateTimeOriginal`. The AGL typed in the upload form is used only for photos without a height.
   The mosaic places each photo where its camera actually looked (measured gimbal yaw and tilt) and
   leaves out photos tilted more than 20° from straight down; they still appear on the map.
   The dashboard does not request the feature-based alignment refinement: over forest it matches
   tree canopies, which shifts the ground (roads) further out of line than GPS placement alone.
   Photos without gimbal angles (most photos of the mission have no `GimbalYawDegree`, e.g. a fixed
   camera) are instead placed by their content (`image_alignment.py`): the camera's real rotation and
   tilt are unknown there and can be tens of degrees off the GPS track. Overlapping photos are matched
   and all placements are solved together, kept near their GPS positions. The result is used only when
   its seams are clearly better than GPS placement.
4. **Projection:** click the preview (or enter X,Y) to convert pixels to GPS and back.

## Project layout

```
run.py                 single launcher (app / --dev / --api)
api.py                 compatibility shim for `uvicorn api:app`
backend/
  main.py              app assembly
  config.py            paths and resource limits
  state.py             in-memory stores (+ byte-bounded LRU preview cache)
  routers/             missions, planner, drones, image_missions, task4
  services/            telemetry, images, task4, drones helpers
dashboard/             React + Vite UI
*.py (root)            domain/algorithm modules (footprints, heatmap, stitching ...)
```

Resource limits (see `backend/config.py`): CSV/SRT upload 50 MB, 2000 images / 2 GB per
image upload, 256 MB preview cache, 250k heatmap cells, 40 MP mosaic canvas
(larger canvases are coarsened and reported as `canvas_downscaled`).

## Troubleshooting

| Symptom | Fix |
|---|---|
| `Python not found` / `Node.js not found` in RUN.bat | Install them and make sure they are on PATH (new console window). |
| Port 8000 or 5173 already in use | Close the previous run (its console window) or the other program using the port. |
| UI loads but shows no data / 502 | The API is still starting (first start imports heavy libraries); wait ~10 s and reload. |
| Map is grey | No internet access: basemap tiles are loaded online. |
| First run seems stuck | `pip install` / `npm ci` are downloading; watch the console. |
| Upload rejected | CSV/SRT max 50 MB; image uploads max 2000 files / 2 GB. |

## Standalone Windows build

`build_exe.bat` builds the UI and packages `run.py` with PyInstaller into
`release/DroneOversight`; double-click `DroneOversight.exe` to run.

## Quick Manual Check

1. Open `http://localhost:5173`.
2. Verify a mission loads and the map renders.
3. Select a mission and confirm footprints and heatmap appear.
4. Draw a polygon and confirm the planner returns an orange flight path.
5. Load an image mission in the sidebar and confirm a mosaic preview appears.
6. Use the projection panel to convert pixel coordinates to GPS and back.

## API Summary

### Missions

- `GET /missions`
- `POST /upload` (multipart field `files`, repeatable; the single-file field `file` still works)
- `DELETE /upload/{file_id}` (removes every mission that came from that file)
- `GET /mission/{mission_id}/footprints`
- `GET /mission/{mission_id}/heatmap?resolution_m=200`
- `GET /mission/{mission_id}/heatmap?resolution_m=200&drone_id=DRN_A`
- `GET /mission/{mission_id}/mosaic`
- `GET /mission/{mission_id}/project?x=0&y=0`
- `GET /mission/{mission_id}/project/reverse?lat=...&lon=...`

Example heatmap response:

```json
{
  "mission_id": "HEATMAP_MULTI",
  "drone_filter_applied": "DRN_A",
  "coverage_pct": 12.5,
  "max_overlap": 1,
  "resolution_m": 150.0,
  "cells": [
    { "lat": 34.0504, "lon": 118.2505, "count": 1 }
  ]
}
```

### Background render jobs

Heavy mosaic renders run as jobs (one at a time) so the API stays responsive.

- `POST /jobs` with `{"kind": "preview" | "preview_grouped" | "export", "mission_id": "...", "params": {"scale": 0.12}}`
  returns `{job_id, status, progress, stage}`
- `GET /jobs/{job_id}` — status (`queued|running|done|error|cancelled`), `progress` 0..1, `stage`
- `GET /jobs/{job_id}/result` — the PNG (preview) or ZIP (export) once `done`
- `DELETE /jobs/{job_id}` — cancel

### Mission Planner

- `POST /plan_mission`
- Optional planner constraint inputs:
  - `drone_id`
  - `cruise_speed_kmh`
  - `safe_flight_time_min`
- When constraint inputs are supplied, the response includes a `feasibility` object.
- When no constraint inputs are supplied, the response stays backward-compatible and does not include `feasibility`.

Example request:

```json
{
  "area": [
    { "lat": 32.0800, "lon": 34.7800 },
    { "lat": 32.0800, "lon": 34.7810 },
    { "lat": 32.0810, "lon": 34.7810 },
    { "lat": 32.0810, "lon": 34.7800 }
  ],
  "altitude_m": 100.0,
  "overlap_h": 0.7,
  "overlap_v": 0.7
}
```

Example constrained request:

```json
{
  "area": [
    { "lat": 32.0800, "lon": 34.7800 },
    { "lat": 32.0800, "lon": 34.7810 },
    { "lat": 32.0810, "lon": 34.7810 },
    { "lat": 32.0810, "lon": 34.7800 }
  ],
  "altitude_m": 100.0,
  "overlap_h": 0.7,
  "overlap_v": 0.7,
  "drone_id": "mavic-4-pro"
}
```

### Image Missions

- `POST /image_missions/load`
- `GET /image_missions`
- `GET /image_mission/{mission_id}/footprints`
- `GET /image_mission/{mission_id}/mosaic`
- `GET /image_mission/{mission_id}/mosaic/preview`
- `GET /image_mission/{mission_id}/mosaic/preview/grouped`
- `GET /image_mission/{mission_id}/project?x=0&y=0`
- `GET /image_mission/{mission_id}/project/reverse?lat=...&lon=...`

## Validation Commands

Run the critical Python route tests:

```powershell
python -m pytest tests/test_heatmap.py tests/test_heatmap_route.py tests/test_mosaic_route.py tests/test_project_route.py -q
```

Run the full Python test suite:

```powershell
python -m pytest -q
```

Build the frontend:

```powershell
npm run build
npm test
```

## Notes

- The dashboard uses an in-memory backend store. Telemetry uploads are added to the missions already loaded, not swapped for them. When an uploaded Mission_ID is already taken (by the bundled sample or an earlier file), the mission gets a new internal ID and keeps its original name for display; the mission dropdown adds the filename when two missions share a name.
- A batch of CSV/SRT files is validated as a whole: if any file is invalid, nothing from that batch is added. Limits: 50 MB per file, 50 files and 200 MB per upload, and 500,000 telemetry rows held in memory in total. When the store is full, delete files from the sidebar to make room. In normal development mode, mission state is in memory; the packaged offline edition stores uploaded mission snapshots in the local data directory.
- `task3_data/` and `task4_data/` are optional local datasets, excluded from Git. Real-data tests skip when their fixtures are absent. No imagery is bundled in a source checkout.
- Basemaps default to local raster MBTiles. **OpenStreetMap Online** is an explicit option in normal launches; strict offline launches disable it. Flight overlays remain available even if a local layer is missing. Open **Maps · Offline** to import and manage packages. Run this application on loopback as configured; it has no user authentication.
- Image missions and Task 4 references are validated before replacing existing files. An invalid replacement preserves the previous upload.
- `build/`, `dist/`, `release/`, `node_modules/`, credentials and local planning documents are excluded by `.gitignore`. Keep the `.spec`, lockfile, source, tests, and sample CSVs in Git. Distribute executables separately as GitHub Release assets.
- The SEKI image dataset is spatially split into separate capture groups. A grouped preview is the correct expected visualization.
- `refine=true` on Task 3 preview routes is experimental and is not the supported delivery path.


## Offline Windows installer and local maps

See [OFFLINE_MAPS.md](OFFLINE_MAPS.md) for importing and preparing map packages, and [OFFLINE_README.md](OFFLINE_README.md) for the offline installer workflow and warnings.
Build on a Windows PC with `BUILD_OFFLINE_INSTALLER.bat` or run the
**Windows Offline Installer** workflow in GitHub Actions. The output is
`release/DroneAnalytics_Setup.exe` (available as a workflow artifact on CI).
The bundled example is a **coordinate grid only**; for real geographic
maps import your own licensed raster MBTiles packages using **Maps · Offline**.
The offline map server only reads local files and never requests remote tiles. Normal launches can use interactive OpenStreetMap Online directly in the browser; there is no automatic fallback.


## Mission assistant (offline MVP)

Use the **Mission assistant** button to define requirements, configure the existing map planner and compare uploaded telemetry against confirmed limits. See [MISSION_AGENT.md](MISSION_AGENT.md). This guided assistant uses local rules, not a language model, and does not issue flight commands.
