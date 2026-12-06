"""Live drone telemetry: connect to a drone, stream its state, export what was recorded.

Endpoints
  POST /live/connect       {address, drone_id}  start reading from a drone
  POST /live/disconnect                          stop reading
  GET  /live/status                              connection state + latest telemetry
  WS   /live/stream                              latest state + footprint, ~4 messages/s
  GET  /live/mission/{id}/csv                    download a recorded live mission

Connecting makes this server open a network connection to a caller-chosen
address, so every endpoint here only answers local clients and rejects browser
requests that come from another website (Origin check).
"""
from __future__ import annotations

import asyncio
import csv
import io
from typing import Optional
from urllib.parse import urlparse

from fastapi import APIRouter, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import Response
from pydantic import BaseModel, Field

from backend.services.live_mavlink import LiveState, LiveTelemetry, state_to_row, validate_address
from backend.services.live_mission import LiveMissionRecorder
from backend.services.telemetry import _row_to_footprint, _sanitize_for_json
from backend.state import _missions

router = APIRouter(prefix="/live")

STREAM_INTERVAL_S = 0.25
_LOCAL_HOSTS = {"127.0.0.1", "::1", "localhost"}

# One drone at a time: connecting again replaces the previous connection.
_recorder = LiveMissionRecorder()
_telemetry = LiveTelemetry(on_state=_recorder.on_state)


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


def _status() -> dict:
    state = _telemetry.snapshot()
    mission_id = _recorder.mission_id
    return {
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
    _telemetry.disconnect()
    _recorder.stop()
    mission_id = _recorder.start(body.drone_id)
    _telemetry.connect(address)
    return {"mission_id": mission_id, "address": address}


@router.post("/disconnect")
def disconnect(request: Request):
    _require_local(request)
    _telemetry.disconnect()
    _recorder.stop()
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
            key = (state.updated_at, state.connected, state.error, _recorder.mission_id)
            if key != last_key:  # send only when something changed
                await websocket.send_json(_message(state))
                last_key = key
            await asyncio.sleep(STREAM_INTERVAL_S)
    except (WebSocketDisconnect, RuntimeError):
        pass  # the browser went away
