"""The app's own CSV schema (the format of Drone_Forensics_Dataset.csv)."""

from __future__ import annotations

import csv
import io
import math

from drone_formats.base import MissionRows, Source

REQUIRED_COLUMNS = {"Mission_ID", "Latitude", "Longitude", "Altitude_m"}


def parse_native_csv(content: str) -> MissionRows:
    """Parse CSV text in the native schema, grouping rows by Mission_ID."""
    reader = csv.DictReader(io.StringIO(content.lstrip("﻿")), strict=True)
    if not REQUIRED_COLUMNS.issubset(reader.fieldnames or []):
        raise ValueError("CSV must contain Mission_ID, Latitude, Longitude and Altitude_m.")
    missions: MissionRows = {}
    for line_number, row in enumerate(reader, start=2):
        mid = (row.get("Mission_ID") or "").strip()
        try:
            lat, lon, alt = (float(row[name]) for name in ("Latitude", "Longitude", "Altitude_m"))
            heading = float(row.get("Heading", row.get("heading", 0)) or 0)
        except (TypeError, ValueError):
            raise ValueError(f"CSV row {line_number} has missing or invalid telemetry.")
        if (not mid or None in row or not all(math.isfinite(v) for v in (lat, lon, alt, heading))
                or not -90 < lat < 90 or not -180 <= lon <= 180):
            raise ValueError(f"CSV row {line_number} has invalid mission or GPS values.")
        missions.setdefault(mid, []).append(row)
    if not missions:
        raise ValueError("CSV contains no telemetry rows.")
    return missions


class NativeCsv:
    id = "native_csv"
    label = "Drone Oversight CSV"
    description = "Mission_ID, Latitude, Longitude, Altitude_m (+ optional columns)."

    def detect(self, source: Source) -> float:
        return 1.0 if REQUIRED_COLUMNS.issubset(source.csv_header) else 0.0

    def parse(self, source: Source) -> MissionRows:
        try:
            return parse_native_csv(source.body)
        except csv.Error as exc:
            raise ValueError(f"CSV could not be read: {exc}") from exc
