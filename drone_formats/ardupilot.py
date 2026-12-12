"""
ArduPilot flight logs, read with pymavlink (already a dependency for live telemetry).

* .tlog  — MAVLink telemetry recorded by a ground station (Mission Planner,
           QGroundControl, MAVProxy): each packet prefixed by an 8-byte
           big-endian UNIX timestamp in microseconds.
* .bin   — DataFlash log written by the flight controller to its SD card.

Both are thinned to one row per second (logs record many samples a second).
In a .tlog only the time the vehicle was armed is kept, when it ever was;
the autopilot writes a .bin only while armed by default anyway.

Gimbal angles are reported in this app's convention: pitch −90 = straight
down, yaw in degrees from north (earth frame).
"""

from __future__ import annotations

import math
import os
import struct
import tempfile
from datetime import datetime, timezone

from drone_formats.base import MissionRows, Source

SAMPLE_INTERVAL_S = 1.0
_YEAR_2000_US = 946_684_800 * 1_000_000
_YEAR_2100_US = 4_102_444_800 * 1_000_000
_DATAFLASH_HEAD = b"\xa3\x95\x80"          # message header + FMT message id

# GIMBAL_DEVICE_FLAGS (MAVLink common.xml)
_YAW_LOCK = 16
_YAW_IN_VEHICLE_FRAME = 32
_YAW_IN_EARTH_FRAME = 64

# HEARTBEAT.type -> ArduPilot firmware
_VEHICLE_KIND = {1: "Plane", 2: "Copter", 3: "Copter", 4: "Copter", 10: "Rover", 11: "Rover", 12: "Sub",
                 13: "Copter", 14: "Copter", 15: "Copter", 19: "Plane", 20: "Plane", 21: "Plane",
                 22: "Plane", 23: "Plane", 24: "Plane", 25: "Plane", 29: "Copter"}


def _yaw_in_earth_frame(flags: int) -> bool:
    """Frame of GIMBAL_DEVICE_ATTITUDE_STATUS yaw: explicit flags, else YAW_LOCK decides (MAVLink spec)."""
    if flags & _YAW_IN_EARTH_FRAME:
        return True
    if flags & _YAW_IN_VEHICLE_FRAME:
        return False
    return bool(flags & _YAW_LOCK)


def _looks_like_tlog(raw: bytes) -> bool:
    """A tlog record: 8-byte timestamp (2000–2100) followed by a MAVLink start byte."""
    if len(raw) < 20:
        return False
    stamp = struct.unpack(">Q", raw[:8])[0]
    return _YEAR_2000_US < stamp < _YEAR_2100_US and raw[8] in (0xFE, 0xFD)


