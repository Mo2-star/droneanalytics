"""DJI subtitle telemetry (.SRT, also when renamed to .txt)."""

from __future__ import annotations

import re

from drone_formats.base import MissionRows, Source

_DJI_SRT_MARK = re.compile(r"\[latitude\s*:")


class DjiSrt:
    id = "dji_srt"
    label = "DJI SRT"
    description = "Subtitle telemetry DJI records next to each video."

    def detect(self, source: Source) -> float:
        if source.is_binary:
            return 0.0
        if _DJI_SRT_MARK.search(source.head):
            return 1.0
        return 0.5 if source.suffix == ".srt" else 0.0

    def parse(self, source: Source) -> MissionRows:
        from srt_parser import parse_srt

        parsed = parse_srt(source.body, mission_id=source.stem.upper())
        if not any(parsed.values()):
            raise ValueError("SRT contains no valid GPS telemetry.")
        return parsed
