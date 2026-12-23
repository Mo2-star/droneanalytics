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
from drone_formats.mapped_csv import MappedCsv, looks_like_table, mapping_request, matching_profile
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


def inspect_format(filename: str, data: bytes | str, profiles: Sequence[dict] = ()) -> dict:
    """What adding this sample file as a new format would mean, without loading it.

    status is one of:
      "new"         – a table no format knows yet; ``mapping`` is what the mapping form needs.
      "saved"       – a format the user already mapped; ``profile`` is it and ``mapping`` is
                      prefilled from it, so it can be mapped again.
      "builtin"     – a format the app reads by itself (``format`` names it); nothing to add.
      "unsupported" – not a table, so it cannot be mapped.
    """
    source = Source(filename=filename or "", raw=data, profiles=profiles)
    adapter = detect_format(source)
    if adapter is not None and adapter.id != MappedCsv.id:
        return {"status": "builtin", "filename": source.filename,
                "format": {"id": adapter.id, "label": adapter.label}}
    if not looks_like_table(source):
        return {"status": "unsupported", "filename": source.filename}
    request = mapping_request(source)
    profile, _ = matching_profile(source.csv_header, profiles)
    if profile is None:
        return {"status": "new", "filename": source.filename, "mapping": request}
    request["suggestion"] = {"mapping": dict(profile["mapping"]),
                             "altitude_unit": profile.get("altitude_unit", "m")}
    return {"status": "saved", "filename": source.filename, "profile": profile, "mapping": request}
