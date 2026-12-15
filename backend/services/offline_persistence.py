"""Local SQLite snapshots for uploaded telemetry and image mission registrations.

Snapshots are optional for source mode; packaged mode persists under LOCALAPPDATA.
Runtime state remains the source of truth, and disk errors are logged rather
than causing a successful upload to fail after the response has been generated.
"""
from __future__ import annotations

import json
import logging
import os
import sqlite3
import sys
import threading
from contextlib import closing

from backend.config import DATA_DIR
from backend.state import _image_missions, _missions

_log = logging.getLogger(__name__)
_lock = threading.RLock()


def enabled() -> bool:
    return getattr(sys, "frozen", False) or bool(os.environ.get("DRONE_DATA_DIR"))


def _db_path():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    return DATA_DIR / "offline_state.sqlite3"


def save_snapshot() -> None:
    """Store uploaded (non-default, non-live) missions; persist image registrations."""
    if not enabled():
        return
    with _lock:
        missions = {
            mid: rows for mid, rows in _missions.items()
            if rows and rows[0].get("_file_id") and not mid.startswith("LIVE_")
        }
        images = {
            mid: rows for mid, rows in _image_missions.items()
            if rows and all(isinstance(r, dict) for r in rows)
        }
        serialized = {
            "missions": json.dumps(missions, ensure_ascii=False, default=str),
            "images": json.dumps(images, ensure_ascii=False, default=str),
        }
        with closing(sqlite3.connect(_db_path(), timeout=30)) as db:
            with db:
                db.execute("CREATE TABLE IF NOT EXISTS snapshots (kind TEXT PRIMARY KEY, body TEXT NOT NULL)")
                db.executemany(
                    "INSERT OR REPLACE INTO snapshots (kind,body) VALUES (?,?)",
                    serialized.items(),
                )


def restore_snapshot() -> None:
    if not enabled():
        return
    db_path = _db_path()
    if not db_path.exists():
        return
    with _lock:
        try:
            with closing(sqlite3.connect(db_path, timeout=30)) as db:
                rows = dict(db.execute("SELECT kind,body FROM snapshots"))
            if "missions" in rows:
                _missions.update(json.loads(rows["missions"]))
            if "images" in rows:
                _image_missions.update(json.loads(rows["images"]))
        except (sqlite3.Error, ValueError, TypeError, OSError):
            _log.exception("Could not restore offline state from %s", db_path)
