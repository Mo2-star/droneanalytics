"""
camera_view.py — "where was the camera looking?" fields for footprint dicts.

Shared by the CSV/SRT telemetry flow and the image-mission flow so both
return the same JSON shape to the dashboard.

The existing `corners` field is left untouched (it feeds the heatmap and the
mosaic stitcher, which assume a nadir camera). The view-direction data lives
in separate fields:

  camera_yaw      degrees from North, clockwise — where the camera faced
  camera_pitch    degrees from vertical (0 = straight down, 90 = horizon)
  look_at         {lat, lon} ground point at the image centre, or None
  view_corners    4 × {lat, lon} of the real (possibly tilted) footprint, or None
  view_truncated  True when view_corners were clipped at MAX_VIEW_RANGE_M
  angles_source   "gimbal"  — measured camera angles from the file
                  "derived" — estimated from the direction of flight
"""

from __future__ import annotations

import math
from typing import Optional

from footprint_calculator import FootprintCalculator, dji_pitch_to_calculator, look_at_point
from models import CameraConfig, DroneTelemetry, GimbalMode, GPSCoordinate

# Pitches within this many degrees of vertical are drawn as a nadir rectangle.
NEAR_NADIR_TOLERANCE_DEG = 5.0

# Tilted footprints are clipped at this horizontal distance from the drone so a
# camera aimed near the horizon doesn't draw a polygon reaching for kilometres.
MAX_VIEW_RANGE_M = 500.0

# Photos tilted further than this from straight down are left out of the
# mosaic (they stay on the map): their far side is stretched and blurred, and
# a flat-ground placement is only accurate close to the drone.
MAX_MOSAIC_TILT_DEG = 20.0


def parse_optional_angle(value) -> Optional[float]:
    """Parse a CSV/XMP angle value; return None when empty or not a finite number."""
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    try:
        angle = float(text)
    except ValueError:
        return None
    return angle if math.isfinite(angle) else None


def camera_view_fields(
    position: GPSCoordinate,
    flight_heading_deg: float,
    fov_h: float,
    fov_v: float,
    gimbal_yaw_deg: Optional[float] = None,
    dji_gimbal_pitch_deg: Optional[float] = None,
) -> dict:
    """
    Build the view-direction fields for one capture.

    gimbal_yaw_deg / dji_gimbal_pitch_deg come straight from the file (DJI
    convention: pitch −90 = straight down). When the pitch is missing the
    camera is assumed to point straight down and the angles are "derived".
    """
    has_gimbal = dji_gimbal_pitch_deg is not None
    yaw = gimbal_yaw_deg if gimbal_yaw_deg is not None else flight_heading_deg
    yaw = yaw % 360.0
    pitch = dji_pitch_to_calculator(dji_gimbal_pitch_deg) if has_gimbal else 0.0

    look_at = look_at_point(position, yaw, pitch, max_range_m=MAX_VIEW_RANGE_M)

    tilted = abs(pitch) > NEAR_NADIR_TOLERANCE_DEG
    camera = CameraConfig(
        fov_h=fov_h,
        fov_v=fov_v,
        gimbal_mode=GimbalMode.OBLIQUE if tilted else GimbalMode.NADIR,
        gimbal_pitch=pitch if tilted else 0.0,
    )
    try:
        view = FootprintCalculator(
            DroneTelemetry(position=position, heading=yaw, camera=camera),
            max_range_m=MAX_VIEW_RANGE_M,
        ).compute()
        view_corners = [{"lat": c.lat, "lon": c.lon} for c in view.corners]
        view_truncated = view.truncated
    except ValueError:
        # Camera aimed entirely above the horizon — nothing on the ground to draw.
        view_corners = None
        view_truncated = False

    return {
        "camera_yaw":     round(yaw, 1),
        "camera_pitch":   round(pitch, 1),
        "look_at":        {"lat": look_at.lat, "lon": look_at.lon} if look_at else None,
        "view_corners":   view_corners,
        "view_truncated": view_truncated,
        "angles_source":  "gimbal" if has_gimbal else "derived",
    }
