"""
Shared pieces of the telemetry format adapters.

An adapter turns one uploaded file into the mission store's row format:
``{mission_id: [row, ...]}``, where every row is a dict of strings with at
least Mission_ID, Latitude, Longitude and Altitude_m (the same shape as a row
of the bundled CSV).  Everything downstream (footprints, heatmap, mosaic)
reads only that shape, so a new drone format never touches it.

To add a format, write a class with ``id``, ``label``, ``description``,
``detect`` and ``parse`` and list it in ``registry.TELEMETRY_FORMATS``.
"""

from __future__ import annotations

import csv
import io
import math
from dataclasses import dataclass, field
from functools import cached_property
from typing import Protocol, Sequence

MissionRows = dict[str, list[dict]]


@dataclass
class Source:
    """One uploaded telemetry file, decoded, plus the saved column-mapping profiles."""
    filename: str
    text: str
    profiles: Sequence[dict] = field(default_factory=tuple)

    @cached_property
    def body(self) -> str:
        """The text without a byte-order mark."""
        return self.text.lstrip("﻿")

    @property
    def suffix(self) -> str:
        name = self.filename.lower()
        return name[name.rfind("."):] if "." in name else ""

    @property
    def stem(self) -> str:
        name = self.filename.replace("\\", "/").rsplit("/", 1)[-1]
        return name[:name.rfind(".")] if "." in name else name

    @cached_property
    def delimiter(self) -> str:
        """The CSV delimiter of the first line: comma, semicolon or tab."""
        first = self.body.split("\n", 1)[0]
        counts = {d: first.count(d) for d in (",", ";", "\t")}
        best = max(counts, key=counts.get)
        return best if counts[best] else ","

    @cached_property
    def csv_header(self) -> list[str]:
        """The cells of the first line read as CSV, stripped; [] when empty or unreadable."""
        try:
            row = next(csv.reader(io.StringIO(self.body), delimiter=self.delimiter), [])
        except csv.Error:
            return []
        return [cell.strip() for cell in row]


class TelemetryFormat(Protocol):
    id: str
    label: str
    description: str

    def detect(self, source: Source) -> float:
        """How sure this adapter is that it reads the file: 0 (no) to 1 (certain)."""

    def parse(self, source: Source) -> MissionRows:
        """Rows of the file; raises ValueError (message shown to the user) when it can't."""


class UnknownFormat(ValueError):
    """No adapter recognised the file."""


class NeedsMapping(ValueError):
    """A table whose columns are not known yet: the user has to say which column is which."""

    def __init__(self, payload: dict):
        super().__init__(payload["message"])
        self.payload = payload


def bearing(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Compass bearing (0 = north, clockwise) from point 1 to point 2, in [0, 360)."""
    avg_lat = math.radians((lat1 + lat2) / 2.0)
    return math.degrees(math.atan2((lon2 - lon1) * math.cos(avg_lat), lat2 - lat1)) % 360.0
