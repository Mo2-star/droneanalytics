"""Saved column-mapping profiles, kept in one JSON file so they survive restarts."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from drone_formats.mapped_csv import validate_profile
from json_store import read_items, write_items

MAX_PROFILES = 200


class ProfileStore:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._profiles: list[dict] | None = None

    def all(self) -> list[dict]:
        if self._profiles is None:
            self._profiles = self._load()
        return list(self._profiles)

    def add(self, name: str, headers: list[str], mapping: dict, altitude_unit: str = "m",
            replaces: str | None = None) -> dict:
        """Save a profile. ``replaces`` names a saved profile this one redefines."""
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
        profiles = [p for p in profiles
                    if set(p.get("headers", ())) != set(profile["headers"]) and p["id"] != replaces]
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
        profiles = []
        for item in read_items(self.path, "profiles"):
            try:
                validate_profile(item)
            except (ValueError, TypeError, AttributeError):
                continue      # skip a damaged entry rather than refusing every upload
            if isinstance(item.get("id"), str):
                profiles.append(item)
        return profiles

    def _save(self, profiles: list[dict]) -> None:
        write_items(self.path, "profiles", profiles)
        self._profiles = profiles
