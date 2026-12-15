"""Telemetry file formats: one adapter per drone log format, chosen by content."""

from drone_formats.base import NeedsMapping, Source, UnknownFormat
from drone_formats.registry import TELEMETRY_FORMATS, describe_formats, detect_format, inspect_format, parse_telemetry

__all__ = [
    "NeedsMapping", "Source", "UnknownFormat",
    "TELEMETRY_FORMATS", "describe_formats", "detect_format", "inspect_format", "parse_telemetry",
]
