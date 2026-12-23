# DroneAnalytics – Offline Map Manager

The dashboard starts on the local coordinate-grid demo. All local layers remain independent of internet access; there is no automatic online fallback. Normal launches also allow you to select **OpenStreetMap Online** from the Map dropdown. The browser requests only the map area currently being viewed and does not upload flight log files to the tile provider. The viewport itself is shared with the provider, so use local maps for private areas.

When using `python run.py --offline`, `RUN_OFFLINE.bat`, or the installed **DroneAnalytics (Offline Only)** shortcut, OpenStreetMap Online is disabled. The normal installed **DroneAnalytics** shortcut allows both local and online choices but remains local by default.

OpenStreetMap's public tile service is for interactive online viewing only. It is not used to download or create MBTiles packages. See the [OSM tile usage policy](https://operations.osmfoundation.org/policies/tiles/) and [copyright/attribution](https://www.openstreetmap.org/copyright). The application relies on standard browser caching and referrer behavior. For real local geographic basemaps, use licensed offline sources as described below.

**No basemap** shows flight/log overlays without any tiles. The demo grid is not a geographic navigation map.

## 1. Import local maps

1. Download or prepare licensed raster MBTiles on a computer with internet. This application does not scrape Google Maps or public tile servers, and does not include any real-world basemap.
2. Start the application and select **Maps · Offline** in the header.
3. Choose the map layer and browse to the .mbtiles file. Click **Import map** (or **Replace map**). Wait for upload and validation; imports are limited to 8 GiB per file and require enough free disk space for the new file.
4. Once installed, select **Show on map** to center the map on its coverage. Alternatively, select a layer in the existing Map dropdown. The catalog displays actual minimum/maximum zoom, bounds, file size, tile count and available attribution. Missing tiles remain blank.
5. Disconnect from the internet, reload the dashboard and select an installed layer. The local server must still be running. Use the strict offline-only launcher if you want the online option blocked.

Alternatively, copy files into the `maps` directory in the repository root (or next to the packaged executable) and click Refresh. The optional environment variable `DRONE_MAPS_DIR` points to a different writable directory.

| Dropdown | Filename |
|---|---|
| Light / street | `street.mbtiles` |
| Dark | `dark.mbtiles` |
| Satellite | `satellite.mbtiles` |
| Terrain | `terrain.mbtiles` |

Only standard raster MBTiles with TMS row numbering, 256×256 PNG/JPEG/WebP tiles and metadata/tiles tables or views are supported. Vector PBF, raw DEM elevation, and non-georeferenced JPG are not basemaps. Terrain here is a **visual hillshade**, not an elevation-analysis model. Close the editor and checkpoint any WAL before copying an MBTiles file. Import validates SQLite integrity, coordinates and sampled imagery, not every pixel or actual geographic coverage.

## 2. Prepare imagery and terrain (connected computer)

Sources: [Copernicus Browser](https://browser.dataspace.copernicus.eu/) for imagery, [Copernicus Data Space](https://dataspace.copernicus.eu/) for elevation products, and [Geofabrik](https://download.geofabrik.de/) for OSM data. Check each product's terms and retain attribution/license information. Geofabrik supplies vector data; style/render it using QGIS first (e.g. Generate XYZ tiles (MBTiles)). Do not bulk-download Google Maps tiles or public web tile servers.

For imagery, export a georeferenced display-ready GeoTIFF (8-bit RGB/gray). For elevation, download a georeferenced single-band DEM. If the download service restricts area size, select smaller regions, then mosaic source rasters in QGIS before conversion. Resolution matters: high zoom does not create extra source detail and increases storage considerably.

Install QGIS/GDAL on the **preparation computer only**, open OSGeo4W Shell (Windows) and navigate to the repo. The converter automatically reprojects imagery to Web Mercator, creates a hillshade for DEM, builds lower-level overviews, validates the result and writes metadata. Example (replace all input paths and source/license/attribution with the actual product information):

```powershell
python tools/prepare_offline_map.py imagery.tif satellite.mbtiles --kind imagery --min-zoom 6 --max-zoom 13 --name "Local satellite" --source "YOUR PRODUCT" --license "YOUR LICENCE" --attribution "YOUR ATTRIBUTION"
python tools/prepare_offline_map.py dem.tif terrain.mbtiles --kind dem --min-zoom 6 --max-zoom 12 --name "Local hillshade" --source "YOUR DEM PRODUCT" --license "YOUR LICENCE" --attribution "YOUR ATTRIBUTION"
```

The script requires Python and GDAL command-line utilities; no pip GDAL packages are needed. Non-byte imagery requires an explicit display stretch `--scale MIN MAX` or a converted 8-bit image. Choose a suitable zoom based on source resolution. The script rejects conversions above 500 million projected pixels to prevent disk exhaustion; crop or lower max zoom. It does not guarantee tiles at all locations or all zooms. Use Show on map to check.

## 3. Build a Windows offline portable package

On an internet-connected **Windows** computer with Python 3.11/3.12 and Node.js 22.12+:

```powershell
git clone https://github.com/Mo2-star/droneanalytics.git
cd droneanalytics
 # Select the branch containing the offline map manager if not yet merged.
.\BUILD_OFFLINE_PACKAGE.bat
```

Output: `release\DroneAnalytics_Offline_Windows.zip`. This bundles the PyInstaller application, built frontend, coordinate-grid demo and any licensed raster MBTiles you explicitly add to maps/ before building. Transfer the ZIP and licensed raster MBTiles to the disconnected Windows PC. Extract the ZIP into a writable folder (not Program Files), double-click RUN_OFFLINE.bat, wait for the local browser dashboard, and import maps or copy them to the maps subfolder. No Node/Python installation should be needed on the destination for the packaged EXE. For large real-world packages, transfer the MBTiles separately instead of bundling them in the ZIP (Compress-Archive may fail for very large files). Build on the matching Windows architecture; the Linux development checks do not establish that the Windows binary is working.

For an installer instead of a portable ZIP, install Inno Setup 6 on the connected build computer and run:

```powershell
.\BUILD_OFFLINE_INSTALLER.bat
```

This builds the application and then creates `release\DroneAnalytics_Setup.exe`. The installer installs for the current Windows user, creates a local maps directory, and provides both normal and strict offline-only shortcuts. No real-world imagery is included by default. Existing imported map files are retained on installer upgrades. The scripts have not been executed on Windows in this development environment.

For source-only users with dependencies already installed and frontend built:
```powershell
python run.py --offline
```
This flag skips runtime dependency installation and frontend building; it requires the prepared environment and dist/index.html.

## 4. Verification

Run `python -m pytest -q tests/test_offline_maps.py` and `npm test` in the prepared environment. Test offline visually: open Developer Tools → Network, enable Offline only if loopback remains available (prefer physically disconnecting networking), refresh and pan/zoom within the imported region. All map requests are loopback-relative `/tiles/...`; missing tiles must never request external providers. Confirm log overlays persist and remove/import a layer.

Local API: GET /maps, PUT /maps/{style} (raw MBTiles), DELETE /maps/{style}, GET /tiles/{style}/{z}/{x}/{y}. Mutation endpoints require X-Drone-Map-Action: 1. The app is designed for a single local user, bound to loopback by run.py, not for an internet-exposed multi-user server.
