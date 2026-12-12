"""Live drone telemetry over MAVLink.

``LiveTelemetry`` connects to a drone (or a simulator such as ArduPilot SITL)
at an address chosen by the caller, reads telemetry on a background thread and
keeps the **latest state** as a snapshot. It does not store history and does
not talk to the UI; those are separate layers.

The message decoding lives in :func:`apply_message`, a pure function, so it can
be tested without a drone. ``pymavlink`` is imported only when connecting, so
the rest of the application still starts if it is not installed.
"""
from __future__ import annotations

import contextlib
import math
import queue
import threading
import time
from dataclasses import asdict, dataclass
from typing import Callable, Optional

# Only network transports are accepted. pymavlink also understands serial
# device paths and replay files, which must never come from an API caller.
ALLOWED_SCHEMES = ("tcp", "udp", "udpin", "udpout")

HEARTBEAT_TIMEOUT_S = 10.0     # waiting for the first heartbeat after connecting
STALE_AFTER_S = 5.0            # no message for this long -> link considered lost
RECONNECT_DELAY_S = 2.0
STREAM_RATE_HZ = 4
MIN_ROW_ALTITUDE_M = 2.0       # below this the drone is on the ground; its footprint is meaningless

# MAVLink "value not available" markers
_INVALID_INT32 = 0x7FFFFFFF
_INVALID_HDG = 65535

# HEARTBEAT fields
MAV_AUTOPILOT_ARDUPILOTMEGA = 3
MAV_AUTOPILOT_INVALID = 8
MAV_TYPE_GCS = 6
_MAV_MODE_FLAG_SAFETY_ARMED = 128
# Vehicle types that ArduPilot reports as multicopters.
COPTER_TYPES = {2, 3, 4, 13, 14, 15}
# ArduCopter flight modes, by custom_mode number.
COPTER_MODES = {
    0: "STABILIZE", 1: "ACRO", 2: "ALT_HOLD", 3: "AUTO", 4: "GUIDED", 5: "LOITER", 6: "RTL",
    7: "CIRCLE", 9: "LAND", 11: "DRIFT", 13: "SPORT", 14: "FLIP", 15: "AUTOTUNE", 16: "POSHOLD",
    17: "BRAKE", 18: "THROW", 19: "AVOID_ADSB", 20: "GUIDED_NOGPS", 21: "SMART_RTL",
}


class NotConnectedError(RuntimeError):
    """Raised when a command is sent while there is no live link to the drone."""


def validate_address(address: str) -> str:
    """Return the cleaned ``scheme:host:port`` address or raise ``ValueError``."""
    if not isinstance(address, str):
        raise ValueError("Address must be a string.")
    address = address.strip()
    scheme, sep, rest = address.partition(":")
    if not sep or scheme.lower() not in ALLOWED_SCHEMES:
        raise ValueError(
            f"Address must start with one of: {', '.join(s + ':' for s in ALLOWED_SCHEMES)} "
            "(for example tcp:192.168.1.10:5760)."
        )
    host, sep, port = rest.rpartition(":")
    if not sep or not host or not port.isdigit() or not (0 < int(port) < 65536):
        raise ValueError("Address must look like scheme:host:port, with a port from 1 to 65535.")
    return f"{scheme.lower()}:{host}:{int(port)}"


@dataclass
class LiveState:
    """Latest known state of the drone. ``None`` means "not received yet"."""

    connected: bool = False
    address: Optional[str] = None
    error: Optional[str] = None
    system_id: Optional[int] = None
    lat: Optional[float] = None
    lon: Optional[float] = None
    alt_msl_m: Optional[float] = None
    alt_agl_m: Optional[float] = None       # height above the home point
    heading_deg: Optional[float] = None     # 0 = north, clockwise
    roll_deg: Optional[float] = None
    pitch_deg: Optional[float] = None
    yaw_deg: Optional[float] = None
    groundspeed_m_s: Optional[float] = None
    battery_pct: Optional[float] = None
    mission_seq: Optional[int] = None       # mission item the autopilot is on
    mission_state: Optional[int] = None     # 3 active, 4 paused, 5 complete (MAV_MISSION_STATE)
    armed: Optional[bool] = None
    mode: Optional[str] = None              # flight mode name; only known for ArduPilot copters
    autopilot: Optional[int] = None         # MAV_AUTOPILOT
    vehicle_type: Optional[int] = None      # MAV_TYPE
    updated_at: Optional[float] = None      # unix time of the last message

    def to_dict(self) -> dict:
        return asdict(self)


