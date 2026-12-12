"""Small JSON files of user data (saved formats, cameras, drones), written atomically."""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path


def read_items(path: Path | None, key: str) -> list:
    """The list under `key` in a JSON file; [] when the file is missing, unreadable or malformed."""
    if path is None:
        return []
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    items = data.get(key) if isinstance(data, dict) else None
    return items if isinstance(items, list) else []


def write_items(path: Path, key: str, items: list) -> None:
    """Replace the file with {"version": 1, key: items}; a crash never leaves it half-written."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.stem}-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump({"version": 1, key: items}, fh, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
