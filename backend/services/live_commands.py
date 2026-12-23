"""Commands for a live drone: upload a survey mission, start it, return home.

These functions send real commands, so each one checks that the drone is in a
state where the command makes sense, waits for the drone's own acknowledgement,
and raises ``CommandError`` with a readable message if anything is off. They
work on ``LiveTelemetry`` (anything with ``snapshot``, ``send`` and ``listen``).

Only ArduPilot multicopters are supported. PX4 uses a different mode and
mission model, so commands are refused rather than guessed.

Mission layout sent to the drone (ArduPilot numbers the home slot 0):
    0  home placeholder (the drone's current position)
    1  take off to the first waypoint's altitude
    2  set ground speed            (only when a speed was given)
    .  one waypoint per survey point, altitudes relative to the take-off point
    n  return to launch            (the drone flies home when the survey ends)
"""
from __future__ import annotations

import queue
import threading
import time
from dataclasses import dataclass
from typing import Optional

from backend.services.live_mavlink import COPTER_MODES, MAV_AUTOPILOT_ARDUPILOTMEGA, COPTER_TYPES, LiveState

MAX_MISSION_WAYPOINTS = 500
MIN_ALTITUDE_M = 2.0
MAX_ALTITUDE_M = 500.0
MIN_SPEED_M_S = 0.5
MAX_SPEED_M_S = 30.0
FRESH_TELEMETRY_S = 3.0      # commands need telemetry newer than this

UPLOAD_TIMEOUT_S = 20.0
ACK_TIMEOUT_S = 8.0
STATE_TIMEOUT_S = 6.0

# MAVLink command ids
CMD_NAV_WAYPOINT = 16
CMD_NAV_RETURN_TO_LAUNCH = 20
CMD_NAV_TAKEOFF = 22
CMD_DO_CHANGE_SPEED = 178
CMD_DO_SET_MODE = 176
CMD_COMPONENT_ARM_DISARM = 400
CMD_MISSION_START = 300

FRAME_GLOBAL = 0
FRAME_GLOBAL_RELATIVE_ALT_INT = 6
MAV_MODE_FLAG_CUSTOM_MODE_ENABLED = 1
MISSION_ACCEPTED = 0
RESULT_ACCEPTED = 0
RESULT_IN_PROGRESS = 5

_RESULT_NAMES = {0: "accepted", 1: "temporarily rejected", 2: "denied", 3: "unsupported", 4: "failed",
                 5: "in progress", 6: "cancelled"}
_MODE_IDS = {name: number for number, name in COPTER_MODES.items()}


class CommandError(Exception):
    """A command could not be carried out. The message is meant for the user."""


# Set when the user asks the drone to come home. A mission start that is still
# running checks it between steps and stops, so it cannot switch the drone back
# to AUTO after the return-home request.
_abort_start = threading.Event()


def _check_abort() -> None:
    if _abort_start.is_set():
        raise CommandError("The start was stopped because return-home was requested.")


@dataclass(frozen=True)
class Waypoint:
    lat: float
    lon: float
    alt: float


# ── Checks ─────────────────────────────────────────────────────────────────

def require_ready(state: LiveState) -> None:
    """The drone must be linked, reporting fresh data, and be an ArduPilot copter."""
    if not state.connected:
        raise CommandError("Not connected to a drone.")
    if state.updated_at is None or time.time() - state.updated_at > FRESH_TELEMETRY_S:
        raise CommandError("Telemetry is not arriving; the drone's state is unknown.")
    if state.autopilot != MAV_AUTOPILOT_ARDUPILOTMEGA or state.vehicle_type not in COPTER_TYPES:
        raise CommandError("Commands are supported for ArduPilot multicopters only.")
    if state.mode is None or state.armed is None:
        raise CommandError("Waiting for the drone's first status message; try again in a moment.")


