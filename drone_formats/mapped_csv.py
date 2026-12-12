"""
Any CSV/TSV flight log, read through a column mapping.

A mapping says which column holds latitude, longitude, altitude and the
optional fields.  Mappings are saved as profiles (see profiles.py); a file is
read automatically when a saved profile's columns are all in its header.
A table without a matching profile raises NeedsMapping, which carries the
file's columns, a guessed mapping and a few sample rows so the user can
confirm or correct it once.
"""

from __future__ import annotations

import csv
import io
import math
import re

from drone_formats.base import MissionRows, NeedsMapping, Source, bearing

FEET_TO_M = 0.3048
ALTITUDE_UNITS = ("m", "ft")
MIN_COLUMNS = 3          # latitude, longitude, altitude
SAMPLE_ROWS = 5

# Field id -> (required, aliases in order of preference).  Aliases are compared
# against the normalised header: lower case, units in brackets dropped, only
# letters and digits kept ("height_above_takeoff(feet)" -> "heightabovetakeoff").
FIELDS: dict[str, tuple[bool, tuple[str, ...]]] = {
    "latitude":  (True,  ("latitude", "lat", "gpslatitude", "gpslat", "osdlatitude", "latdeg")),
    "longitude": (True,  ("longitude", "lon", "lng", "long", "gpslongitude", "gpslon", "gpslng",
                          "osdlongitude", "londeg")),
    # Height above take-off first: footprints are computed from height above ground.
    "altitude":  (True,  ("heightabovetakeoff", "relativealtitude", "relalt", "altituderelative",
                          "altrel", "heightagl", "altitudeagl", "agl", "osdheight", "height",
                          "altitudem", "altitude", "alt", "gpsaltitude", "altitudeabovesealevel",
                          "altitudemsl", "altmsl")),
    "mission_id":   (False, ("missionid", "mission", "flightid", "flight", "flightname")),
    "timestamp":    (False, ("timestamp", "datetimeutc", "datetime", "date_time", "utc", "gpstime",
                             "time", "updatetime")),
    "heading":      (False, ("heading", "compassheading", "osdyaw", "yaw", "hdg", "course",
                             "bearing", "direction")),
    "gimbal_yaw":   (False, ("gimbalyaw", "gimbalheading", "gimbalyawdeg")),
    "gimbal_pitch": (False, ("gimbalpitch", "gimbalpitchdeg", "camerapitch")),
    "drone_id":     (False, ("droneid", "aircraftname", "aircraft", "aircraftsn", "serialnumber",
                             "serial", "vehicle", "vehicleid", "uav", "drone")),
    "battery_pct":  (False, ("batterypercent", "batterypct", "batterylevel", "battery", "chargelevel",
                             "remainingbattery")),
}
REQUIRED_FIELDS = tuple(f for f, (required, _) in FIELDS.items() if required)


def normalise_header(name: str) -> str:
    name = re.sub(r"[\(\[\{].*?[\)\]\}]", "", name.lower())
    return re.sub(r"[^a-z0-9]", "", name)


def _header_unit(name: str) -> str:
    low = name.lower()
    return "ft" if re.search(r"feet|\bft\b|[\(\[_]ft\b", low) else "m"


def guess_mapping(headers: list[str]) -> dict:
    """Best guess of {mapping: {field: column}, altitude_unit} for these columns."""
    normalised = [normalise_header(h) for h in headers]
    mapping: dict[str, str] = {}
    used: set[int] = set()
    for field_id, (_, aliases) in FIELDS.items():
        for alias in aliases:
            hit = next((i for i, n in enumerate(normalised) if n == alias and i not in used), None)
            if hit is not None:
                mapping[field_id] = headers[hit]
                used.add(hit)
                break
    unit = _header_unit(mapping["altitude"]) if "altitude" in mapping else "m"
    return {"mapping": mapping, "altitude_unit": unit}


def validate_profile(profile: dict) -> None:
    """Raise ValueError when a mapping profile can't be applied."""
    mapping = profile.get("mapping")
    if not isinstance(mapping, dict):
        raise ValueError("mapping must be an object of field -> column.")
    unknown = set(mapping) - set(FIELDS)
    if unknown:
        raise ValueError(f"Unknown fields: {', '.join(sorted(unknown))}.")
    missing = [f for f in REQUIRED_FIELDS if not str(mapping.get(f) or "").strip()]
    if missing:
        raise ValueError(f"Choose a column for: {', '.join(missing)}.")
    if profile.get("altitude_unit", "m") not in ALTITUDE_UNITS:
        raise ValueError("altitude_unit must be 'm' or 'ft'.")
    headers = profile.get("headers")
    if headers is not None:
        absent = [c for c in mapping.values() if c and c not in headers]
        if absent:
            raise ValueError(f"Columns not in the file: {', '.join(absent)}.")


def matching_profile(headers: list[str], profiles) -> tuple[dict | None, float]:
    """The saved profile that fits these columns best, and how well (0, 0.8 or 0.9)."""
    present = set(headers)
    best, best_key = None, None
    for profile in profiles:
        columns = [c for c in profile.get("mapping", {}).values() if c]
        if not columns or not set(columns) <= present:
            continue
        exact = set(profile.get("headers") or ()) == present
        key = (exact, len(columns), profile.get("created_at", ""))
        if best_key is None or key > best_key:
            best, best_key = profile, key
    if best is None:
        return None, 0.0
    return best, 0.9 if best_key[0] else 0.8


