"""Where image-mission photos are placed in the mosaic."""
import math

import pytest

from backend.services.images import _image_row_to_footprint, _mosaic_placements, _placement_footprint


def _row(name, lat=47.64, lon=16.47, heading=0.0, yaw=None, pitch=None):
    return {"path": f"/x/{name}.JPG", "lat": lat, "lon": lon, "agl_m": 50.0, "heading": heading,
            "fov_h": 63.65, "fov_v": 44.96, "gimbal_yaw": yaw, "gimbal_pitch": pitch}


def _top_edge_bearing(fp):
    """Bearing the photo's top edge faces: from the bottom edge midpoint to the top edge midpoint."""
    tl, tr, br, bl = fp.corners
    top = ((tl.lat + tr.lat) / 2, (tl.lon + tr.lon) / 2)
    bottom = ((bl.lat + br.lat) / 2, (bl.lon + br.lon) / 2)
    dn = top[0] - bottom[0]
    de = (top[1] - bottom[1]) * math.cos(math.radians(top[0]))
    return math.degrees(math.atan2(de, dn)) % 360


def test_measured_gimbal_yaw_rotates_the_photo_not_the_gps_heading():
    # First photo of a flight: GPS heading is 0 (no previous point) but the camera faced 209 deg.
    fp = _placement_footprint(_image_row_to_footprint(_row("a", heading=0.0, yaw=-150.6, pitch=-90.0)))
    assert _top_edge_bearing(fp) == pytest.approx(209.4, abs=0.5)


def test_without_gimbal_data_placement_is_unchanged():
    fp_dict = _image_row_to_footprint(_row("a", heading=120.0))
    placed = _placement_footprint(fp_dict)
    assert [(c.lat, c.lon) for c in placed.corners] == [(c["lat"], c["lon"]) for c in fp_dict["corners"]]


def test_small_tilt_moves_the_photo_forward():
    fp = _placement_footprint(_image_row_to_footprint(_row("a", yaw=0.0, pitch=-80.0)))
    centre_lat = sum(c.lat for c in fp.corners) / 4
    assert centre_lat > 47.64            # camera tilted 10 deg forward (north)


def test_photo_aimed_near_horizon_is_not_placed():
    fp_dict = _image_row_to_footprint(_row("a", yaw=0.0, pitch=-5.0))
    assert fp_dict["view_truncated"] is True
    assert _placement_footprint(fp_dict) is None


def test_steep_photos_stay_out_of_the_mosaic():
    rows = [_row("n1", yaw=0, pitch=-80), _row("n2", lat=47.6402, yaw=0, pitch=-90), _row("o1", yaw=0, pitch=-45)]
    assert [r["path"] for r, _ in _mosaic_placements(rows)] == ["/x/n1.JPG", "/x/n2.JPG"]


def test_oblique_only_mission_still_gets_a_mosaic():
    rows = [_row("o1", yaw=0, pitch=-45), _row("o2", lat=47.6402, yaw=0, pitch=-45), _row("n1", yaw=0, pitch=-90)]
    assert len(_mosaic_placements(rows)) == 3
