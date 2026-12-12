from __future__ import annotations

from drone_catalog import DroneSpec
from fastapi import HTTPException
from backend.state import _drone_catalog


def _lookup_drone_spec(drone_id: str, status_code: int = 404) -> DroneSpec:
    drone = _drone_catalog.get(drone_id)
    if drone is None:
        raise HTTPException(
            status_code=status_code,
            detail=f"Unknown drone_id '{drone_id}'. Use GET /drones to list available drone IDs.",
        )
    return drone
