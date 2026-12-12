"""
drone_catalog.py
================
Drone catalog and feasibility helpers for the mission planner.

Built-in drones come from drones.json (shipped with the app); drones the user
adds from the dashboard are kept in a separate JSON file so they survive
restarts and app updates.

Battery interpretation: when a manufacturer spec lists a range, the maximum
value is used for max_flight_time_min.  Safe flight time is then computed as
80% of that value (conservative field-safe estimate).
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

from json_store import read_items, write_items

_SAFE_FACTOR = 0.8
BUILTIN_PATH = Path(__file__).resolve().parent / "drones.json"
MAX_CUSTOM_DRONES = 200


@dataclass
class DroneSpec:
    """Specification for one drone model."""
    id: str                    # URL-safe slug, unique across all drones
    series: str                # e.g. "Mini", "Mavic", "Air", "Enterprise", "FPV"
    model: str                 # Display name, e.g. "DJI Mini 5 Pro"
    cruise_speed_kmh: float    # Typical cruise speed in km/h
    max_speed_kmh: float       # Maximum recorded speed in km/h
    max_flight_time_min: float # Manufacturer max battery time in minutes
    custom: bool = False       # added by the user

    @property
    def safe_flight_time_min(self) -> float:
        """Conservative safe flight time = manufacturer max × 0.8."""
        return self.max_flight_time_min * _SAFE_FACTOR

    def to_dict(self) -> dict:
        return {
            "id":                   self.id,
            "series":               self.series,
            "model":                self.model,
            "cruise_speed_kmh":     self.cruise_speed_kmh,
            "max_speed_kmh":        self.max_speed_kmh,
            "max_flight_time_min":  self.max_flight_time_min,
            "safe_flight_time_min": round(self.safe_flight_time_min, 1),
            "custom":               self.custom,
        }


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def validate_drone(entry: dict, *, custom: bool = False) -> DroneSpec:
    """Build a DroneSpec from a dict; raise ValueError with a message for the user."""
    model = str(entry.get("model") or "").strip()
    if not model:
        raise ValueError("model must not be empty.")
    if len(model) > 80:
        raise ValueError("model must be at most 80 characters.")
    try:
        cruise, top, minutes = (float(entry[k]) for k in ("cruise_speed_kmh", "max_speed_kmh", "max_flight_time_min"))
    except (KeyError, TypeError, ValueError):
        raise ValueError("Speeds and flight time must be numbers.")
    if not all(math.isfinite(v) and v > 0 for v in (cruise, top, minutes)):
        raise ValueError("Speed and flight time values must be positive.")
    if cruise > top:
        raise ValueError("Cruise speed can't be higher than the maximum speed.")
    if top > 400 or minutes > 24 * 60:
        raise ValueError("Speed must be at most 400 km/h and flight time at most 24 h.")
    drone_id = str(entry.get("id") or "").strip()
    if not drone_id:
        if not slugify(model):
            raise ValueError("model needs at least one letter or digit.")
        drone_id = "custom-" + slugify(model)
    if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", drone_id):
        raise ValueError(f"Invalid drone id '{drone_id}'.")
    series = str(entry.get("series") or "").strip()[:40] or ("Custom" if custom else "Other")
    return DroneSpec(drone_id, series, model, cruise, top, minutes, custom)


def _read_drones(path: Optional[Path], custom: bool) -> List[DroneSpec]:
    drones = []
    for item in read_items(path, "drones"):
        try:
            drones.append(validate_drone(item, custom=custom))
        except (ValueError, AttributeError):
            continue
    return drones


class DroneCatalog:
    def __init__(self, builtin_path: Path = BUILTIN_PATH, custom_path: Optional[Path] = None):
        self.builtin_path = Path(builtin_path)
        self.custom_path = Path(custom_path) if custom_path else None
        self._builtin: Optional[List[DroneSpec]] = None
        self._custom: Optional[List[DroneSpec]] = None

    def builtin(self) -> List[DroneSpec]:
        if self._builtin is None:
            self._builtin = _read_drones(self.builtin_path, custom=False)
        return list(self._builtin)

    def custom(self) -> List[DroneSpec]:
        if self._custom is None:
            self._custom = _read_drones(self.custom_path, custom=True)
        return list(self._custom)

    def all(self) -> List[DroneSpec]:
        return self.builtin() + self.custom()

    def get(self, drone_id: str) -> Optional[DroneSpec]:
        return next((d for d in self.all() if d.id == drone_id), None)

    def add_custom(self, entry: dict) -> DroneSpec:
        if self.custom_path is None:
            raise ValueError("Custom drones are not enabled.")
        drone = validate_drone({**entry, "id": None}, custom=True)
        if self.get(drone.id) is not None:
            raise KeyError(drone.id)
        custom = self.custom()
        if len(custom) >= MAX_CUSTOM_DRONES:
            raise ValueError(f"Too many custom drones (max {MAX_CUSTOM_DRONES}). Delete some first.")
        self._save(custom + [drone])
        return drone

    def delete_custom(self, drone_id: str) -> bool:
        custom = self.custom()
        kept = [d for d in custom if d.id != drone_id]
        if len(kept) == len(custom):
            return False
        self._save(kept)
        return True

    def _save(self, drones: List[DroneSpec]) -> None:
        items = [{k: v for k, v in d.to_dict().items() if k not in ("safe_flight_time_min", "custom")}
                 for d in drones]
        write_items(self.custom_path, "drones", items)
        self._custom = drones


# The catalog the app uses; backend/state.py points custom_path at the user's data folder.
CATALOG = DroneCatalog()
BUILTIN_DRONES: List[DroneSpec] = CATALOG.builtin()


# ---------------------------------------------------------------------------
# Feasibility helper
# ---------------------------------------------------------------------------

def check_feasibility(drone: DroneSpec, route_distance_m: float) -> dict:
    """
    Determine whether a planned route is feasible for the given drone.

    Parameters
    ----------
    drone            : DroneSpec
    route_distance_m : float   Total route length in metres.

    Returns
    -------
    dict with keys:
        feasible            bool
        estimated_time_min  float  Estimated flight time at cruise speed
        safe_flight_time_min float  Drone's safe battery limit (max × 0.8)
        distance_km         float  Route length in km
        battery_usage_pct   float  estimated / safe × 100 (capped at 200)
        reason              str    Empty when feasible; explanation when not
    """
    if route_distance_m <= 0.0:
        return {
            "feasible":             True,
            "estimated_time_min":   0.0,
            "safe_flight_time_min": round(drone.safe_flight_time_min, 1),
            "distance_km":          0.0,
            "battery_usage_pct":    0.0,
            "reason":               "",
        }

    cruise_speed_ms = drone.cruise_speed_kmh / 3.6
    estimated_time_min = (route_distance_m / cruise_speed_ms) / 60.0
    safe_time = drone.safe_flight_time_min
    feasible = estimated_time_min <= safe_time
    battery_pct = min(estimated_time_min / safe_time * 100.0, 200.0) if safe_time > 0 else 200.0

    reason = (
        ""
        if feasible
        else (
            f"Mission needs ~{estimated_time_min:.1f} min but safe limit for "
            f"{drone.model} is {safe_time:.1f} min "
            f"({drone.max_flight_time_min:.0f} min max × 0.8)"
        )
    )

    return {
        "feasible":             feasible,
        "estimated_time_min":   round(estimated_time_min, 1),
        "safe_flight_time_min": round(safe_time, 1),
        "distance_km":          round(route_distance_m / 1000.0, 2),
        "battery_usage_pct":    round(battery_pct, 1),
        "reason":               reason,
    }
