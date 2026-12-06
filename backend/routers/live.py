"""Live drone telemetry: connect to a drone, stream its state, export what was recorded.

Endpoints
  POST /live/connect       {address, drone_id}  start reading from a drone
  POST /live/disconnect                          stop reading
  GET  /live/status                              connection state + latest telemetry
  WS   /live/stream                              latest state + footprint, ~4 messages/s
  GET  /live/mission/{id}/csv                    download a recorded live mission
  POST /live/mission/upload  {waypoints, speed}  put a survey on the drone (does not fly it)
  POST /live/mission/start   {token, confirm}    arm, take off and fly the uploaded survey
  POST /live/return-home                         switch the drone to return-to-launch
  GET  /live/commands                            what was sent to the drone, newest last

Starting a mission needs the token returned by the upload and an explicit
``confirm: true``, so a stale or accidental request cannot launch the drone.
Every command, allowed or refused, is written to ``live_logs/commands.log``.

Connecting makes this server open a network connection to a caller-chosen
address, so every endpoint here only answers local clients and rejects browser
requests that come from another website (Origin check).
"""
from __future__ import annotations

import asyncio
import csv
import io
import logging
import secrets
import threading
import time
from collections import deque
from logging.handlers import RotatingFileHandler
from typing import Optional
from urllib.parse import urlparse

from fastapi import APIRouter, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import Response
from pydantic import BaseModel, Field

from backend.config import LIVE_LOG_DIR
from backend.services import live_commands
from backend.services.live_commands import CommandError, Waypoint
from backend.services.live_mavlink import LiveState, LiveTelemetry, NotConnectedError, state_to_row, validate_address
from backend.services.live_mission import LiveMissionRecorder
from backend.services.telemetry import _row_to_footprint, _sanitize_for_json
from backend.state import _missions

router = APIRouter(prefix="/live")

STREAM_INTERVAL_S = 0.25
_LOCAL_HOSTS = {"127.0.0.1", "::1", "localhost"}

# One drone at a time: connecting again replaces the previous connection.
_recorder = LiveMissionRecorder()
_telemetry = LiveTelemetry(on_state=_recorder.on_state)


# ── Command log ───────────────────────────────────────────────────────────
_command_lock = threading.Lock()
_command_history: deque = deque(maxlen=200)
_file_logger: Optional[logging.Logger] = None


def _command_logger() -> Optional[logging.Logger]:
    """Log file for sent commands. Returns None (memory only) if it cannot be written."""
    global _file_logger
    if _file_logger is None:
        logger = logging.getLogger("live.commands")
        logger.setLevel(logging.INFO)
        logger.propagate = False
        try:
            LIVE_LOG_DIR.mkdir(parents=True, exist_ok=True)
            handler = RotatingFileHandler(LIVE_LOG_DIR / "commands.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")
            handler.setFormatter(logging.Formatter("%(message)s"))
            logger.addHandler(handler)
        except OSError:
            pass
        _file_logger = logger
    return _file_logger if _file_logger.handlers else None


def _record_command(action: str, outcome: str, detail: str = "", **params) -> None:
    entry = {
        "time": time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime()) + " UTC",
        "action": action,
        "outcome": outcome,        # ok | refused | failed
        "address": _telemetry.snapshot().address,
        "detail": detail,
        "params": params,
    }
    _command_history.append(entry)
    logger = _command_logger()
    if logger is not None:
        logger.info("%s | %s | %s | %s | %s | %s", entry["time"], action, outcome, entry["address"], detail, params)


# The mission last sent to the drone from this connection, awaiting a start.
_uploaded: Optional[dict] = None


class ConnectRequest(BaseModel):
    address: str = Field(..., max_length=200, description="e.g. tcp:127.0.0.1:5760 or udpin:0.0.0.0:14550")
    drone_id: str = Field("LIVE", pattern=r"^[A-Za-z0-9_-]{1,32}$")


def _is_local_request(client_host: Optional[str], origin: Optional[str]) -> bool:
    if client_host not in _LOCAL_HOSTS:
        return False
    if origin and urlparse(origin).hostname not in _LOCAL_HOSTS:
        return False  # a browser page from another website
    return True


