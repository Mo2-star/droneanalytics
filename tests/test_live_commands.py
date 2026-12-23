import threading
import unittest
from unittest.mock import patch

from backend.services import live_commands as lc
from backend.services.live_commands import CommandError, Waypoint
from tests.fake_drone import FakeDrone

WPS = [Waypoint(32.0860, 34.7820, 40.0), Waypoint(32.0865, 34.7825, 40.0), Waypoint(32.0870, 34.7830, 45.0)]


def commands(drone):
    return [entry for entry in drone.sent if entry[0] == "command"]


class TestBuildItems(unittest.TestCase):
    def test_layout_without_speed(self):
        items = lc.build_mission_items(WPS, (32.0853, 34.7818), None)
        self.assertEqual([i["command"] for i in items], [16, 22, 16, 16, 16, 20])
        self.assertEqual([i["seq"] for i in items], list(range(6)))
        home, takeoff, first, _, last, rtl = items
        self.assertEqual(home["frame"], lc.FRAME_GLOBAL)
        self.assertEqual((home["x"], home["y"]), (320853000, 347818000))
        self.assertEqual(takeoff["z"], 40.0)                       # first waypoint's altitude
        self.assertEqual((first["x"], first["y"], first["z"]), (320860000, 347820000, 40.0))
        self.assertEqual(last["z"], 45.0)
        self.assertEqual(first["frame"], lc.FRAME_GLOBAL_RELATIVE_ALT_INT)
        self.assertEqual(rtl["command"], lc.CMD_NAV_RETURN_TO_LAUNCH)

    def test_speed_item_comes_before_the_waypoints(self):
        items = lc.build_mission_items(WPS, (0, 0), 7.5)
        self.assertEqual([i["command"] for i in items][:4], [16, 22, 178, 16])
        self.assertEqual((items[2]["p1"], items[2]["p2"]), (1.0, 7.5))


class TestValidation(unittest.TestCase):
    def test_rejects_bad_missions(self):
        for waypoints, speed in (([], None), ([Waypoint(95, 0, 30)], None), ([Waypoint(0, 0, 1)], None),
                                 ([Waypoint(0, 0, 900)], None), (WPS, 99.0), (WPS, 0.0),
                                 ([Waypoint(0, 0, 30)] * (lc.MAX_MISSION_WAYPOINTS + 1), None)):
            with self.assertRaises(CommandError, msg=(waypoints[:1], speed)):
                lc.validate_waypoints(waypoints, speed)
        lc.validate_waypoints(WPS, 5.0)

    def test_drone_must_be_ready(self):
        cases = {
            "not connected": dict(connected=False),
            "stale telemetry": dict(updated_at=1.0),
            "no telemetry": dict(updated_at=None),
            "px4": dict(autopilot=12),
            "plane": dict(vehicle_type=1),
            "no mode yet": dict(mode=None),
        }
        for name, override in cases.items():
            with self.assertRaises(CommandError, msg=name):
                lc.require_ready(FakeDrone(**override).snapshot())
        lc.require_ready(FakeDrone().snapshot())


class TestUpload(unittest.TestCase):
    def test_uploads_every_item_in_the_requested_order(self):
        drone = FakeDrone()
        count = lc.upload_mission(drone, WPS, 6.0)
        self.assertEqual(count, 7)                                  # home, takeoff, speed, 3 waypoints, rtl
        self.assertEqual(drone.sent[0], ("count", 7))
        self.assertEqual([i["seq"] for i in drone.items], list(range(7)))
        self.assertEqual(drone.items[-1]["command"], lc.CMD_NAV_RETURN_TO_LAUNCH)
        self.assertEqual(commands(drone), [])                       # uploading never arms or changes mode
        self.assertFalse(drone.state.armed)

    def test_does_not_upload_while_armed(self):
        drone = FakeDrone(armed=True)
        with self.assertRaisesRegex(CommandError, "armed"):
            lc.upload_mission(drone, WPS)
        self.assertEqual(drone.sent, [])

    def test_no_gps_position_no_upload(self):
        with self.assertRaisesRegex(CommandError, "GPS"):
            lc.upload_mission(FakeDrone(lat=None), WPS)

    def test_drone_rejecting_the_mission_is_reported(self):
        drone = FakeDrone()
        drone.mission_ack = 13
        with self.assertRaisesRegex(CommandError, "rejected.*13"):
            lc.upload_mission(drone, WPS)

    def test_silent_drone_times_out(self):
        drone = FakeDrone()
        drone.silent_upload = True
        with patch.object(lc, "UPLOAD_TIMEOUT_S", 0.3):
            with self.assertRaisesRegex(CommandError, "timed out"):
                lc.upload_mission(drone, WPS)

    def test_request_for_a_missing_item_is_an_error(self):
        drone = FakeDrone()
        original = drone.mission_count_send

        def bad_count(*args, **kwargs):
            original(*args, **kwargs)
            drone._deliver(__import__("tests.fake_drone", fromlist=["message"]).message("MISSION_REQUEST_INT", seq=99))
        drone.mission_count_send = bad_count
        with self.assertRaisesRegex(CommandError, "item 99"):
            lc.upload_mission(drone, WPS)


