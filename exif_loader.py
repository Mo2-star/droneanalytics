"""
exif_loader.py  —  EXIF-based image dataset loader for Task 3
=============================================================
Reads geotagged JPGs from a directory, extracts GPS metadata from EXIF,
and derives per-image headings from consecutive positions.

Produces a list of image-row dicts compatible with the _image_missions store
in api.py.  Completely independent of the CSV/SRT mission pipeline.

Dataset notes (SEKI SouthFork, 2024-04-30):
  Camera  : Ricoh GR II (APS-C 23.7x15.7 mm sensor, 18.3 mm focal length)
  Altitude: EXIF stores WGS84 ellipsoid height (~1465 m at SEKI), NOT AGL.
            agl_m is therefore supplied as a dataset-level approximation (110 m)
            derived from the survey metadata XML, not from per-frame EXIF.
  Heading : GPSImgDirection is absent from these images; heading is inferred
            from the compass bearing between consecutive image positions after
            sorting by filename (filenames encode acquisition UTC timestamps).
"""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any

# ---------------------------------------------------------------------------
# Ricoh GR II constants
# ---------------------------------------------------------------------------
# Sensor: APS-C  23.7 x 15.7 mm  |  focal length: 18.3 mm
# FOV_h = 2 * atan(23.7 / (2 * 18.3)) = 65.8 deg
# FOV_v = 2 * atan(15.7 / (2 * 18.3)) = 46.4 deg
# These match the dataset's documented 2.9 cm/px GSD at 110 m AGL.
RICOH_GR_II_FOV_H: float = 65.8
RICOH_GR_II_FOV_V: float = 46.4
RICOH_GR_II_W_PX: int = 4928
RICOH_GR_II_H_PX: int = 3264

# 35 mm film diagonal (36 x 24 mm), the reference for FocalLengthIn35mmFilm.
FILM_35MM_DIAGONAL_MM: float = math.hypot(36.0, 24.0)

# Default AGL for the SEKI SouthFork dataset.
# Source: survey metadata XML ("approximate altitude of 110 meters above ground level").
# This is a dataset-level approximation, not a per-frame measurement.
SEKI_AGL_M: float = 110.0


# ---------------------------------------------------------------------------
# Internal helpers (module-level so they are unit-testable)
# ---------------------------------------------------------------------------

def _dms_to_decimal(dms: tuple, ref: str) -> float:
    """
    Convert an EXIF DMS tuple (degrees, minutes, seconds) to decimal degrees.

    Parameters
    ----------
    dms : tuple   Degrees, minutes, seconds (floats).
    ref : str     Hemisphere reference ('N', 'S', 'E', 'W').

    Returns
    -------
    float   Decimal degrees (negative for S / W).
    """
    d, m, s = dms
    decimal = d + m / 60.0 + s / 3600.0
    if ref in ("S", "W"):
        decimal = -decimal
    return decimal