def apply_message(state: LiveState, msg, system_id: Optional[int] = None) -> bool:
    """Update ``state`` from one pymavlink message. Return True if it changed.

    ``system_id`` is the drone's MAVLink system id; heartbeats from other
    systems (a ground station on the same link) are ignored.
    """
    kind = msg.get_type()
    if kind == "HEARTBEAT":
        source = msg.get_srcSystem() if hasattr(msg, "get_srcSystem") else system_id
        if (msg.type == MAV_TYPE_GCS or msg.autopilot == MAV_AUTOPILOT_INVALID
                or (system_id is not None and source != system_id)):
            return False
        state.armed = bool(msg.base_mode & _MAV_MODE_FLAG_SAFETY_ARMED)
        state.autopilot = msg.autopilot
        state.vehicle_type = msg.type
        is_copter = msg.autopilot == MAV_AUTOPILOT_ARDUPILOTMEGA and msg.type in COPTER_TYPES
        state.mode = COPTER_MODES.get(msg.custom_mode, f"MODE_{msg.custom_mode}") if is_copter else None
    elif kind == "MISSION_CURRENT":
        state.mission_seq = msg.seq
        state.mission_state = getattr(msg, "mission_state", None)
    elif kind == "GLOBAL_POSITION_INT":
        if msg.lat != _INVALID_INT32 and msg.lon != _INVALID_INT32 and not (msg.lat == 0 and msg.lon == 0):
            state.lat = msg.lat / 1e7
            state.lon = msg.lon / 1e7
        if msg.alt != _INVALID_INT32:
            state.alt_msl_m = msg.alt / 1000.0
        if msg.relative_alt != _INVALID_INT32:
            state.alt_agl_m = msg.relative_alt / 1000.0
        if msg.hdg != _INVALID_HDG:
            state.heading_deg = msg.hdg / 100.0
    elif kind == "ATTITUDE":
        state.roll_deg = math.degrees(msg.roll)
        state.pitch_deg = math.degrees(msg.pitch)
        state.yaw_deg = math.degrees(msg.yaw) % 360.0
    elif kind == "VFR_HUD":
        state.groundspeed_m_s = float(msg.groundspeed)
    elif kind == "SYS_STATUS":
        state.battery_pct = float(msg.battery_remaining) if msg.battery_remaining >= 0 else None
    else:
        return False
    state.updated_at = time.time()
    return True


def state_to_row(state: LiveState, mission_id: str, drone_id: str = "LIVE") -> Optional[dict]:
    """Turn the latest state into a telemetry row shaped like a CSV row.

    The result can be fed to ``_row_to_footprint`` unchanged. Fields the drone
    does not report (signal, weather, wind) are left empty. Returns ``None``
    when there is no usable fix yet, or the drone is below ``MIN_ROW_ALTITUDE_M``
    above its home point (on the ground).
    """
    if state.lat is None or state.lon is None or state.alt_agl_m is None:
        return None
    if state.alt_agl_m < MIN_ROW_ALTITUDE_M:
        return None
    heading = state.heading_deg if state.heading_deg is not None else state.yaw_deg
    if heading is None:
        return None
    stamp = time.gmtime(state.updated_at if state.updated_at is not None else time.time())
    return {
        "Drone_ID": drone_id,
        "Mission_ID": mission_id,
        "Timestamp": time.strftime("%Y-%m-%d %H:%M:%S", stamp),  # UTC
        "Latitude": state.lat,
        "Longitude": state.lon,
        "Altitude_m": state.alt_agl_m,
        "Heading": heading,
        "Speed_m_s": state.groundspeed_m_s if state.groundspeed_m_s is not None else "",
        "Battery_pct": state.battery_pct if state.battery_pct is not None else "",
        "Signal_pct": "",
        "Mission_Type": "Live",
    }