def _number(value: str) -> float | None:
    text = value.strip()
    if "," in text and "." not in text:      # decimal comma (semicolon-separated files)
        text = text.replace(",", ".")
    try:
        number = float(text)
    except ValueError:
        return None
    return number if math.isfinite(number) else None


def parse_with_profile(source: Source, profile: dict) -> MissionRows:
    """Read the file's rows through a mapping profile."""
    reader = csv.reader(io.StringIO(source.body), delimiter=source.delimiter)
    try:
        headers = [h.strip() for h in next(reader)]
    except StopIteration:
        raise ValueError("The file is empty.")
    mapping = profile["mapping"]
    index = {f: headers.index(col) for f, col in mapping.items() if col and col in headers}
    missing = [f for f in REQUIRED_FIELDS if f not in index]
    if missing:
        raise ValueError(f"The file has no column for: {', '.join(missing)}.")
    alt_scale = FEET_TO_M if profile.get("altitude_unit") == "ft" else 1.0
    default_mission = source.stem.upper() or "MISSION"

    def cell(row: list[str], field_id: str) -> str:
        i = index.get(field_id)
        return row[i].strip() if i is not None and i < len(row) else ""

    missions: MissionRows = {}
    last: dict[str, tuple[float, float, float]] = {}   # mission -> (lat, lon, heading)
    try:
        for row in reader:
            if not any(c.strip() for c in row):
                continue
            lat, lon, alt = (_number(cell(row, f)) for f in REQUIRED_FIELDS)
            if (lat is None or lon is None or alt is None or (lat == 0 and lon == 0)
                    or not -90 < lat < 90 or not -180 <= lon <= 180):
                continue   # flight logs carry pre-flight and no-fix rows; skip them
            mission = cell(row, "mission_id") or default_mission
            heading = _number(cell(row, "heading"))
            if heading is None:
                prev = last.get(mission)
                heading = prev[2] if prev else 0.0
                if prev and (prev[0], prev[1]) != (lat, lon):
                    heading = bearing(prev[0], prev[1], lat, lon)
            heading %= 360.0
            last[mission] = (lat, lon, heading)
            missions.setdefault(mission, []).append({
                "Mission_ID":         mission,
                "Drone_ID":           cell(row, "drone_id") or profile.get("name", ""),
                "Timestamp":          cell(row, "timestamp"),
                "Latitude":           str(lat),
                "Longitude":          str(lon),
                "Altitude_m":         str(round(alt * alt_scale, 3)),
                "Heading":            str(round(heading, 2)),
                "Gimbal_Yaw":         cell(row, "gimbal_yaw"),
                "Gimbal_Pitch":       cell(row, "gimbal_pitch"),   # DJI convention (−90 = down)
                "Battery_pct":        cell(row, "battery_pct"),
                "GPS_Tampering":      "0",
                "Data_Leak_Detected": "0",
                "Memory_Integrity":   "OK",
            })
    except csv.Error as exc:
        raise ValueError(f"The file could not be read as a table: {exc}") from exc
    if not missions:
        raise ValueError("No rows with a valid GPS position were found with this column mapping.")
    return missions


def mapping_request(source: Source) -> dict:
    """What the user needs to map this file's columns."""
    rows = []
    reader = csv.reader(io.StringIO(source.body), delimiter=source.delimiter)
    try:
        next(reader, None)
        for row in reader:
            if any(c.strip() for c in row):
                rows.append([c.strip() for c in row])
            if len(rows) >= SAMPLE_ROWS:
                break
    except csv.Error:
        pass
    return {
        "code": "needs_mapping",
        "message": f"{source.filename}: unknown columns. Choose which column holds each value.",
        "filename": source.filename,
        "headers": source.csv_header,
        "suggestion": guess_mapping(source.csv_header),
        "sample_rows": rows,
        "fields": [{"id": f, "required": required} for f, (required, _) in FIELDS.items()],
    }


def looks_like_table(source: Source) -> bool:
    header = source.csv_header
    if len([h for h in header if h]) < MIN_COLUMNS or len(set(header)) < MIN_COLUMNS:
        return False
    # A header names things; a first line made only of numbers is data, not a header.
    return sum(_number(h) is None for h in header if h) >= MIN_COLUMNS


class MappedCsv:
    id = "mapped_csv"
    label = "CSV with column mapping"
    description = "Any CSV/TSV flight log (Litchi, AirData, ArduPilot exports…), mapped once."

    def detect(self, source: Source) -> float:
        if not looks_like_table(source):
            return 0.0
        _, score = matching_profile(source.csv_header, source.profiles)
        return score or 0.1

    def parse(self, source: Source) -> MissionRows:
        profile, _ = matching_profile(source.csv_header, source.profiles)
        if profile is None:
            raise NeedsMapping(mapping_request(source))
        return parse_with_profile(source, profile)
