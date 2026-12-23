#!/usr/bin/env python3
"""Convert a licensed, local, georeferenced raster into offline MBTiles.

Requires GDAL command line programs on PATH (e.g. QGIS OSGeo4W Shell).
No remote downloads, APIs, or Python GDAL packages are used.
"""
import argparse
from contextlib import closing
import json
import math
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from backend.services.offline_maps import inspect

WORLD_METRES = 40075016.68557849


def run(*args, capture=False):
    completed = subprocess.run([str(v) for v in args], check=True, text=True,
                               stdout=subprocess.PIPE if capture else None)
    return completed.stdout if capture else None


def info(path):
    return json.loads(run("gdalinfo", "-json", path, capture=True))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path, help="Local georeferenced GeoTIFF")
    parser.add_argument("output", type=Path, help="New raster .mbtiles file")
    parser.add_argument("--kind", choices=("imagery", "dem"), default="imagery")
    parser.add_argument("--max-zoom", type=int, required=True, help="Maximum tile zoom (0–19); select based on source resolution")
    parser.add_argument("--min-zoom", type=int, default=6)
    parser.add_argument("--scale", type=float, nargs=2, metavar=("MIN", "MAX"),
                        help="Explicit display stretch for non-byte imagery")
    parser.add_argument("--name", required=True)
    parser.add_argument("--attribution", required=True)
    parser.add_argument("--source", required=True)
    parser.add_argument("--license", required=True)
    args = parser.parse_args()
    src, output = args.input.resolve(), args.output.resolve()
    if not src.is_file() or src.suffix.lower() not in {".tif", ".tiff"}:
        parser.error("Input must be a local .tif or .tiff file")
    if output.suffix.lower() != ".mbtiles" or output.exists():
        parser.error("Output must be a new .mbtiles file; do not overwrite an existing map")
    if not 0 <= args.min_zoom <= args.max_zoom <= 19:
        parser.error("Require 0 <= min-zoom <= max-zoom <= 19")
    if args.scale and not args.scale[0] < args.scale[1]:
        parser.error("Scale MIN must be smaller than MAX")
    for command in ("gdalinfo", "gdalwarp", "gdal_translate", "gdaladdo", *(["gdaldem"] if args.kind == "dem" else [])):
        if not shutil.which(command):
            parser.error(f"{command} not found. Install QGIS/GDAL on the preparation computer.")
    source_info = info(src)
    if not source_info.get("coordinateSystem", {}).get("wkt"):
        parser.error("GeoTIFF must have a coordinate reference system; a JPG screenshot is not sufficient")
    bands = source_info.get("bands", [])
    if args.kind == "dem" and len(bands) != 1:
        parser.error("DEM must have a single elevation band")
    if args.kind == "imagery":
        if len(bands) not in (1, 3, 4):
            parser.error("Use a display-ready grayscale or RGB(A) raster, not a multispectral product")
        if any(b["type"] != "Byte" for b in bands) and not args.scale:
            parser.error("For non-byte imagery, specify a suitable --scale MIN MAX or export a display-ready RGB GeoTIFF")
    output.parent.mkdir(parents=True, exist_ok=True)
    resolution = WORLD_METRES / (256 * 2**args.max_zoom)

    with tempfile.TemporaryDirectory(prefix="map-prep-", dir=output.parent) as directory:
        temporary = Path(directory)
        projected = temporary / "projected.tif"
        # VRT first: estimate output pixel count before allocating a large raster.
        estimate = temporary / "estimate.vrt"
        run("gdalwarp", "-of", "VRT", "-t_srs", "EPSG:3857", "-tr", resolution, resolution,
            "-tap", "-r", "bilinear", src, estimate)
        width, height = info(estimate)["size"]
        if width * height > 500_000_000:
            parser.error("Projected image exceeds 500 million pixels. Lower max-zoom or crop/split the source.")
        run("gdalwarp", "-t_srs", "EPSG:3857", "-tr", resolution, resolution,
            "-tap", "-r", "bilinear", "-co", "COMPRESS=DEFLATE", src, projected)
        if args.kind == "dem":
            rendered = temporary / "hillshade.tif"
            run("gdaldem", "hillshade", projected, rendered, "-compute_edges")
        elif args.scale:
            rendered = temporary / "display.tif"
            run("gdal_translate", "-ot", "Byte", "-scale", *args.scale, projected, rendered)
        else:
            rendered = projected
        target = temporary / "map.mbtiles"
        run("gdal_translate", "-of", "MBTILES", "-co", "TILE_FORMAT=PNG",
            "-co", "TYPE=baselayer", "-co", f"NAME={args.name}", rendered, target)
        # GDAL chooses its nearest native zoom. Build lower-resolution overviews.
        with closing(sqlite3.connect(target)) as db:
            actual = db.execute("SELECT MAX(zoom_level) FROM tiles").fetchone()[0]
        if actual is None or actual > args.max_zoom:
            raise RuntimeError("Unexpected GDAL native zoom; adjust input or max zoom")
        factors = [2**n for n in range(1, max(0, actual-args.min_zoom)+1)]
        if factors:
            run("gdaladdo", "-r", "average", target, *factors)
        with closing(sqlite3.connect(target)) as db:
            for key, value in {"attribution": args.attribution, "source": args.source,
                               "license": args.license, "scheme": "tms"}.items():
                db.execute("DELETE FROM metadata WHERE name=?", (key,))
                db.execute("INSERT INTO metadata (name,value) VALUES (?,?)", (key,value))
            db.commit()
            db.execute("PRAGMA journal_mode=DELETE")
        result = inspect(target, thorough=True)
        os.replace(target, output)
    print(json.dumps({"output": str(output), **result}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
