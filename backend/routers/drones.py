from __future__ import annotations

from fastapi import APIRouter
from fastapi import HTTPException
from pydantic import BaseModel
from backend.state import _drone_catalog

router = APIRouter()


def _catalog() -> list[dict]:
    return [d.to_dict() for d in _drone_catalog.all()]


@router.get("/drones")
async def list_drones():
    """Return the full drone catalog (built-in + drones the user added, kept on disk)."""
    return {"drones": _catalog()}


class CustomDroneRequest(BaseModel):
    model: str
    series: str = "Custom"
    cruise_speed_kmh: float
    max_speed_kmh: float
    max_flight_time_min: float


@router.post("/drones")
async def add_custom_drone(req: CustomDroneRequest):
    """Add a drone to the catalog; it is saved and survives restarts."""
    try:
        drone = _drone_catalog.add_custom(req.model_dump())
    except KeyError as exc:
        raise HTTPException(status_code=409, detail=f"A drone with id '{exc.args[0]}' already exists.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"drone": drone.to_dict(), "drones": _catalog()}


@router.delete("/drones/{drone_id}")
async def delete_custom_drone(drone_id: str):
    """Remove a drone the user added (built-in drones can't be removed)."""
    if not _drone_catalog.delete_custom(drone_id):
        raise HTTPException(status_code=404, detail="Only drones you added can be deleted.")
    return {"status": "ok", "drones": _catalog()}
