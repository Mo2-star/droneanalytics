"""Saved column-mapping profiles, kept in one JSON file so they survive restarts."""

from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from drone_formats.mapped_csv import validate_profile

MAX_PROFILES = 200


class ProfileStore:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._profiles: list[dict] | None = None

    def all(self) -> list[dict]:
        if self._profiles is None:
            self._profiles = self._load()
        return list(self._profiles)

    def add(self, name: str, headers: list[str], mapping: dict, altitude_unit: str = "m") -> dict:
        profile = {
            "id": uuid4().hex,
            "name": (name or "").strip() or "Custom format",
            "headers": [str(h) for h in headers],
            "mapping": {f: str(c) for f, c in mapping.items() if c},
            "altitude_unit": altitude_unit,
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        validate_profile(profile)
        profiles = self.all()
        # A new mapping for the very same columns replaces the old one.
        profiles = [p for p in profiles if set(p.get("headers", ())) != set(profile["headers"])]
        if len(profiles) >= MAX_PROFILES:
            raise ValueError(f"Too many saved formats (max {MAX_PROFILES}). Delete some first.")
        profiles.append(profile)
        self._save(profiles)
        return profile

    def delete(self, profile_id: str) -> bool:
        profiles = self.all()
        kept = [p for p in profiles if p["id"] != profile_id]
        if len(kept) == len(profiles):
            return False
        self._save(kept)
        return True

    def _load(self) -> list[dict]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return []
        except (OSError, ValueError):
            return []   # unreadable file: start empty rather than refusing every upload
        profiles = []
        for item in data.get("profiles", []) if isinstance(data, dict) else []:
            try:
                validate_profile(item)
            except (ValueError, TypeError, AttributeError):
                continue
            if isinstance(item.get("id"), str):
                profiles.append(item)
        return profiles

    def _save(self, profiles: list[dict]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".profiles-", suffix=".json")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump({"version": 1, "profiles": profiles}, fh, ensure_ascii=False, indent=2)
            os.replace(tmp, self.path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
        self._profiles = profiles