def _require_local(request: Request) -> None:
    host = request.client.host if request.client else None
    if not _is_local_request(host, request.headers.get("origin")):
        raise HTTPException(status_code=403, detail="Live telemetry is available to local clients only.")


MISSION_STATE_COMPLETE = 5


def _progress(state: LiveState) -> Optional[dict]:
    """Where the drone is in the mission this app started, in user terms.

    phase: takeoff | survey | returning | interrupted | complete | ended
      interrupted  the drone left AUTO mid-flight (return-home, a pilot, a failsafe)
      complete     the autopilot reports the whole mission as finished
      ended        the drone flew, was taken off the mission, and has since disarmed
    Only reported for a mission started from here on the current connection.
    """
    upload = _uploaded
    if upload is None or not upload.get("started"):
        return None
    count = upload["waypoints"]
    result = {"waypoint": 0, "waypoints": count}
    if state.armed:
        upload["flew"] = True
    if state.mission_state == MISSION_STATE_COMPLETE and upload.get("flew"):
        return {**result, "waypoint": count, "phase": "complete"}
    if state.armed is False and upload.get("flew"):
        return {**result, "phase": "ended"}
    if state.armed and state.mode != "AUTO":
        return {**result, "phase": "interrupted", "mode": state.mode}
    if state.mission_seq is None:
        return None
    first = 2 + (1 if upload["speed_m_s"] is not None else 0)   # item 0 home, 1 takeoff, then maybe a speed item
    if state.mission_seq < first:
        return {**result, "phase": "takeoff"}
    if state.mission_seq < first + count:
        return {**result, "phase": "survey", "waypoint": state.mission_seq - first + 1}
    return {**result, "phase": "returning", "waypoint": count}


def _status() -> dict:
    state = _telemetry.snapshot()
    mission_id = _recorder.mission_id
    upload = _uploaded
    return {
        "progress": _progress(state),
        "uploaded": None if upload is None else {
            "waypoints": upload["waypoints"], "altitude_m": upload["altitude_m"], "speed_m_s": upload["speed_m_s"],
        },
        "connected": state.connected,
        "address": state.address,
        "error": state.error,
        "mission_id": mission_id,
        "rows": len(_missions.get(mission_id, [])) if mission_id else 0,
        "state": state.to_dict(),
    }


def _message(state: LiveState) -> dict:
    """What the stream sends: status, latest state and the current footprint."""
    row = state_to_row(state, _recorder.mission_id or "LIVE")
    footprint = _row_to_footprint(row) if row else None  # None while on the ground
    message = _status()
    message["footprint"] = footprint
    return _sanitize_for_json(message)


@router.post("/connect")
def connect(body: ConnectRequest, request: Request):
    _require_local(request)
    try:
        address = validate_address(body.address)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    global _uploaded
    _telemetry.disconnect()
    _recorder.stop()
    _uploaded = None
    mission_id = _recorder.start(body.drone_id)
    _telemetry.connect(address)
    return {"mission_id": mission_id, "address": address}


@router.post("/disconnect")
def disconnect(request: Request):
    global _uploaded
    _require_local(request)
    _telemetry.disconnect()
    _recorder.stop()
    _uploaded = None
    return _status()


@router.get("/status")
def status(request: Request):
    _require_local(request)
    return _status()


