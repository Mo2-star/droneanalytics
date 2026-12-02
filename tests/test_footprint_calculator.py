import math
import unittest

from footprint_calculator import FootprintCalculator, dji_pitch_to_calculator, look_at_point
from models import CameraConfig,DroneTelemetry, GPSCoordinate, GimbalMode

class TestDjiPitchConversion(unittest.TestCase):
    def test_staright_down_is_zero(self):
        self.assertEqual(dji_pitch_to_calculator(-90.0),0.0)

    def test_forward_tilt(self):
        self.assertEqual(dji_pitch_to_calculator(-45.0), 45.0)
        self.assertEqual(dji_pitch_to_calculator(-60.0), 30.0)

    def test_horizon_is_ninety(self):
        self.assertEqual(dji_pitch_to_calculator(0.0), 90.0)

    def test_non_finite_raises(self):
        for bad in (math.nan, math.inf, -math.inf):
            with self.assertRaises(ValueError):
                dji_pitch_to_calculator(bad)

    def test_converted_pitch_shifts_footprint_forward(self):
        """DJI pitch −70° with heading East → footprint centre east of drone."""
        lat, lon = 32.0822, 34.7808
        tel = DroneTelemetry(
            position=GPSCoordinate(lat=lat, lon=lon, alt=100.0),
            heading=90.0,
            camera=CameraConfig(
                fov_h=70.0, fov_v=50.0,
                gimbal_mode=GimbalMode.OBLIQUE,
                gimbal_pitch=dji_pitch_to_calculator(-70.0),
            ),
        )
        fp = FootprintCalculator(tel).compute()
        avg_lon = sum(c.lon for c in fp.corners) / 4
        self.assertGreater(avg_lon, lon)


# ---------------------------------------------------------------------------
# 1.3 — look_at_point
# ---------------------------------------------------------------------------

LAT, LON = 32.0822, 34.7808
M_PER_LON = 111_320.0 * math.cos(math.radians(LAT))


class TestLookAtPoint(unittest.TestCase):

    def _pos(self, alt=100.0):
        return GPSCoordinate(lat=LAT, lon=LON, alt=alt)

    def test_straight_down_looks_at_drone(self):
        p = look_at_point(self._pos(), yaw_deg=123.0, calc_pitch_deg=0.0)
        self.assertAlmostEqual(p.lat, LAT, places=9)
        self.assertAlmostEqual(p.lon, LON, places=9)

    def test_45_deg_east_is_altitude_metres_east(self):
        """tan(45°)=1, so at 100 m altitude the camera looks 100 m east."""
        p = look_at_point(self._pos(100.0), yaw_deg=90.0, calc_pitch_deg=45.0)
        self.assertAlmostEqual((p.lon - LON) * M_PER_LON, 100.0, delta=0.5)
        self.assertAlmostEqual(p.lat, LAT, places=7)

    def test_horizon_returns_none(self):
        self.assertIsNone(look_at_point(self._pos(), yaw_deg=0.0, calc_pitch_deg=90.0))
        self.assertIsNone(look_at_point(self._pos(), yaw_deg=0.0, calc_pitch_deg=95.0))

    def test_max_range_clips_distance(self):
        """pitch 85° at 100 m would be ~1143 m away; clipped to 500 m."""
        p = look_at_point(self._pos(), yaw_deg=0.0, calc_pitch_deg=85.0, max_range_m=500.0)
        self.assertAlmostEqual((p.lat - LAT) * 111_320.0, 500.0, delta=0.5)


# ---------------------------------------------------------------------------
# 1.6 — horizon guard
# ---------------------------------------------------------------------------

def _oblique(pitch, max_range_m=None, heading=0.0, fov_v=60.0):
    tel = DroneTelemetry(
        position=GPSCoordinate(lat=LAT, lon=LON, alt=100.0),
        heading=heading,
        camera=CameraConfig(fov_h=60.0, fov_v=fov_v,
                            gimbal_mode=GimbalMode.OBLIQUE, gimbal_pitch=pitch),
    )
    return FootprintCalculator(tel, max_range_m=max_range_m).compute()


class TestHorizonGuard(unittest.TestCase):

    def test_without_max_range_still_raises(self):
        with self.assertRaises(ValueError):
            _oblique(pitch=70.0)  # 70 + 30 ≥ 90

    def test_with_max_range_clips_far_edge(self):
        fp = _oblique(pitch=70.0, max_range_m=500.0)
        self.assertTrue(fp.truncated)
        far_north_m = (fp.top_left.lat - LAT) * 111_320.0
        self.assertAlmostEqual(far_north_m, 500.0, delta=0.5)

    def test_normal_tilt_not_truncated(self):
        fp = _oblique(pitch=20.0, max_range_m=500.0)
        self.assertFalse(fp.truncated)

    def test_whole_view_above_horizon_raises(self):
        with self.assertRaises(ValueError):
            _oblique(pitch=130.0, max_range_m=500.0)  # 130 − 30 ≥ 90


# ---------------------------------------------------------------------------
# 1.3 / 1.5 — camera fields in the footprint dicts
# ---------------------------------------------------------------------------

