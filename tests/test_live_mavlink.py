import unittest
from types import SimpleNamespace

from backend.services.live_mavlink import LiveState, apply_message, state_to_row, validate_address


def msg(kind, **fields):
    return SimpleNamespace(get_type=lambda: kind, **fields)


class TestValidateAddress(unittest.TestCase):
    def test_accepts_network_addresses(self):
        self.assertEqual(validate_address("tcp:127.0.0.1:5760"), "tcp:127.0.0.1:5760")
        self.assertEqual(validate_address("  UDPIN:0.0.0.0:14550 "), "udpin:0.0.0.0:14550")
        self.assertEqual(validate_address("udp:drone.local:14550"), "udp:drone.local:14550")

    def test_rejects_non_network_schemes(self):
        for bad in ("/dev/ttyUSB0", "/dev/ttyUSB0,57600", "file:log.tlog", "serial:/dev/x:57600", "COM3"):
            with self.assertRaises(ValueError, msg=bad):
                validate_address(bad)

    def test_rejects_bad_host_or_port(self):
        for bad in ("tcp:5760", "tcp::5760", "tcp:host:", "tcp:host:abc", "tcp:host:0", "tcp:host:70000", ""):
            with self.assertRaises(ValueError, msg=bad):
                validate_address(bad)

    def test_rejects_non_string(self):
        with self.assertRaises(ValueError):
            validate_address(None)


class TestApplyMessage(unittest.TestCase):
    def test_position_message(self):
        s = LiveState()
        changed = apply_message(s, msg(
            "GLOBAL_POSITION_INT", lat=320853000, lon=347817998,
            alt=5080, relative_alt=12500, hdg=35868,
        ))
        self.assertTrue(changed)
        self.assertAlmostEqual(s.lat, 32.0853)
        self.assertAlmostEqual(s.lon, 34.7817998)
        self.assertAlmostEqual(s.alt_msl_m, 5.08)
        self.assertAlmostEqual(s.alt_agl_m, 12.5)
        self.assertAlmostEqual(s.heading_deg, 358.68)
        self.assertIsNotNone(s.updated_at)

    def test_invalid_markers_do_not_overwrite(self):
        s = LiveState(lat=1.0, lon=2.0, heading_deg=90.0)
        apply_message(s, msg(
            "GLOBAL_POSITION_INT", lat=0x7FFFFFFF, lon=0x7FFFFFFF,
            alt=0x7FFFFFFF, relative_alt=0x7FFFFFFF, hdg=65535,
        ))
        self.assertEqual((s.lat, s.lon, s.heading_deg), (1.0, 2.0, 90.0))

    def test_no_fix_zero_position_is_ignored(self):
        s = LiveState(lat=1.0, lon=2.0)
        apply_message(s, msg("GLOBAL_POSITION_INT", lat=0, lon=0, alt=0, relative_alt=0, hdg=0))
        self.assertEqual((s.lat, s.lon), (1.0, 2.0))

    def test_attitude_in_degrees(self):
        s = LiveState()
        apply_message(s, msg("ATTITUDE", roll=0.0, pitch=-0.5 * 3.141592653589793 / 2, yaw=-3.141592653589793 / 2))
        self.assertAlmostEqual(s.pitch_deg, -45.0)
        self.assertAlmostEqual(s.yaw_deg, 270.0)

    def test_speed_and_battery(self):
        s = LiveState()
        apply_message(s, msg("VFR_HUD", groundspeed=7.5))
        apply_message(s, msg("SYS_STATUS", battery_remaining=83))
        self.assertEqual(s.groundspeed_m_s, 7.5)
        self.assertEqual(s.battery_pct, 83.0)

    def test_unknown_battery_is_none(self):
        s = LiveState(battery_pct=50.0)
        apply_message(s, msg("SYS_STATUS", battery_remaining=-1))
        self.assertIsNone(s.battery_pct)

    def test_mission_progress_message(self):
        s = LiveState()
        apply_message(s, msg("MISSION_CURRENT", seq=7, total=15, mission_state=3))
        self.assertEqual((s.mission_seq, s.mission_state), (7, 3))

    def test_older_autopilot_without_mission_state(self):
        s = LiveState()
        apply_message(s, msg("MISSION_CURRENT", seq=2))
        self.assertEqual((s.mission_seq, s.mission_state), (2, None))

    def test_unrelated_message_changes_nothing(self):
        s = LiveState()
        self.assertFalse(apply_message(s, msg("RAW_IMU")))
        self.assertIsNone(s.updated_at)


def flying_state(**over):
    base = dict(lat=32.0853, lon=34.7818, alt_agl_m=60.0, heading_deg=90.0,
                groundspeed_m_s=8.0, battery_pct=71.0, updated_at=1796553187.0)
    base.update(over)
    return LiveState(**base)


class TestStateToRow(unittest.TestCase):
    def test_row_has_csv_columns(self):
        row = state_to_row(flying_state(), "LIVE_1", "DRN_9")
        self.assertEqual(row["Mission_ID"], "LIVE_1")
        self.assertEqual(row["Drone_ID"], "DRN_9")
        self.assertEqual(row["Latitude"], 32.0853)
        self.assertEqual(row["Longitude"], 34.7818)
        self.assertEqual(row["Altitude_m"], 60.0)
        self.assertEqual(row["Heading"], 90.0)
        self.assertEqual(row["Battery_pct"], 71.0)
        self.assertEqual(row["Signal_pct"], "")
        self.assertEqual(row["Timestamp"], "2026-12-06 10:33:07")

    def test_row_produces_a_footprint(self):
        from backend.services.telemetry import _row_to_footprint
        fp = _row_to_footprint(state_to_row(flying_state(), "LIVE_1"))
        self.assertIsNotNone(fp)
        self.assertEqual(len(fp["corners"]), 4)
        self.assertEqual(fp["altitude_m"], 60.0)
        self.assertEqual(fp["battery_pct"], 71.0)

    def test_on_the_ground_gives_no_row(self):
        self.assertIsNone(state_to_row(flying_state(alt_agl_m=0.0), "M"))
        self.assertIsNone(state_to_row(flying_state(alt_agl_m=1.9), "M"))
        self.assertIsNotNone(state_to_row(flying_state(alt_agl_m=2.0), "M"))

    def test_no_fix_gives_no_row(self):
        self.assertIsNone(state_to_row(LiveState(), "M"))
        self.assertIsNone(state_to_row(flying_state(lat=None), "M"))
        self.assertIsNone(state_to_row(flying_state(alt_agl_m=None), "M"))

    def test_heading_falls_back_to_yaw(self):
        row = state_to_row(flying_state(heading_deg=None, yaw_deg=45.0), "M")
        self.assertEqual(row["Heading"], 45.0)
        self.assertIsNone(state_to_row(flying_state(heading_deg=None), "M"))

    def test_missing_optional_values_are_empty(self):
        row = state_to_row(flying_state(battery_pct=None, groundspeed_m_s=None), "M")
        self.assertEqual((row["Battery_pct"], row["Speed_m_s"]), ("", ""))


if __name__ == "__main__":
    unittest.main()