class LiveTelemetry:
    """Background MAVLink reader. One instance handles one drone at a time."""

    def __init__(self, on_state: Optional[Callable[[LiveState], None]] = None) -> None:
        # on_state is called on the reader thread with a copy of the state after
        # every message that changed it. It must be quick and must not block.
        self._on_state = on_state
        self._lock = threading.Lock()
        self._state = LiveState()
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self._link = None                       # live pymavlink connection, or None
        self._send_lock = threading.Lock()      # one sender at a time
        self._listeners: list[tuple[frozenset, queue.Queue]] = []

    # -- public API ---------------------------------------------------------

    def connect(self, address: str) -> None:
        """Start reading from ``address``. Replaces any existing connection."""
        address = validate_address(address)
        self.disconnect()
        self._stop = threading.Event()
        with self._lock:
            self._state = LiveState(address=address)
        self._thread = threading.Thread(
            target=self._run, args=(address, self._stop), name="live-mavlink", daemon=True
        )
        self._thread.start()

    def disconnect(self) -> None:
        self._stop.set()
        thread, self._thread = self._thread, None
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=5.0)
        with self._lock:
            self._state.connected = False

    def snapshot(self) -> LiveState:
        with self._lock:
            return LiveState(**asdict(self._state))

    def send(self, action: Callable):
        """Run ``action(link)`` while holding the send lock; return its result.

        ``link`` is the pymavlink connection. Raises ``NotConnectedError`` when
        there is no live link.
        """
        with self._send_lock:
            link = self._link
            if link is None or not self.snapshot().connected:
                raise NotConnectedError("Not connected to a drone.")
            return action(link)

    @contextlib.contextmanager
    def listen(self, message_types):
        """Yield a queue that receives every incoming message of the given types.

        Open it *before* sending the request, so a fast reply is not missed.
        """
        entry = (frozenset(message_types), queue.Queue())
        with self._lock:
            self._listeners.append(entry)
        try:
            yield entry[1]
        finally:
            with self._lock:
                self._listeners.remove(entry)

    # -- background thread --------------------------------------------------

    def _set_error(self, text: Optional[str]) -> None:
        with self._lock:
            self._state.error = text
            self._state.connected = False

    def _run(self, address: str, stop: threading.Event) -> None:
        try:
            from pymavlink import mavutil
        except ImportError:
            self._set_error("pymavlink is not installed (pip install pymavlink).")
            return

        while not stop.is_set():
            link = None
            try:
                link = mavutil.mavlink_connection(address)
                if link.wait_heartbeat(timeout=HEARTBEAT_TIMEOUT_S) is None:
                    raise TimeoutError("No heartbeat from the drone.")
                link.mav.request_data_stream_send(
                    link.target_system, link.target_component,
                    mavutil.mavlink.MAV_DATA_STREAM_ALL, STREAM_RATE_HZ, 1,
                )
                with self._lock:
                    self._state.connected = True
                    self._state.error = None
                    self._state.system_id = link.target_system
                self._link = link
                self._read_loop(link, stop)
            except Exception as exc:  # network errors, timeouts, bad data
                self._set_error(f"{type(exc).__name__}: {exc}")
            finally:
                self._link = None
                if link is not None:
                    try:
                        link.close()
                    except Exception:
                        pass
            stop.wait(RECONNECT_DELAY_S)

    def _read_loop(self, link, stop: threading.Event) -> None:
        last_rx = time.monotonic()
        while not stop.is_set():
            msg = link.recv_match(blocking=True, timeout=1.0)
            if msg is None or msg.get_type() == "BAD_DATA":
                if time.monotonic() - last_rx > STALE_AFTER_S:
                    raise TimeoutError("Telemetry stopped arriving.")
                continue
            last_rx = time.monotonic()
            kind = msg.get_type()
            with self._lock:
                changed = apply_message(self._state, msg, getattr(link, "target_system", None))
                snapshot = LiveState(**asdict(self._state)) if changed and self._on_state else None
                listeners = [q for types, q in self._listeners if kind in types]
            for q in listeners:
                q.put(msg)
            if snapshot is not None:
                try:
                    self._on_state(snapshot)
                except Exception as exc:  # a faulty listener must not drop the link
                    with self._lock:
                        self._state.error = f"on_state failed: {type(exc).__name__}: {exc}"