class TestCsvFootprintCameraFields(unittest.TestCase):

    def _row(self, **extra):
        return {"Latitude": str(LAT), "Longitude": str(LON),
                "Altitude_m": "100", "Heading": "45", **extra}

    def test_no_gimbal_columns_is_derived_from_heading(self):
        from backend.services.telemetry import _row_to_footprint
        fp = _row_to_footprint(self._row())
        self.assertEqual(fp["camera_yaw"], 45.0)
        self.assertEqual(fp["camera_pitch"], 0.0)
        self.assertEqual(fp["angles_source"], "derived")
        self.assertAlmostEqual(fp["look_at"]["lat"], LAT, places=9)
        self.assertEqual(len(fp["view_corners"]), 4)
        self.assertFalse(fp["view_truncated"])

    def test_gimbal_columns_are_used(self):
        from backend.services.telemetry import _row_to_footprint
        fp = _row_to_footprint(self._row(Gimbal_Pitch="-45", Gimbal_Yaw="90"))
        self.assertEqual(fp["angles_source"], "gimbal")
        self.assertEqual(fp["camera_yaw"], 90.0)
        self.assertEqual(fp["camera_pitch"], 45.0)
        # 45° tilt at 100 m → looks ~100 m east, not north (gimbal yaw wins over heading)
        self.assertAlmostEqual((fp["look_at"]["lon"] - LON) * M_PER_LON, 100.0, delta=0.5)

    def test_tilted_view_does_not_change_nadir_corners(self):
        """`corners` feeds heatmap/mosaic and must stay a nadir rectangle."""
        from backend.services.telemetry import _row_to_footprint
        plain = _row_to_footprint(self._row())
        tilted = _row_to_footprint(self._row(Gimbal_Pitch="-45", Gimbal_Yaw="90"))
        self.assertEqual(plain["corners"], tilted["corners"])
        self.assertNotEqual(tilted["corners"], tilted["view_corners"])

    def test_empty_gimbal_columns_fall_back(self):
        from backend.services.telemetry import _row_to_footprint
        fp = _row_to_footprint(self._row(Gimbal_Pitch="", Gimbal_Yaw=""))
        self.assertEqual(fp["angles_source"], "derived")

    def test_looking_at_horizon_is_truncated(self):
        from backend.services.telemetry import _row_to_footprint
        fp = _row_to_footprint(self._row(Gimbal_Pitch="0", Gimbal_Yaw="0"))
        self.assertIsNone(fp["look_at"])
        self.assertTrue(fp["view_truncated"])


class TestImageFootprintCameraFields(unittest.TestCase):

    def _row(self, **extra):
        return {"lat": LAT, "lon": LON, "agl_m": 100.0, "heading": 10.0,
                "fov_h": 65.8, "fov_v": 46.4, "path": "/x/img.jpg", **extra}

    def test_without_xmp_is_derived(self):
        from backend.services.images import _image_row_to_footprint
        fp = _image_row_to_footprint(self._row())
        self.assertEqual(fp["angles_source"], "derived")
        self.assertEqual(fp["camera_yaw"], 10.0)

    def test_with_xmp_gimbal(self):
        from backend.services.images import _image_row_to_footprint
        fp = _image_row_to_footprint(self._row(gimbal_pitch=-90.0, gimbal_yaw=-170.0))
        self.assertEqual(fp["angles_source"], "gimbal")
        self.assertEqual(fp["camera_pitch"], 0.0)
        self.assertEqual(fp["camera_yaw"], 190.0)  # −170 normalised to 0..360


# ---------------------------------------------------------------------------
# 1.4 — DJI XMP / 1.5 — SRT gimbal parsing
# ---------------------------------------------------------------------------

class TestDjiGimbalParsing(unittest.TestCase):

    def test_xmp_attribute_form(self):
        from exif_loader import _extract_dji_gimbal
        xmp = b'<rdf:Description drone-dji:GimbalPitchDegree="-45.30" drone-dji:GimbalYawDegree="+12.5"/>'
        self.assertEqual(_extract_dji_gimbal(xmp), {"gimbal_pitch": -45.3, "gimbal_yaw": 12.5})

    def test_xmp_element_form(self):
        from exif_loader import _extract_dji_gimbal
        xmp = "<drone-dji:GimbalPitchDegree>-90.0</drone-dji:GimbalPitchDegree>"
        self.assertEqual(_extract_dji_gimbal(xmp)["gimbal_pitch"], -90.0)

    def test_missing_xmp_gives_none_not_nadir(self):
        from exif_loader import _extract_dji_gimbal
        for empty in (None, b"", "<x/>"):
            self.assertEqual(_extract_dji_gimbal(empty), {"gimbal_pitch": None, "gimbal_yaw": None})

    def test_srt_gimbal_fields(self):
        from srt_parser import parse_srt
        srt = (
            "1\n00:00:00,000 --> 00:00:00,033\n"
            "2024-01-01 10:00:00.000\n"
            "[latitude: 32.0822] [longitude: 34.7808] [rel_alt: 50.0 abs_alt: 80.0] "
            "[gb_yaw: 15.5 gb_pitch: -60.0 gb_roll: 0.0]\n"
        )
        row = parse_srt(srt)["SRT_MISSION"][0]
        self.assertEqual(row["Gimbal_Pitch"], "-60.0")
        self.assertEqual(row["Gimbal_Yaw"], "15.5")


if __name__ == "__main__":
    unittest.main()