def _iso(ts: float | None) -> str:
    if not ts or not math.isfinite(ts) or ts < 946_684_800:
        return ""
    return datetime.fromtimestamp(ts, timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f")[:-3] + "Z"


def _row(mission: str, drone: str, ts: float | None, lat: float, lon: float, alt: float,
         heading: float | None, gimbal_pitch: float | None, gimbal_yaw: float | None,
         battery: float | None) -> dict:
    def text(v, digits=2):
        return "" if v is None or not math.isfinite(v) else str(round(v, digits))
    return {
        "Mission_ID":         mission,
        "Drone_ID":           drone,
        "Timestamp":          _iso(ts),
        "Latitude":           str(round(lat, 7)),
        "Longitude":          str(round(lon, 7)),
        "Altitude_m":         text(max(alt, 0.0), 2),
        "Heading":            text((heading or 0.0) % 360.0),
        "Gimbal_Yaw":         text(gimbal_yaw % 360.0 if gimbal_yaw is not None else None),
        "Gimbal_Pitch":       text(gimbal_pitch),
        "Battery_pct":        text(battery, 0),
        "GPS_Tampering":      "0",
        "Data_Leak_Detected": "0",
        "Memory_Integrity":   "OK",
    }


def _quaternion_pitch_yaw(q) -> tuple[float, float]:
    w, x, y, z = q
    pitch = math.degrees(math.asin(max(-1.0, min(1.0, 2.0 * (w * y - z * x)))))
    yaw = math.degrees(math.atan2(2.0 * (w * z + x * y), 1.0 - 2.0 * (y * y + z * z)))
    return pitch, yaw


class _Thinner:
    """Keeps one position per SAMPLE_INTERVAL_S, with the latest other values at that moment."""

    def __init__(self, mission: str):
        self.mission = mission
        self.drone = "ArduPilot"
        self.rows: list[dict] = []
        self.last_clock: float | None = None
        self.heading = self.battery = self.gimbal_pitch = None
        self.gimbal_yaw_earth = self.gimbal_yaw_body = None

    def position(self, clock: float, ts: float | None, lat: float, lon: float, alt: float,
                 heading: float | None = None) -> bool:
        """Offer one position; `clock` is the vehicle's time in seconds, `ts` UNIX time for display.

        Returns True when it was kept.
        """
        if heading is not None:
            self.heading = heading
        if (lat == 0 and lon == 0) or not (-90 < lat < 90 and -180 <= lon <= 180):
            return False
        if self.last_clock is not None and 0 <= clock - self.last_clock < SAMPLE_INTERVAL_S:
            return False
        self.last_clock = clock
        yaw = self.gimbal_yaw_earth
        if yaw is None and self.gimbal_yaw_body is not None and self.heading is not None:
            yaw = self.gimbal_yaw_body + self.heading
        self.rows.append(_row(self.mission, self.drone, ts, lat, lon, alt, self.heading,
                              self.gimbal_pitch, yaw, self.battery))
        return True


def _with_temp_file(raw: bytes, suffix: str, read):
    fd, path = tempfile.mkstemp(suffix=suffix)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(raw)
        return read(path)
    finally:
        os.unlink(path)


_TLOG_WANTED = ["GLOBAL_POSITION_INT", "HEARTBEAT", "ATTITUDE", "SYS_STATUS", "BATTERY_STATUS",
                "MOUNT_STATUS", "GIMBAL_DEVICE_ATTITUDE_STATUS", "STATUSTEXT"]


def _tlog_records(raw: bytes) -> list[tuple[int, int, int]] | None:
    """(start, end, msgid) of every MAVLink packet in a well-formed tlog, or None if it isn't one."""
    records, i, n = [], 0, len(raw)
    while i < n:
        if i + 10 > n:
            return records if records else None          # a cut-off last record is fine
        start = i + 8
        magic, length = raw[start], raw[start + 1]
        if magic == 0xFE:
            end = start + 8 + length
            msgid = raw[start + 5]
        elif magic == 0xFD and start + 10 <= n:
            end = start + 12 + length + (13 if raw[start + 2] & 0x01 else 0)
            msgid = raw[start + 7] | raw[start + 8] << 8 | raw[start + 9] << 16
        else:
            return None
        if end > n:
            break
        records.append((start, end, msgid))
        i = end
    return records


def _tlog_messages(raw: bytes):
    """Decoded messages of interest, each with ._timestamp (UNIX seconds).

    Decodes only the packets the adapter reads, which is ~10x faster than
    letting pymavlink decode everything; falls back to pymavlink's own robust
    reader when the file doesn't frame cleanly.
    """
    from pymavlink.dialects.v20 import ardupilotmega as mav

    records = _tlog_records(raw)
    if records is None:
        yield from _mavutil_messages(raw)
        return
    ids = {getattr(mav, f"MAVLINK_MSG_ID_{name}") for name in _TLOG_WANTED}
    link = mav.MAVLink(None)
    for start, end, msgid in records:
        if msgid not in ids:
            continue
        try:
            msg = link.decode(bytearray(raw[start:end]))
        except Exception:
            continue                                      # bad CRC or unknown version: skip it
        msg._timestamp = struct.unpack(">Q", raw[start - 8:start])[0] / 1e6
        yield msg


def _mavutil_messages(raw: bytes):
    from pymavlink import mavutil

    fd, path = tempfile.mkstemp(suffix=".tlog")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(raw)
        log = mavutil.mavlink_connection(path, dialect="ardupilotmega", robust_parsing=True)
        while True:
            msg = log.recv_match(type=_TLOG_WANTED)
            if msg is None:
                break
            yield msg
        log.close()
    finally:
        os.unlink(path)


def _read_tlog(raw: bytes, mission: str) -> list[dict]:
    from pymavlink import mavutil

    out = _Thinner(mission)
    armed_rows: list[dict] = []
    ever_armed = armed = False
    for msg in _tlog_messages(raw):
        kind = msg.get_type()
        ts = getattr(msg, "_timestamp", None)
        if kind == "HEARTBEAT":
            if msg.autopilot == mavutil.mavlink.MAV_AUTOPILOT_INVALID or msg.get_srcComponent() != 1:
                continue      # ground stations, gimbals, companions
            if out.drone == "ArduPilot" and msg.type in _VEHICLE_KIND:
                out.drone = f"ArduPilot {_VEHICLE_KIND[msg.type]}"
            now_armed = bool(msg.base_mode & mavutil.mavlink.MAV_MODE_FLAG_SAFETY_ARMED)
            if now_armed and not armed:
                out.last_clock = None         # start the armed stretch with a fresh sample
            armed, ever_armed = now_armed, ever_armed or now_armed
        elif kind == "GLOBAL_POSITION_INT":
            heading = msg.hdg / 100.0 if msg.hdg != 65535 else None
            kept = out.position(msg.time_boot_ms / 1000.0, ts, msg.lat / 1e7, msg.lon / 1e7,
                                msg.relative_alt / 1000.0, heading)
            if kept and armed:
                armed_rows.append(out.rows[-1])
        elif kind == "ATTITUDE" and out.heading is None:
            out.heading = math.degrees(msg.yaw) % 360.0
        elif kind == "SYS_STATUS" and msg.battery_remaining >= 0:
            out.battery = float(msg.battery_remaining)
        elif kind == "BATTERY_STATUS" and msg.battery_remaining >= 0:
            out.battery = float(msg.battery_remaining)
        elif kind == "MOUNT_STATUS":
            out.gimbal_pitch = msg.pointing_a / 100.0
            out.gimbal_yaw_body = msg.pointing_c / 100.0     # ArduPilot reports yaw relative to the vehicle
        elif kind == "GIMBAL_DEVICE_ATTITUDE_STATUS":
            pitch, yaw = _quaternion_pitch_yaw(msg.q)
            if all(math.isfinite(v) for v in (pitch, yaw)):
                out.gimbal_pitch = pitch
                if _yaw_in_earth_frame(msg.flags):
                    out.gimbal_yaw_earth, out.gimbal_yaw_body = yaw, None
                else:
                    out.gimbal_yaw_body, out.gimbal_yaw_earth = yaw, None
        elif kind == "STATUSTEXT" and msg.text.startswith("Ardu") and " V" in msg.text:
            out.drone = msg.text.split(" (")[0].strip()      # e.g. "ArduCopter V4.6.0", sent at boot
    rows = armed_rows if ever_armed and armed_rows else out.rows
    for row in rows:
        row["Drone_ID"] = out.drone
    return rows


def _read_dataflash(path: str, mission: str) -> list[dict]:
    from pymavlink import DFReader

    log = DFReader.DFReader_binary(path, zero_time_base=False)
    out = _Thinner(mission)
    use_pos = "POS" in log.name_to_id
    home_alt = None
    wanted = ["POS", "GPS", "ATT", "BAT", "MNT", "MSG"]
    while True:
        msg = log.recv_match(type=wanted)
        if msg is None:
            break
        kind = msg.get_type()
        ts = getattr(msg, "_timestamp", None)
        if kind == "POS":
            alt = getattr(msg, "RelHomeAlt", None)
            if alt is None:
                alt = getattr(msg, "RelOriginAlt", 0.0)
            out.position(msg.TimeUS / 1e6, ts, msg.Lat, msg.Lng, alt)
        elif kind == "GPS":
            if getattr(msg, "I", 0) != 0 or getattr(msg, "Status", 0) < 3:
                continue
            if home_alt is None:
                home_alt = msg.Alt
            if not use_pos:
                out.position(msg.TimeUS / 1e6, ts, msg.Lat, msg.Lng, msg.Alt - home_alt)
        elif kind == "ATT":
            out.heading = msg.Yaw % 360.0
        elif kind == "BAT" and getattr(msg, "Inst", getattr(msg, "Instance", 0)) == 0:
            remaining = getattr(msg, "RemPct", None)
            if remaining is not None and remaining >= 0:
                out.battery = float(remaining)
        elif kind == "MNT" and getattr(msg, "I", getattr(msg, "Instance", 0)) == 0:
            pitch = getattr(msg, "Pitch", None)
            if pitch is not None:
                out.gimbal_pitch = pitch
            if getattr(msg, "YawE", None) is not None:
                out.gimbal_yaw_earth = msg.YawE
            elif getattr(msg, "YawB", getattr(msg, "Yaw", None)) is not None:
                out.gimbal_yaw_body = getattr(msg, "YawB", getattr(msg, "Yaw", None))
        elif kind == "MSG" and out.drone == "ArduPilot" and msg.Message.startswith("Ardu") and " V" in msg.Message:
            out.drone = msg.Message.split(" (")[0].strip()
    for row in out.rows:
        row["Drone_ID"] = out.drone
    return out.rows


class ArduPilotTlog:
    id = "ardupilot_tlog"
    label = "ArduPilot / MAVLink .tlog"
    description = "Telemetry log recorded by Mission Planner, QGroundControl or MAVProxy."

    def detect(self, source: Source) -> float:
        return 1.0 if _looks_like_tlog(source.raw) else 0.0

    def parse(self, source: Source) -> MissionRows:
        mission = source.stem.upper() or "TLOG"
        try:
            rows = _read_tlog(source.raw, mission)
        except Exception as exc:
            raise ValueError(f"The .tlog could not be read: {exc}") from exc
        if not rows:
            raise ValueError("The .tlog has no GPS positions (GLOBAL_POSITION_INT with a fix).")
        return {mission: rows}


class ArduPilotDataflash:
    id = "ardupilot_bin"
    label = "ArduPilot DataFlash .bin"
    description = "Flight log written by an ArduPilot flight controller to its SD card."

    def detect(self, source: Source) -> float:
        return 1.0 if source.raw.startswith(_DATAFLASH_HEAD) else 0.0

    def parse(self, source: Source) -> MissionRows:
        mission = source.stem.upper() or "DATAFLASH"
        try:
            rows = _with_temp_file(source.raw, ".bin", lambda p: _read_dataflash(p, mission))
        except Exception as exc:
            raise ValueError(f"The .bin log could not be read: {exc}") from exc
        if not rows:
            raise ValueError("The .bin log has no GPS positions with a fix.")
        return {mission: rows}