def validate_waypoints(waypoints: list[Waypoint], speed_m_s: Optional[float]) -> None:
    if not 1 <= len(waypoints) <= MAX_MISSION_WAYPOINTS:
        raise CommandError(f"A mission needs between 1 and {MAX_MISSION_WAYPOINTS} waypoints.")
    for wp in waypoints:
        if not (-90 <= wp.lat <= 90 and -180 <= wp.lon <= 180):
            raise CommandError("A waypoint has coordinates outside the valid range.")
        if not MIN_ALTITUDE_M <= wp.alt <= MAX_ALTITUDE_M:
            raise CommandError(f"Waypoint altitude must be between {MIN_ALTITUDE_M:g} and {MAX_ALTITUDE_M:g} m.")
    if speed_m_s is not None and not MIN_SPEED_M_S <= speed_m_s <= MAX_SPEED_M_S:
        raise CommandError(f"Speed must be between {MIN_SPEED_M_S:g} and {MAX_SPEED_M_S:g} m/s.")


# ── Mission upload ─────────────────────────────────────────────────────────

def build_mission_items(waypoints: list[Waypoint], home: tuple[float, float], speed_m_s: Optional[float]) -> list[dict]:
    """The full item list, in order, with ``seq`` already numbered."""
    def item(command, frame=FRAME_GLOBAL_RELATIVE_ALT_INT, p1=0.0, p2=0.0, p3=0.0, p4=0.0, lat=0.0, lon=0.0, alt=0.0):
        return {"command": command, "frame": frame, "p1": p1, "p2": p2, "p3": p3, "p4": p4,
                "x": round(lat * 1e7), "y": round(lon * 1e7), "z": float(alt)}

    items = [item(CMD_NAV_WAYPOINT, frame=FRAME_GLOBAL, lat=home[0], lon=home[1])]
    items.append(item(CMD_NAV_TAKEOFF, alt=waypoints[0].alt))
    if speed_m_s is not None:
        items.append(item(CMD_DO_CHANGE_SPEED, p1=1.0, p2=speed_m_s, p3=-1.0))   # 1 = ground speed
    items += [item(CMD_NAV_WAYPOINT, lat=wp.lat, lon=wp.lon, alt=wp.alt) for wp in waypoints]
    items.append(item(CMD_NAV_RETURN_TO_LAUNCH))
    for seq, entry in enumerate(items):
        entry["seq"] = seq
    return items


def upload_mission(telemetry, waypoints: list[Waypoint], speed_m_s: Optional[float] = None) -> int:
    """Send the survey to the drone with the MAVLink mission protocol. Returns the item count."""
    validate_waypoints(waypoints, speed_m_s)
    state = telemetry.snapshot()
    require_ready(state)
    if state.armed:
        raise CommandError("The drone is armed. Land and disarm it before sending a new mission.")
    if state.lat is None or state.lon is None:
        raise CommandError("The drone has no GPS position yet.")

    items = build_mission_items(waypoints, (state.lat, state.lon), speed_m_s)
    with telemetry.listen({"MISSION_REQUEST_INT", "MISSION_REQUEST", "MISSION_ACK"}) as inbox:
        telemetry.send(lambda link: link.mav.mission_count_send(link.target_system, link.target_component, len(items), 0))
        deadline = time.monotonic() + UPLOAD_TIMEOUT_S
        while True:
            try:
                msg = inbox.get(timeout=max(0.05, deadline - time.monotonic()))
            except queue.Empty:
                raise CommandError("The drone did not finish receiving the mission (timed out).")
            if time.monotonic() > deadline:
                raise CommandError("The drone did not finish receiving the mission (timed out).")
            if msg.get_type() == "MISSION_ACK":
                if msg.type == MISSION_ACCEPTED:
                    return len(items)
                raise CommandError(f"The drone rejected the mission (code {msg.type}).")
            if not 0 <= msg.seq < len(items):
                raise CommandError(f"The drone asked for mission item {msg.seq}, which does not exist.")
            entry = items[msg.seq]
            telemetry.send(lambda link, e=entry: link.mav.mission_item_int_send(
                link.target_system, link.target_component, e["seq"], e["frame"], e["command"],
                0, 1, e["p1"], e["p2"], e["p3"], e["p4"], e["x"], e["y"], e["z"], 0))