class TestStartAndReturnHome(unittest.TestCase):
    def test_start_switches_to_guided_arms_then_flies_auto_in_that_order(self):
        drone = FakeDrone()
        lc.start_mission(drone)
        self.assertEqual(drone.sent, [
            ("command", 176, 1, 4),        # mode GUIDED
            ("command", 400, 1.0, 0.0),    # arm
            ("current", 1),                # first real mission item
            ("command", 176, 1, 3),        # mode AUTO
            ("command", 300, 0.0, 0.0),    # MISSION_START: without it AUTO does not take off
        ])
        self.assertEqual((drone.state.mode, drone.state.armed), ("AUTO", True))

    def test_start_on_an_armed_drone_does_not_rearm(self):
        drone = FakeDrone(armed=True, mode="LOITER")
        lc.start_mission(drone)
        self.assertEqual([c[1] for c in commands(drone)], [176, 300])
        self.assertEqual(drone.state.mode, "AUTO")

    def test_refused_arming_reports_the_reason_and_never_reaches_auto(self):
        drone = FakeDrone()
        drone.refuse[400] = (4, ["PreArm: GPS: waiting for home", "PreArm: Compass not calibrated"])
        with self.assertRaises(CommandError) as ctx:
            lc.start_mission(drone)
        self.assertIn("refused to arm", str(ctx.exception))
        self.assertIn("Compass not calibrated", str(ctx.exception))
        self.assertNotIn(("command", 176, 1, 3), drone.sent)
        self.assertEqual(drone.state.mode, "GUIDED")

    def test_a_refused_mission_start_is_reported(self):
        drone = FakeDrone()
        drone.refuse[300] = (4, ["Mission: no valid mission"])
        with self.assertRaisesRegex(CommandError, "start the mission.*no valid mission"):
            lc.start_mission(drone)

    def test_silent_drone_times_out(self):
        drone = FakeDrone()
        drone.silent_commands.add(176)
        with patch.object(lc, "ACK_TIMEOUT_S", 0.3):
            with self.assertRaisesRegex(CommandError, "did not answer"):
                lc.start_mission(drone)

    def test_a_lying_drone_that_does_not_change_mode_is_caught(self):
        drone = FakeDrone()
        drone.command_long_send = lambda *a: drone._deliver(__import__("tests.fake_drone", fromlist=["message"]).message("COMMAND_ACK", command=176, result=0))
        with patch.object(lc, "STATE_TIMEOUT_S", 0.3):
            with self.assertRaisesRegex(CommandError, "did not switch"):
                lc.start_mission(drone)

    def test_return_home_sets_rtl(self):
        drone = FakeDrone(armed=True, mode="AUTO", alt_agl_m=40.0)
        lc.return_home(drone)
        self.assertEqual(drone.sent, [("command", 176, 1, 6)])
        self.assertEqual(drone.state.mode, "RTL")

    def test_return_home_works_with_stale_telemetry(self):
        drone = FakeDrone(updated_at=1.0, mode="AUTO")
        lc.return_home(drone)
        self.assertEqual(drone.state.mode, "RTL")

    def test_return_home_needs_a_link_and_an_ardupilot_copter(self):
        with self.assertRaises(CommandError):
            lc.return_home(FakeDrone(connected=False))
        with self.assertRaises(CommandError):
            lc.return_home(FakeDrone(autopilot=12))

    def test_return_home_during_a_start_stops_the_start(self):
        drone = FakeDrone()
        done = {}

        def after_arm(entry):                    # the user presses "return home" right after arming
            if entry[:2] == ("command", 400) and "rtl" not in done:
                done["rtl"] = True
                lc.return_home(drone)
        drone.on_send = after_arm
        with self.assertRaisesRegex(CommandError, "return-home was requested"):
            lc.start_mission(drone)
        self.assertEqual(drone.state.mode, "RTL")                   # it never went to AUTO
        self.assertNotIn(("command", 176, 1, 3), drone.sent)


if __name__ == "__main__":
    unittest.main()