@router.get("/mission/{mission_id}/csv")
def export_csv(mission_id: str, request: Request):
    _require_local(request)
    rows = _missions.get(mission_id)
    if not mission_id.startswith("LIVE_") or rows is None:
        raise HTTPException(status_code=404, detail=f"Live mission '{mission_id}' not found.")
    out = io.StringIO()
    if rows:
        writer = csv.DictWriter(out, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    return Response(
        out.getvalue(),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{mission_id}.csv"'},
    )


class WaypointIn(BaseModel):
    lat: float = Field(..., ge=-90, le=90)
    lon: float = Field(..., ge=-180, le=180)
    alt: float = Field(..., ge=live_commands.MIN_ALTITUDE_M, le=live_commands.MAX_ALTITUDE_M, description="metres above the take-off point")


class UploadRequest(BaseModel):
    waypoints: list[WaypointIn] = Field(..., min_length=1, max_length=live_commands.MAX_MISSION_WAYPOINTS)
    speed_m_s: Optional[float] = Field(None, ge=live_commands.MIN_SPEED_M_S, le=live_commands.MAX_SPEED_M_S)


class StartRequest(BaseModel):
    token: str = Field(..., max_length=100)
    confirm: bool = False


def _run_command(action: str, work, exclusive: bool = True, **params):
    """Run one drone command, always logged, errors as HTTP 409.

    Exclusive commands run one at a time. Return-home is not exclusive: it must
    go through even while a mission start is still in progress.
    """
    if exclusive and not _command_lock.acquire(blocking=False):
        _record_command(action, "refused", "another command is in progress", **params)
        raise HTTPException(status_code=409, detail="Another command is still in progress.")
    try:
        result = work()
    except (CommandError, NotConnectedError) as exc:
        _record_command(action, "refused", str(exc), **params)
        raise HTTPException(status_code=409, detail=str(exc))
    except Exception as exc:  # unexpected: log it, do not leak internals
        _record_command(action, "failed", f"{type(exc).__name__}: {exc}", **params)
        raise HTTPException(status_code=500, detail="The command failed unexpectedly. See the command log.")
    finally:
        if exclusive:
            _command_lock.release()
    _record_command(action, "ok", **params)
    return result


@router.post("/mission/upload")
def upload_mission(body: UploadRequest, request: Request):
    """Put a survey on the drone. This does not arm or move it."""
    global _uploaded
    _require_local(request)
    waypoints = [Waypoint(w.lat, w.lon, w.alt) for w in body.waypoints]
    params = {"waypoints": len(waypoints), "altitude_m": waypoints[0].alt, "speed_m_s": body.speed_m_s}

    def work():
        return live_commands.upload_mission(_telemetry, waypoints, body.speed_m_s)

    items = _run_command("upload_mission", work, **params)
    token = secrets.token_urlsafe(16)
    _uploaded = {**params, "token": token, "address": _telemetry.snapshot().address}
    return {"token": token, "items": items, **params, "returns_home": True}


@router.post("/mission/start")
def start_mission(body: StartRequest, request: Request):
    """Arm, take off and fly the uploaded survey."""
    _require_local(request)
    upload = _uploaded
    params = {"waypoints": upload["waypoints"] if upload else None}

    def work():
        if not body.confirm:
            raise CommandError("The start was not confirmed.")
        if upload is None or not secrets.compare_digest(body.token, upload["token"]):
            raise CommandError("No matching uploaded mission. Send the mission to the drone again.")
        if upload["address"] != _telemetry.snapshot().address:
            raise CommandError("The mission was sent over a different connection. Send it again.")
        live_commands.start_mission(_telemetry)

    _run_command("start_mission", work, **params)
    upload["started"] = True
    upload["flew"] = True       # the start only succeeds with the drone armed and in AUTO
    return _status()


@router.post("/return-home")
def return_home(request: Request):
    """Switch to return-to-launch. Needs no confirmation: it is the way to stop a flight."""
    _require_local(request)
    _run_command("return_home", lambda: live_commands.return_home(_telemetry), exclusive=False)
    return _status()


@router.get("/commands")
def command_log(request: Request):
    _require_local(request)
    return {"commands": list(_command_history)}


@router.websocket("/stream")
async def stream(websocket: WebSocket):
    host = websocket.client.host if websocket.client else None
    if not _is_local_request(host, websocket.headers.get("origin")):
        await websocket.close(code=1008)  # policy violation
        return
    await websocket.accept()
    last_key = None
    try:
        while True:
            state = _telemetry.snapshot()
            key = (state.updated_at, state.connected, state.error, _recorder.mission_id, state.mission_state)
            if key != last_key:  # send only when something changed
                await websocket.send_json(_message(state))
                last_key = key
            await asyncio.sleep(STREAM_INTERVAL_S)
    except (WebSocketDisconnect, RuntimeError):
        pass  # the browser went away
