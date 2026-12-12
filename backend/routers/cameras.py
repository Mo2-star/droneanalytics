"""The camera table: which cameras the image pipeline recognises, and the user's own additions."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from backend.services.images import _refresh_cameras
from backend.state import _camera_catalog

router = APIRouter()


@router.get("/cameras")
async def list_cameras():
    return {"cameras": _camera_catalog.all()}


class CameraRequest(BaseModel):
    model: str = Field(..., min_length=1, max_length=60)
    make: str = Field("", max_length=60)
    name: str = Field("", max_length=120)
    sensor_width_mm: float
    sensor_height_mm: Optional[float] = None
    focal_length_mm: Optional[float] = None


@router.post("/cameras")
async def add_camera(req: CameraRequest):
    """Save a camera and re-apply it to the photos already loaded with that model."""
    try:
        camera = _camera_catalog.add_custom({
            "name": req.name, "make": req.make, "models": [req.model],
            "sensor_width_mm": req.sensor_width_mm, "sensor_height_mm": req.sensor_height_mm,
            "focal_length_mm": req.focal_length_mm,
        })
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"camera": camera, "refreshed_missions": _refresh_cameras(camera["models"])}


@router.delete("/cameras/{camera_id}")
async def delete_camera(camera_id: str):
    camera = _camera_catalog.delete_custom(camera_id)
    if camera is None:
        raise HTTPException(status_code=404, detail="Only cameras you added can be deleted.")
    return {"status": "ok", "refreshed_missions": _refresh_cameras(camera["models"])}