# ── Mode, arming, start, return home ───────────────────────────────────────

def _wait_for(telemetry, predicate, timeout_s: float) -> bool:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        if predicate(telemetry.snapshot()):
            return True
        time.sleep(0.1)
    return predicate(telemetry.snapshot())


def _command(telemetry, command: int, p1: float = 0.0, p2: float = 0.0, what: str = "command") -> None:
    """Send a COMMAND_LONG and wait for the drone to accept it."""
    with telemetry.listen({"COMMAND_ACK", "STATUSTEXT"}) as inbox:
        telemetry.send(lambda link: link.mav.command_long_send(
            link.target_system, link.target_component, command, 0, p1, p2, 0, 0, 0, 0, 0))
        deadline = time.monotonic() + ACK_TIMEOUT_S
        reasons: list[str] = []
        while True:
            try:
                msg = inbox.get(timeout=max(0.05, deadline - time.monotonic()))
            except queue.Empty:
                msg = None
            if msg is None or time.monotonic() > deadline:
                raise CommandError(f"The drone did not answer the {what} command (timed out).")
            if msg.get_type() == "STATUSTEXT":
                reasons.append(str(msg.text).strip())
                continue
            if msg.command != command or msg.result == RESULT_IN_PROGRESS:
                continue
            if msg.result == RESULT_ACCEPTED:
                return
            detail = f" ({'; '.join(reasons[-3:])})" if reasons else ""
            raise CommandError(f"The drone refused to {what}: {_RESULT_NAMES.get(msg.result, msg.result)}{detail}")


def set_mode(telemetry, mode: str) -> None:
    if mode not in _MODE_IDS:
        raise CommandError(f"Unknown flight mode {mode}.")
    _command(telemetry, CMD_DO_SET_MODE, MAV_MODE_FLAG_CUSTOM_MODE_ENABLED, _MODE_IDS[mode], what=f"switch to {mode}")
    if not _wait_for(telemetry, lambda s: s.mode == mode, STATE_TIMEOUT_S):
        raise CommandError(f"The drone accepted {mode} but did not switch to it.")


def arm(telemetry) -> None:
    _command(telemetry, CMD_COMPONENT_ARM_DISARM, 1.0, what="arm")
    if not _wait_for(telemetry, lambda s: s.armed is True, STATE_TIMEOUT_S):
        raise CommandError("The drone accepted the arm command but is not armed.")


def start_mission(telemetry) -> None:
    """Arm and fly the mission that is on the drone. It takes off immediately."""
    _abort_start.clear()
    require_ready(telemetry.snapshot())
    if telemetry.snapshot().mode != "GUIDED" and not telemetry.snapshot().armed:
        _check_abort()
        set_mode(telemetry, "GUIDED")           # ArduPilot arms most reliably in GUIDED
    if not telemetry.snapshot().armed:
        _check_abort()
        arm(telemetry)
    _check_abort()
    telemetry.send(lambda link: link.mav.mission_set_current_send(link.target_system, link.target_component, 1))
    _check_abort()
    set_mode(telemetry, "AUTO")
    # On the ground, AUTO alone does not take off: ArduCopter waits for the
    # pilot to raise the throttle. MISSION_START tells it to begin the mission.
    _check_abort()
    _command(telemetry, CMD_MISSION_START, 0.0, 0.0, what="start the mission")


def return_home(telemetry) -> None:
    """Switch to return-to-launch. Needs only a live link, so it works in any state."""
    _abort_start.set()          # stop a mission start that is still in progress
    state = telemetry.snapshot()
    if not state.connected:
        raise CommandError("Not connected to a drone.")
    if state.autopilot != MAV_AUTOPILOT_ARDUPILOTMEGA or state.vehicle_type not in COPTER_TYPES:
        raise CommandError("Commands are supported for ArduPilot multicopters only.")
    set_mode(telemetry, "RTL")
