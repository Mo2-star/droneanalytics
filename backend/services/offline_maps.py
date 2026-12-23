"""Read-only raster MBTiles storage. MBTiles uses TMS rows; clients use XYZ."""
from __future__ import annotations

import math
import os
import sqlite3
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path

MANAGED_STYLES = {"light": "street", "dark": "dark", "satellite": "satellite", "terrain": "terrain"}
STYLES = {"demo": "demo", **MANAGED_STYLES}
MAX_UPLOAD_BYTES = 8 * 1024**3
MAX_ZOOM = 24
MIME = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "webp": "image/webp"}


class MapError(ValueError):
    pass


def map_directory() -> Path:
    """Lazy lookup permits testing and portable/external map collections."""
    override = os.environ.get("DRONE_MAPS_DIR")
    if override:
        return Path(override).expanduser().resolve()
    import sys
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent / "maps"
    return Path(__file__).resolve().parents[2] / "maps"


def map_path(style: str) -> Path:
    if style not in STYLES:
        raise MapError("Unknown map layer")
    return map_directory() / f"{STYLES[style]}.mbtiles"


@contextmanager
def connect(path: Path):
    # Standalone, checkpointed databases only. Do not create a DB or WAL file.
    if not path.is_file():
        raise MapError("Map not installed")
    if Path(str(path) + "-wal").exists() or Path(str(path) + "-journal").exists():
        raise MapError("Close the map editor and checkpoint the database before importing")
    with path.open("rb") as f:
        if f.read(16) != b"SQLite format 3\x00":
            raise MapError("Not an SQLite MBTiles file")
    db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)
    try:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        if hasattr(db, "setlimit"):
            db.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 32 * 1024**2)
        yield db
    finally:
        db.close()


def image_type(data: bytes) -> str | None:
    if not isinstance(data, bytes):
        return None
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


def _bounds(meta: dict, z: int, extents: tuple) -> list[float]:
    try:
        west, south, east, north = [float(x) for x in meta.get("bounds", "").split(",")]
        if -180 <= west < east <= 180 and -85.051129 <= south < north <= 85.051129:
            return [west, south, east, north]
    except (AttributeError, TypeError, ValueError):
        pass
    x0, x1, row0, row1 = extents
    n = 2**z
    def latitude(y):
        return math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * y / n))))
    return [x0/n*360-180, latitude(n-row0), (x1+1)/n*360-180, latitude(n-1-row1)]


def inspect(path: Path, *, thorough: bool = False) -> dict:
    """Validate the schema, coordinates and sample imagery; no network access."""
    try:
        with connect(path) as db:
            if thorough and db.execute("PRAGMA quick_check").fetchone() != ("ok",):
                raise MapError("SQLite integrity check failed")
            meta = dict(db.execute("SELECT name, substr(value, 1, 2000) FROM metadata LIMIT 100"))
            fmt = str(meta.get("format", "")).lower()
            if fmt not in MIME:
                raise MapError("Use raster MBTiles (PNG, JPEG or WebP), not vector PBF or raw DEM")
            if str(meta.get("scheme", "tms")).lower() != "tms":
                raise MapError("MBTiles must use standard TMS tile rows")
            ranges = db.execute("SELECT min(zoom_level), max(zoom_level), count(*) FROM tiles").fetchone()
            lo, hi, count = ranges
            if not count or not isinstance(lo, int) or not isinstance(hi, int) or not (0 <= lo <= hi <= MAX_ZOOM):
                raise MapError("No supported map tiles (zoom 0–24)")
            if thorough:
                invalid = db.execute("""
                    SELECT 1 FROM tiles WHERE
                    typeof(zoom_level)!='integer' OR typeof(tile_column)!='integer'
                    OR typeof(tile_row)!='integer' OR zoom_level<0 OR zoom_level>24
                    OR tile_column<0 OR tile_row<0
                    OR tile_column >= (1 << zoom_level) OR tile_row >= (1 << zoom_level)
                    OR typeof(tile_data)!='blob' OR length(tile_data)=0
                    OR length(tile_data)>16777216 LIMIT 1
                """).fetchone()
                if invalid:
                    raise MapError("Invalid tile coordinates or tile size")
            extents = db.execute(
                "SELECT min(tile_column), max(tile_column), min(tile_row), max(tile_row) FROM tiles WHERE zoom_level=?", (hi,)
            ).fetchone()
            if any(not isinstance(x, int) or not 0 <= x < 2**hi for x in extents):
                raise MapError("Invalid tile coordinate extent")
            # Validate a bounded sample, including both zoom extremes.
            for zoom in {lo, hi}:
                sample = db.execute("SELECT tile_data FROM tiles WHERE zoom_level=? LIMIT 1", (zoom,)).fetchone()
                if not sample or image_type(sample[0]) != MIME[fmt]:
                    raise MapError("Tile data does not match declared raster format")
                if thorough:
                    from io import BytesIO
                    from PIL import Image
                    try:
                        with Image.open(BytesIO(sample[0])) as image:
                            if image.size != (256, 256):
                                raise MapError("Expected standard 256 × 256 raster tiles")
                            image.verify()
                    except (OSError, SyntaxError, Image.DecompressionBombError) as exc:
                        raise MapError("Sample tile image is damaged") from exc
            return {
                "name": str(meta.get("name") or path.stem),
                "format": fmt,
                "attribution": str(meta.get("attribution") or ""),
                "source": str(meta.get("source") or ""),
                "license": str(meta.get("license") or ""),
                "min_zoom": lo, "max_zoom": hi, "tile_count": count,
                "bounds": _bounds(meta, hi, extents),
            }
    except (sqlite3.Error, OSError, TypeError, OverflowError) as exc:
        raise MapError("Cannot read MBTiles database; check the file and schema") from exc


@lru_cache(maxsize=32)
def _cached_info(path: Path, mtime: int, size: int, inode: int) -> dict:
    return inspect(path)


def status(style: str) -> dict:
    path = map_path(style)
    row = {"style": style, "filename": path.name, "available": False}
    if not path.is_file():
        return row
    try:
        stat = path.stat()
        info = _cached_info(path, stat.st_mtime_ns, stat.st_size, stat.st_ino)
        return {**row, **info, "available": True, "size_bytes": stat.st_size,
                "revision": f"{stat.st_mtime_ns}-{stat.st_size}-{stat.st_ino}"}
    except (MapError, OSError) as exc:
        return {**row, "error": str(exc)}


def read_tile(style: str, z: int, x: int, y: int) -> tuple[bytes, str] | None:
    if not (0 <= z <= MAX_ZOOM and 0 <= x < 2**z and 0 <= y < 2**z):
        return None
    try:
        with connect(map_path(style)) as db:
            row = db.execute(
                "SELECT tile_data FROM tiles WHERE zoom_level=? AND tile_column=? AND tile_row=? LIMIT 1",
                (z, x, (1 << z) - 1 - y),
            ).fetchone()
            if row and (mime := image_type(row[0])):
                return row[0], mime
    except (MapError, sqlite3.Error, OSError):
        pass
    return None
