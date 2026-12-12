"""
Picks the adapter for an uploaded telemetry file.

Every adapter scores the file by its content (not only its extension); the
highest score wins.  A file is never handed to a second adapter when the
winner fails to parse it, so the user sees that adapter's own error.
"""

from __future__ import annotations

from typing import Sequence

from drone_formats.base import MissionRows, Source, TelemetryFormat, UnknownFormat
from drone_formats.ardupilot import ArduPilotDataflash, ArduPilotTlog
from drone_formats.dji_srt import DjiSrt
from drone_formats.mapped_csv import MappedCsv
from drone_formats.native_csv import NativeCsv

# Add new formats here.  Order only breaks ties between equal scores.
TELEMETRY_FORMATS: list[TelemetryFormat] = [
    NativeCsv(), DjiSrt(), ArduPilotTlog(), ArduPilotDataflash(), MappedCsv(),
]


def detect_format(source: Source) -> TelemetryFormat | None:
    best, best_score = None, 0.0
    for adapter in TELEMETRY_FORMATS:
        score = adapter.detect(source)
        if score > best_score:
            best, best_score = adapter, score
    return best


def parse_telemetry(filename: str, data: bytes | str, profiles: Sequence[dict] = ()) -> tuple[MissionRows, str]:
    """Parse one telemetry file. Returns (missions, id of the format used).

    Raises UnknownFormat, NeedsMapping, or ValueError with a message for the user.
    """
    source = Source(filename=filename or "", raw=data, profiles=profiles)
    adapter = detect_format(source)
    if adapter is None:
        names = ", ".join(a.label for a in TELEMETRY_FORMATS)
        raise UnknownFormat(f"{filename or 'File'}: unrecognised telemetry format. Supported: {names}.")
    return adapter.parse(source), adapter.id


def describe_formats() -> list[dict]:
    return [{"id": a.id, "label": a.label, "description": a.description} for a in TELEMETRY_FORMATS]
