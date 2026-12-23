"""Create a small local coordinate-grid MBTiles demo: NOT roads or satellite imagery.

This tool uses no network access. Data extent: ~29.3–34.0 N, 34.0–36.1 E.
The imagery is schematic and cannot be used for navigation.
"""
from __future__ import annotations

import argparse
import io
import math
import sqlite3
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]


def lon_to_tile(lon: float, z: int) -> float:
    return (lon + 180.0) / 360.0 * 2**z


def lat_to_tile(lat: float, z: int) -> float:
    r = math.radians(lat)
    return (1 - math.asinh(math.tan(r)) / math.pi) / 2 * 2**z


def render_tile(z: int, x: int, y: int) -> bytes:
    im = Image.new("RGB", (256, 256), (221, 232, 239))
    d = ImageDraw.Draw(im)
    d.rectangle((0, 0, 255, 255), outline=(176, 192, 202), width=1)
    # Draw graticule lines every 0.1°, 0.5°, 1°, or 5° depending on zoom.
    delta = 5.0 if z < 7 else (1.0 if z < 9 else (0.5 if z < 11 else 0.1))
    minlon = x / 2**z * 360 - 180
    maxlon = (x + 1) / 2**z * 360 - 180
    def tilelat(c):
        return math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * c / 2**z))))
    maxlat = tilelat(y)
    minlat = tilelat(y + 1)
    v = math.ceil(minlon / delta) * delta
    while v <= maxlon:
        pix = (lon_to_tile(v, z) - x) * 256
        d.line((pix, 0, pix, 256), fill=(167, 191, 205), width=1)
        if 0 <= pix < 200:
            d.text((pix + 4, 30), f"{v:.1f}E", fill=(47, 78, 98))
        v += delta
    v = math.ceil(minlat / delta) * delta
    while v <= maxlat:
        pix = (lat_to_tile(v, z) - y) * 256
        d.line((0, pix, 256, pix), fill=(167, 191, 205), width=1)
        if 0 <= pix < 230:
            d.text((8, pix + 4), f"{v:.1f}N", fill=(47, 78, 98))
        v += delta
    d.text((8, 8), "OFFLINE COORDINATE GRID", fill=(19, 74, 106))
    d.text((8, 244), f"z{z} x{x} y{y} | NO ROADS", fill=(65, 91, 113))
    data = io.BytesIO()
    im.save(data, "PNG", optimize=True)
    return data.getvalue()


def build(path: Path, *, min_zoom: int = 5, max_zoom: int = 12) -> int:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.unlink()
    n = 0
    with sqlite3.connect(path) as db:
        db.executescript("""
          CREATE TABLE metadata(name TEXT PRIMARY KEY, value TEXT);
          CREATE TABLE tiles(zoom_level INTEGER, tile_column INTEGER, tile_row INTEGER, tile_data BLOB,
             PRIMARY KEY(zoom_level,tile_column,tile_row));
        """)
        db.executemany("INSERT INTO metadata VALUES (?,?)", [
            ("name", "Offline coordinate grid (NOT streets)"),
            ("type", "baselayer"), ("version", "1"), ("format", "png"),
            ("bounds", "33.5,29.3,36.5,34.0"),
            ("minzoom", str(min_zoom)), ("maxzoom", str(max_zoom)),
            ("attribution", "Coordinate-grid demonstration; no geographic features"),
        ])
        for z in range(min_zoom, max_zoom + 1):
            west, east, south, north = 33.5, 36.5, 29.3, 34.0
            xa = max(0, math.floor(lon_to_tile(west, z)))
            xb = min(2**z - 1, math.floor(lon_to_tile(east, z)))
            ya = max(0, math.floor(lat_to_tile(north, z)))
            yb = min(2**z - 1, math.floor(lat_to_tile(south, z)))
            for x in range(xa, xb + 1):
                for y in range(ya, yb + 1):
                    db.execute("INSERT INTO tiles VALUES (?,?,?,?)", (z,x,2**z-1-y,render_tile(z,x,y)))
                    n += 1
            print(f"Zoom {z} complete ({n} tiles)")
    return n


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--output", type=Path, default=ROOT / "maps" / "demo.mbtiles")
    ap.add_argument("--max-zoom", type=int, default=12)
    args = ap.parse_args()
    if not 5 <= args.max_zoom <= 15:
        ap.error("max zoom must be between 5 and 15")
    count = build(args.output, max_zoom=args.max_zoom)
    print(f"Created {args.output}: {count} local grid tiles")
