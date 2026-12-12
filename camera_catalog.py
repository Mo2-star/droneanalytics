"""
camera_catalog.py
=================
The cameras the image pipeline recognises by their EXIF Make/Model.

Built-in entries come from cameras.json (shipped with the app).  Cameras the
user adds from the dashboard are kept in a separate JSON file so they survive
restarts and app updates; a custom entry for the same model wins over the
built-in one.
"""

from __future__ import annotations

import json
import math
import os
import re
import tempfile
from pathlib import Path
from typing import Optional

BUILTIN_PATH = Path(__file__).resolve().parent / "cameras.json"
MAX_CUSTOM_CAMERAS = 200


def normalise_model(text: object) -> str:
    """EXIF strings compared without case, spaces, dashes or trailing NULs."""
    return re.sub(r"[^A-Z0-9]", "", str(text or "").upper())


def _positive(value: object) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) and number > 0 else None


def validate_camera(entry: dict) -> dict:
    """Clean one camera entry; raise ValueError with a message for the user."""
    models = entry.get("models")
    if isinstance(models, str):
        models = [models]
    models = [str(m).strip() for m in (models or []) if str(m).strip()]
    if not models:
        raise ValueError("A camera needs its EXIF model name.")
    width = _positive(entry.get("sensor_width_mm"))
    height = _positive(entry.get("sensor_height_mm"))
    fov_h, fov_v = _positive(entry.get("fov_h")), _positive(entry.get("fov_v"))
    if width is None and not (fov_h and fov_v):
        raise ValueError("Give the sensor width in mm (or both fields of view).")
    if width is not None and not (1 <= width <= 60):
        raise ValueError("Sensor width must be between 1 and 60 mm.")
    if height is not None and not (1 <= height <= 60):
        raise ValueError("Sensor height must be between 1 and 60 mm.")
    if any(f is not None and not f < 180 for f in (fov_h, fov_v)):
        raise ValueError("A field of view must be below 180 degrees.")
    focal = _positive(entry.get("focal_length_mm"))
    if focal is not None and focal > 1000:
        raise ValueError("Focal length must be at most 1000 mm.")
    name = str(entry.get("name") or "").strip() or f"{entry.get('make', '')} {models[0]}".strip()
    return {
        "id": str(entry.get("id") or "").strip() or "custom-" + normalise_model(f"{entry.get('make', '')}{models[0]}").lower(),
        "name": name[:120],
        "make": str(entry.get("make") or "").strip()[:60],
        "models": models[:20],
        "sensor_width_mm": width,
        "sensor_height_mm": height,
        "focal_length_mm": focal,
        "fov_h": fov_h,
        "fov_v": fov_v,
        **({"note": str(entry["note"])} if entry.get("note") else {}),
    }


def _read_entries(path: Path) -> list[dict]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    entries = []
    for item in data.get("cameras", []) if isinstance(data, dict) else []:
        try:
            entries.append(validate_camera(item))
        except (ValueError, TypeError, AttributeError):
            continue
    return entries


class CameraCatalog:
    def __init__(self, builtin_path: Path = BUILTIN_PATH, custom_path: Optional[Path] = None):
        self.builtin_path = Path(builtin_path)
        self.custom_path = Path(custom_path) if custom_path else None
        self._builtin: Optional[list[dict]] = None
        self._custom: Optional[list[dict]] = None

    # ── reading ────────────────────────────────────────────────────────────
    def builtin(self) -> list[dict]:
        if self._builtin is None:
            self._builtin = _read_entries(self.builtin_path)
        return list(self._builtin)

    def custom(self) -> list[dict]:
        if self._custom is None:
            self._custom = _read_entries(self.custom_path) if self.custom_path else []
        return list(self._custom)

    def all(self) -> list[dict]:
        return ([{**c, "custom": True} for c in self.custom()]
                + [{**c, "custom": False} for c in self.builtin()])

    def lookup(self, make: object, model: object) -> Optional[dict]:
        """The entry for this EXIF Make/Model, custom entries first; None when unknown."""
        key = normalise_model(model)
        if not key:
            return None
        make_key = normalise_model(make)
        for entry in self.custom() + self.builtin():
            if key not in {normalise_model(m) for m in entry["models"]}:
                continue
            entry_make = normalise_model(entry.get("make"))
            if entry_make and make_key and not (entry_make in make_key or make_key in entry_make):
                continue
            return entry
        return None

    # ── user cameras ───────────────────────────────────────────────────────
    def add_custom(self, entry: dict) -> dict:
        if self.custom_path is None:
            raise ValueError("Custom cameras are not enabled.")
        camera = validate_camera({**entry, "id": None})
        keys = {normalise_model(m) for m in camera["models"]}
        make = normalise_model(camera["make"])
        kept = [c for c in self.custom()
                if not (keys & {normalise_model(m) for m in c["models"]} and normalise_model(c["make"]) == make)]
        if len(kept) >= MAX_CUSTOM_CAMERAS:
            raise ValueError(f"Too many custom cameras (max {MAX_CUSTOM_CAMERAS}). Delete some first.")
        self._save(kept + [camera])
        return camera

    def delete_custom(self, camera_id: str) -> Optional[dict]:
        cameras = self.custom()
        gone = next((c for c in cameras if c["id"] == camera_id), None)
        if gone is not None:
            self._save([c for c in cameras if c["id"] != camera_id])
        return gone

    def _save(self, cameras: list[dict]) -> None:
        path = self.custom_path
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".cameras-", suffix=".json")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump({"version": 1, "cameras": cameras}, fh, ensure_ascii=False, indent=2)
            os.replace(tmp, path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
        self._custom = cameras


# The catalog the app uses; backend/state.py points custom_path at the user's data folder.
CATALOG = CameraCatalog()