def _bearing(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """
    Compass bearing (0 deg = North, clockwise) from (lat1, lon1) to (lat2, lon2).

    Uses a flat-earth approximation suitable for short drone-flight distances.
    Returns a value in [0, 360).
    """
    avg_lat_rad = math.radians((lat1 + lat2) / 2.0)
    dlat = lat2 - lat1
    dlon = (lon2 - lon1) * math.cos(avg_lat_rad)
    return math.degrees(math.atan2(dlon, dlat)) % 360.0


def _extract_gps(exif_data: dict[int, Any]) -> dict | None:
    """
    Pull GPS fields out of a raw EXIF integer-keyed dict.

    Returns a plain dict with parsed lat/lon/alt/timestamp, or None if
    required GPS fields are missing, malformed, or both lat and lon are zero.
    """
    try:
        from PIL.ExifTags import TAGS, GPSTAGS
    except ImportError:  # pragma: no cover
        raise RuntimeError("Pillow is required: pip install Pillow")

    gps_info: dict | None = None
    for tag_id, val in exif_data.items():
        if TAGS.get(tag_id) == "GPSInfo":
            gps_info = {GPSTAGS.get(k, k): v for k, v in val.items()}
            break

    if gps_info is None:
        return None

    lat_dms = gps_info.get("GPSLatitude")
    lat_ref = gps_info.get("GPSLatitudeRef", "N")
    lon_dms = gps_info.get("GPSLongitude")
    lon_ref = gps_info.get("GPSLongitudeRef", "E")
    alt_raw = gps_info.get("GPSAltitude")
    ts_time = gps_info.get("GPSTimeStamp")   # (h, m, s) as floats
    ts_date = gps_info.get("GPSDateStamp", "")  # "YYYY:MM:DD"

    if lat_dms is None or lon_dms is None:
        return None

    try:
        lat = _dms_to_decimal(lat_dms, lat_ref)
        lon = _dms_to_decimal(lon_dms, lon_ref)
    except (TypeError, ValueError):
        return None

    if lat == 0.0 and lon == 0.0:
        return None

    timestamp = ""
    if ts_date and ts_time:
        try:
            h, m, s = ts_time
            timestamp = f"{ts_date} {int(h):02d}:{int(m):02d}:{int(s):02d}Z"
        except (TypeError, ValueError):
            pass

    return {
        "lat": lat,
        "lon": lon,
        "alt_ellipsoid_m": float(alt_raw) if alt_raw is not None else None,
        "timestamp": timestamp,
    }


# DJI writes gimbal angles into the XMP packet, usually as attributes
# (drone-dji:GimbalPitchDegree="-90.00") and sometimes as elements
# (<drone-dji:GimbalPitchDegree>-90.00</drone-dji:GimbalPitchDegree>).
_ANGLE_NUM = r'\s*(?:=\s*["\']|>)\s*([+-]?\d+(?:\.\d+)?)'
_GIMBAL_PITCH_RE = re.compile(r'GimbalPitch(?:Degree)?' + _ANGLE_NUM)
_GIMBAL_YAW_RE   = re.compile(r'GimbalYaw(?:Degree)?' + _ANGLE_NUM)


def _extract_dji_gimbal(xmp: Any) -> dict:
    """
    Pull DJI gimbal pitch/yaw out of a raw XMP packet.

    Returns {"gimbal_pitch": float|None, "gimbal_yaw": float|None}.
    A value is None when the tag is absent — unlike metadata_reader, this
    never substitutes a nadir default, so callers can tell "measured straight
    down" apart from "no gimbal data at all".
    """
    if isinstance(xmp, bytes):
        xmp = xmp.decode("utf-8", errors="ignore")
    if not isinstance(xmp, str) or not xmp:
        return {"gimbal_pitch": None, "gimbal_yaw": None}

    def first(pattern: re.Pattern) -> float | None:
        m = pattern.search(xmp)
        if not m:
            return None
        value = float(m.group(1))
        return value if math.isfinite(value) else None

    return {"gimbal_pitch": first(_GIMBAL_PITCH_RE), "gimbal_yaw": first(_GIMBAL_YAW_RE)}


# DJI (and Autel, which uses the same namespace) also records the height above
# the take-off point.
_RELATIVE_ALT_RE = re.compile(r'RelativeAltitude' + _ANGLE_NUM)

_TAG_MAKE = 0x010F
_TAG_MODEL = 0x0110
_TAG_DATETIME_ORIGINAL = 0x9003
_TAG_FOCAL = 0x920A
_TAG_FOCAL_35MM = 0xA405
_TAG_FOCAL_PLANE_XRES = 0xA20E
_TAG_FOCAL_PLANE_UNIT = 0xA210
# FocalPlaneResolutionUnit -> millimetres per unit (2 = inch, 3 = cm, 4 = mm, 5 = µm)
_FOCAL_PLANE_UNIT_MM = {2: 25.4, 3: 10.0, 4: 1.0, 5: 0.001}


def _extract_relative_altitude(xmp: Any) -> float | None:
    """Height above the take-off point from the XMP packet, or None if absent/non-positive."""
    if isinstance(xmp, bytes):
        xmp = xmp.decode("utf-8", errors="ignore")
    if not isinstance(xmp, str):
        return None
    m = _RELATIVE_ALT_RE.search(xmp)
    if not m:
        return None
    value = float(m.group(1))
    return value if math.isfinite(value) and value > 0 else None


def _exif_number(value: Any) -> float | None:
    """A positive finite number from an EXIF value (int, float, rational or (num, den))."""
    try:
        if isinstance(value, tuple) and len(value) == 2:
            value = value[0] / value[1]
        number = float(value)
    except (TypeError, ValueError, ZeroDivisionError):
        return None
    return number if math.isfinite(number) and number > 0 else None


def _exif_text(value: Any) -> str:
    if isinstance(value, bytes):
        value = value.decode("ascii", errors="ignore")
    return str(value or "").strip().strip("\x00").strip()


def _fov_from_sensor(sensor_w_mm: float, focal_mm: float, width_px: int, height_px: int) -> tuple[float, float]:
    """(fov_h, fov_v) of a lens on a sensor whose width spans the image's long side.

    The short side follows the image's own aspect ratio, so 16:9 crops of a
    4:3 sensor and portrait (rotated) photos come out right.
    """
    long_px, short_px = max(width_px, height_px), min(width_px, height_px)
    fov_long = math.degrees(2.0 * math.atan(sensor_w_mm / (2.0 * focal_mm)))
    fov_short = math.degrees(2.0 * math.atan(sensor_w_mm * short_px / long_px / (2.0 * focal_mm)))
    return (fov_long, fov_short) if width_px >= height_px else (fov_short, fov_long)


def _camera_from_exif(exif_data: dict[int, Any], size_px: tuple[int, int], catalog=None) -> dict:
    """
    Field of view and pixel size of the camera that took the image.

    Order of preference:
      1. The camera table (camera_catalog.py, matched on EXIF Make/Model):
         its fixed FOV, or its sensor width with the photo's FocalLength
         (or the table's focal length when the photo has none).
      2. FocalLengthIn35mmFilm: the diagonal FOV of a 35 mm-equivalent lens,
         split into horizontal/vertical using the image's own aspect ratio.
      3. FocalLength with the sensor size from FocalPlaneXResolution.
      4. Ricoh GR II constants as a last resort ("default").
    Width/height always come from the image itself when available.
    """
    if catalog is None:
        from camera_catalog import CATALOG as catalog
    try:
        width_px, height_px = (int(v) for v in size_px)
    except (TypeError, ValueError):
        width_px = height_px = 0
    if width_px <= 0 or height_px <= 0:
        width_px, height_px = RICOH_GR_II_W_PX, RICOH_GR_II_H_PX

    make = _exif_text(exif_data.get(_TAG_MAKE))
    model = _exif_text(exif_data.get(_TAG_MODEL))
    focal = _exif_number(exif_data.get(_TAG_FOCAL))
    f35 = _exif_number(exif_data.get(_TAG_FOCAL_35MM))
    entry = catalog.lookup(make, model)
    fov = None
    source = "default"

    if entry is not None and entry.get("fov_h") and entry.get("fov_v"):
        fov_h, fov_v = entry["fov_h"], entry["fov_v"]
        fov = (fov_h, fov_v) if width_px >= height_px else (fov_v, fov_h)
        source = "model"
    elif entry is not None and entry.get("sensor_width_mm") and (focal or entry.get("focal_length_mm")):
        fov = _fov_from_sensor(entry["sensor_width_mm"], focal or entry["focal_length_mm"], width_px, height_px)
        source = "model"
    elif f35:
        half_diag = math.atan(FILM_35MM_DIAGONAL_MM / (2.0 * f35))
        diag_px = math.hypot(width_px, height_px)
        fov = (math.degrees(2.0 * math.atan(math.tan(half_diag) * width_px / diag_px)),
               math.degrees(2.0 * math.atan(math.tan(half_diag) * height_px / diag_px)))
        source = "focal_35mm"
    elif focal:
        xres = _exif_number(exif_data.get(_TAG_FOCAL_PLANE_XRES))
        unit_mm = _FOCAL_PLANE_UNIT_MM.get(int(_exif_number(exif_data.get(_TAG_FOCAL_PLANE_UNIT)) or 2))
        if xres and unit_mm:
            sensor_w = max(width_px, height_px) / xres * unit_mm
            if 1.0 <= sensor_w <= 60.0:
                fov = _fov_from_sensor(sensor_w, focal, width_px, height_px)
                source = "focal_plane"

    fov_h, fov_v = fov or (RICOH_GR_II_FOV_H, RICOH_GR_II_FOV_V)
    return {
        "width_px": int(width_px),
        "height_px": int(height_px),
        "fov_h": round(fov_h, 2),
        "fov_v": round(fov_v, 2),
        "camera_source": source,
        "camera_name": entry["name"] if entry else " ".join(p for p in (make, model) if p),
        "camera_make": make,
        "camera_model": model,
        "camera_known": entry is not None,
        "focal_length_mm": round(focal, 3) if focal else None,
    }


CAMERA_FIELDS = ("width_px", "height_px", "fov_h", "fov_v", "camera_source", "camera_name",
                 "camera_make", "camera_model", "camera_known", "focal_length_mm")


def read_camera(path: str | Path, catalog=None) -> dict | None:
    """Camera fields of one image file (used to re-apply the table after it changes)."""
    try:
        from PIL import Image as PILImage
        with PILImage.open(path) as img:
            exif_data = img._getexif() or {}
            return _camera_from_exif(exif_data, img.size, catalog)
    except Exception:
        return None


def _capture_time(exif_data: dict[int, Any]) -> str:
    """DateTimeOriginal ("YYYY:MM:DD HH:MM:SS", camera local time), or ""."""
    value = exif_data.get(_TAG_DATETIME_ORIGINAL)
    if isinstance(value, bytes):
        value = value.decode("ascii", errors="ignore")
    return value.strip().strip("\x00") if isinstance(value, str) else ""


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def load_image_dir(
    directory: Path,
    agl_m: float = SEKI_AGL_M,
) -> list[dict]:
    """
    Load all JPGs from *directory*, extract EXIF GPS, and derive headings.

    Images are processed in **filename order** (SEKI filenames embed UTC
    timestamps, so alphabetical sort == chronological acquisition order).

    Parameters
    ----------
    directory : Path    Directory containing geotagged JPG files.
    agl_m     : float   Above-ground-level altitude for images that do not
                        record their own. DJI-style XMP RelativeAltitude
                        (height above take-off) is used per image when present;
                        plain EXIF only stores WGS84 ellipsoid height, not AGL.

    Returns
    -------
    list[dict]  One dict per valid image, containing:
                  path, lat, lon, agl_m, agl_source, alt_ellipsoid_m,
                  timestamp, heading, gimbal_pitch, gimbal_yaw, width_px,
                  height_px, fov_h, fov_v, camera_source, camera_name,
                  camera_make, camera_model, camera_known, focal_length_mm

    Raises
    ------
    FileNotFoundError   If *directory* does not exist.
    RuntimeError        If Pillow is not installed.
    """
    directory = Path(directory)
    if not directory.exists():
        raise FileNotFoundError(f"Image directory not found: {directory}")

    try:
        from PIL import Image as PILImage
    except ImportError:  # pragma: no cover
        raise RuntimeError("Pillow is required for EXIF loading: pip install Pillow")

    # Sort by filename so heading derivation is deterministic (filenames = timestamps).
    # Use iterdir + lower-case suffix check to avoid duplicates on case-insensitive
    # filesystems (Windows glob("*.jpg") and glob("*.JPG") both match the same files).
    jpg_files = sorted(
        [p for p in directory.iterdir() if p.suffix.lower() == ".jpg"],
        key=lambda p: p.name,
    )

    # First pass: extract raw GPS from each file
    raw: list[dict] = []
    for path in jpg_files:
        try:
            img = PILImage.open(path)
            exif_data = img._getexif()
            if not exif_data:
                continue
            gps = _extract_gps(exif_data)
            if gps is None:
                continue
            xmp = getattr(img, "info", {}).get("xmp")
            gimbal = _extract_dji_gimbal(xmp)
            camera = _camera_from_exif(exif_data, img.size)
            # GPS time is UTC; fall back to the camera clock when it is missing.
            if not gps["timestamp"]:
                gps["timestamp"] = _capture_time(exif_data)
            raw.append({
                **gps, **gimbal, **camera,
                "relative_alt_m": _extract_relative_altitude(xmp),
                "path": str(path),
            })
        except Exception:
            continue

    # Second pass: derive headings from consecutive valid positions
    rows: list[dict] = []
    prev_lat: float | None = None
    prev_lon: float | None = None
    prev_heading: float = 0.0

    for r in raw:
        lat, lon = r["lat"], r["lon"]
        if prev_lat is not None and (lat != prev_lat or lon != prev_lon):
            prev_heading = _bearing(prev_lat, prev_lon, lat, lon)
        # Stationary images keep prev_heading unchanged

        rows.append({
            "path":            r["path"],
            "lat":             lat,
            "lon":             lon,
            "agl_m":           r["relative_alt_m"] or agl_m,
            "agl_source":      "xmp" if r["relative_alt_m"] else "supplied",
            "alt_ellipsoid_m": r["alt_ellipsoid_m"],
            "timestamp":       r["timestamp"],
            "heading":         prev_heading,
            "gimbal_pitch":    r["gimbal_pitch"],   # DJI convention, None if absent
            "gimbal_yaw":      r["gimbal_yaw"],     # degrees from North, None if absent
            "width_px":        r["width_px"],
            "height_px":       r["height_px"],
            **{k: r[k] for k in CAMERA_FIELDS if k not in ("width_px", "height_px")},
        })
        prev_lat, prev_lon = lat, lon

    return rows
