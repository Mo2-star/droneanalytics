"""Offline-only raster MBTiles server. Never proxies tiles to external hosts."""
from __future__ import annotations

import sqlite3
from contextlib import closing

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response

from backend.config import MAPS_DIR

router = APIRouter()
STYLES = {
    "demo": "demo.mbtiles",
    "light": "street.mbtiles",
    "dark": "dark.mbtiles",
    "satellite": "satellite.mbtiles",
    "terrain": "terrain.mbtiles",
}


@router.get("/maps")
def maps_status():
    """Report installed map packages; absent packages never fall back online."""
    return {
        "offline": True,
        "maps": {name: (MAPS_DIR / file_name).is_file() for name, file_name in STYLES.items()},
    }


@router.get("/tiles/{style}/{z}/{x}/{y}")
def get_tile(style: str, z: int, x: int, y: int):
    if style not in STYLES:
        raise HTTPException(404, "Unknown offline map style")
    if not 0 <= z <= 24 or not 0 <= x < 2**z or not 0 <= y < 2**z:
        raise HTTPException(404, "Invalid tile coordinates")
    package_path = MAPS_DIR / STYLES[style]
    if not package_path.is_file():
        raise HTTPException(404, "Offline map package not installed")

    # Leaflet sends XYZ (origin top-left); MBTiles stores TMS (origin bottom-left).
    tms_y = 2**z - 1 - y
    try:
        with closing(sqlite3.connect(package_path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            row = db.execute(
                "SELECT tile_data FROM tiles WHERE zoom_level=? AND tile_column=? AND tile_row=?",
                (z, x, tms_y),
            ).fetchone()
    except sqlite3.Error as exc:
        raise HTTPException(422, "Invalid raster MBTiles database") from exc
    if row is None:
        raise HTTPException(404, "Tile outside installed map coverage")

    data = bytes(row[0])
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        media_type = "image/png"
    elif data.startswith(b"\xff\xd8"):
        media_type = "image/jpeg"
    elif data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        media_type = "image/webp"
    else:
        raise HTTPException(415, "Vector tiles are not supported; use raster MBTiles")

    return Response(data, media_type=media_type, headers={"Cache-Control": "private, max-age=86400"})
