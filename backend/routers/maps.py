"""Local-only map manager; imports never contact a map provider."""
from __future__ import annotations

import asyncio
import os
import tempfile

from fastapi import APIRouter, HTTPException, Request, Response
from starlette.concurrency import run_in_threadpool
from starlette.requests import ClientDisconnect

from backend.services import offline_maps as maps

router = APIRouter(tags=["offline maps"])
_write_lock = asyncio.Lock()


def _path(style: str):
    try:
        return maps.map_path(style)
    except maps.MapError as exc:
        raise HTTPException(404, str(exc)) from exc


def _require_local_action(request: Request):
    # Custom header prevents cross-origin form submissions; no CORS is enabled.
    if request.headers.get("X-Drone-Map-Action") != "1":
        raise HTTPException(403, "Map manager action header required")


def offline_only() -> bool:
    """A strict offline launch never offers online maps."""
    return os.environ.get("DRONE_MAPS_OFFLINE_ONLY") == "1"


@router.get("/maps")
def list_maps():
    layers = [maps.status(style) for style in maps.STYLES]
    return {"layers": layers, "maps": {row["style"]: row["available"] for row in layers},
            "directory": str(maps.map_directory()), "max_upload_bytes": maps.MAX_UPLOAD_BYTES,
            "offline": True, "offline_only": offline_only()}


@router.put("/maps/{style}")
async def import_map(style: str, request: Request):
    _require_local_action(request)
    path = _path(style)
    if style not in maps.MANAGED_STYLES:
        raise HTTPException(403, "Built-in demo map is read-only")
    if request.headers.get("content-type", "").split(";")[0] != "application/octet-stream":
        raise HTTPException(415, "Send a raw .mbtiles file")
    try:
        length = int(request.headers.get("content-length", "0"))
    except ValueError:
        raise HTTPException(400, "Invalid content length")
    if length > maps.MAX_UPLOAD_BYTES:
        raise HTTPException(413, "Map exceeds the upload limit")

    # Serialize writers, keep the previous layer intact on failed imports.
    async with _write_lock:
        temp = None
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=path.parent, suffix=".upload", delete=False) as output:
                from pathlib import Path
                temp = Path(output.name)
                total = 0
                async for chunk in request.stream():
                    total += len(chunk)
                    if total > maps.MAX_UPLOAD_BYTES:
                        raise HTTPException(413, "Map exceeds the upload limit")
                    await run_in_threadpool(output.write, chunk)
            await run_in_threadpool(maps.inspect, temp, thorough=True)
            await run_in_threadpool(os.replace, temp, path)
            temp = None
            return await run_in_threadpool(maps.status, style)
        except maps.MapError as exc:
            raise HTTPException(422, str(exc)) from exc
        except ClientDisconnect as exc:
            raise HTTPException(400, "Upload interrupted") from exc
        except OSError as exc:
            raise HTTPException(503, "Unable to save map. Check disk space and folder permissions.") from exc
        finally:
            if temp is not None:
                temp.unlink(missing_ok=True)


@router.delete("/maps/{style}")
async def delete_map(style: str, request: Request):
    _require_local_action(request)
    path = _path(style)
    if style not in maps.MANAGED_STYLES:
        raise HTTPException(403, "Built-in demo map is read-only")
    async with _write_lock:
        try:
            path.unlink(missing_ok=True)
        except OSError as exc:
            raise HTTPException(503, "Map is in use or the directory is not writable") from exc
    return maps.status(style)


@router.get("/tiles/{style}/{z}/{x}/{y}")
def get_tile(style: str, z: int, x: int, y: int):
    _path(style)
    result = maps.read_tile(style, z, x, y)
    if result is None:
        raise HTTPException(404, "Tile not available locally")
    data, mime = result
    return Response(data, media_type=mime, headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"})
