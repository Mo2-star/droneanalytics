import logging
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import api as api_module
from backend.routers import live
from backend.services import live_commands as lc
from tests.fake_drone import FakeDrone

LOCAL = ("127.0.0.1", 50000)
MISSION = {"waypoints": [{"lat": 32.086, "lon": 34.782, "alt": 40}, {"lat": 32.0865, "lon": 34.7825, "alt": 40}],
           "speed_m_s": 6}


class Base(unittest.TestCase):
    def setUp(self):
        self.drone = FakeDrone()
        self.client = TestClient(api_module.app, client=LOCAL)
        self._patches = [
            patch.object(live, "_telemetry", self.drone),
            patch.object(live, "_file_logger", logging.getLogger("live.commands.tests")),  # no log file in tests
        ]
        for p in self._patches:
            p.start()
        live._uploaded = None
        live._command_history.clear()

    def tearDown(self):
        for p in self._patches:
            p.stop()
        live._uploaded = None
        if live._command_lock.locked():
            live._command_lock.release()

    def upload(self, **over):
        return self.client.post("/live/mission/upload", json={**MISSION, **over})

    def log(self):
        return self.client.get("/live/commands").json()["commands"]


class TestUpload(Base):
    def test_upload_returns_a_token_and_does_not_move_the_drone(self):
        r = self.upload()
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual((body["waypoints"], body["altitude_m"], body["speed_m_s"], body["returns_home"]), (2, 40, 6, True))
        self.assertTrue(body["token"])
        self.assertFalse(any(e[0] == "command" for e in self.drone.sent))
        self.assertEqual(self.client.get("/live/status").json()["uploaded"], {"waypoints": 2, "altitude_m": 40, "speed_m_s": 6})
        self.assertNotIn("token", str(self.client.get("/live/status").json()))

    def test_invalid_missions_are_rejected_before_anything_is_sent(self):
        bad = [
            {"waypoints": []},
            {"waypoints": [{"lat": 95, "lon": 0, "alt": 30}]},
            {"waypoints": [{"lat": 0, "lon": 200, "alt": 30}]},
            {"waypoints": [{"lat": 0, "lon": 0, "alt": 1}]},
            {"waypoints": [{"lat": 0, "lon": 0, "alt": 5000}]},
            {"waypoints": MISSION["waypoints"], "speed_m_s": 99},
            {"waypoints": [{"lat": 0, "lon": 0, "alt": 30}] * 501},
            {"waypoints": [{"lat": "x", "lon": 0, "alt": 30}]},
        ]
        for body in bad:
            self.assertEqual(self.client.post("/live/mission/upload", json=body).status_code, 422, str(body)[:60])
        self.assertEqual(self.drone.sent, [])

    def test_refused_while_armed_and_logged(self):
        self.drone.state.armed = True
        r = self.upload()
        self.assertEqual(r.status_code, 409)
        self.assertIn("armed", r.json()["detail"])
        self.assertIsNone(live._uploaded)
        self.assertEqual([(e["action"], e["outcome"]) for e in self.log()], [("upload_mission", "refused")])

    def test_second_command_while_one_runs_is_refused(self):
        live._command_lock.acquire()
        r = self.upload()
        self.assertEqual(r.status_code, 409)
        self.assertIn("in progress", r.json()["detail"])


class TestStart(Base):
    def start(self, token, confirm=True):
        return self.client.post("/live/mission/start", json={"token": token, "confirm": confirm})

    def test_full_flow_uploads_then_starts_only_with_token_and_confirmation(self):
        token = self.upload().json()["token"]
        self.assertEqual(self.start(token, confirm=False).status_code, 409)
        self.assertEqual(self.start("wrong").status_code, 409)
        self.assertNotIn(("command", 400, 1.0, 0.0), self.drone.sent)        # nothing flew yet
        r = self.start(token)
        self.assertEqual(r.status_code, 200)
        self.assertEqual((self.drone.state.mode, self.drone.state.armed), ("AUTO", True))
        self.assertEqual([(e["action"], e["outcome"]) for e in self.log()],
                         [("upload_mission", "ok"), ("start_mission", "refused"), ("start_mission", "refused"),
                          ("start_mission", "ok")])

    def test_start_without_an_upload_is_refused(self):
        r = self.start("anything")
        self.assertEqual(r.status_code, 409)
        self.assertIn("No matching uploaded mission", r.json()["detail"])
        self.assertEqual(self.drone.sent, [])

    def test_a_token_does_not_survive_a_disconnect(self):
        token = self.upload().json()["token"]
        self.client.post("/live/disconnect")
        self.drone.state.connected = True
        self.assertEqual(self.start(token).status_code, 409)
        self.assertNotIn(("command", 400, 1.0, 0.0), self.drone.sent)

    def test_a_token_from_another_connection_is_refused(self):
        token = self.upload().json()["token"]
        self.drone.state.address = "tcp:10.0.0.7:5760"
        r = self.start(token)
        self.assertEqual(r.status_code, 409)
        self.assertIn("different connection", r.json()["detail"])

    def test_arming_refusal_is_reported_with_the_reason(self):
        token = self.upload().json()["token"]
        self.drone.refuse[400] = (4, ["PreArm: GPS: waiting for home"])
        r = self.start(token)
        self.assertEqual(r.status_code, 409)
        self.assertIn("waiting for home", r.json()["detail"])
        self.assertEqual(self.log()[-1]["outcome"], "refused")


class TestReturnHome(Base):
    def test_return_home_sets_rtl_and_is_logged(self):
        self.drone.state.mode, self.drone.state.armed = "AUTO", True
        r = self.client.post("/live/return-home")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.drone.state.mode, "RTL")
        self.assertEqual([(e["action"], e["outcome"]) for e in self.log()], [("return_home", "ok")])

    def test_return_home_is_never_blocked_by_a_running_command(self):
        live._command_lock.acquire()                      # e.g. a mission start is in progress
        r = self.client.post("/live/return-home")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.drone.state.mode, "RTL")

    def test_without_a_connection_it_says_so(self):
        self.drone.state.connected = False
        r = self.client.post("/live/return-home")
        self.assertEqual(r.status_code, 409)
        self.assertIn("Not connected", r.json()["detail"])


class TestProgress(Base):
    """What the user sees about a running mission, from the drone's own reports."""

    def started(self, speed=6):
        token = self.upload(speed_m_s=speed).json()["token"]
        self.assertEqual(self.client.post("/live/mission/start", json={"token": token, "confirm": True}).status_code, 200)

    def progress(self):
        return self.client.get("/live/status").json()["progress"]

    def at(self, seq, **state):
        self.drone.state.mission_seq = seq
        for key, value in state.items():
            setattr(self.drone.state, key, value)
        return self.progress()

    def test_nothing_is_reported_before_a_mission_is_started(self):
        self.assertIsNone(self.progress())
        self.upload()
        self.assertIsNone(self.progress())                         # sent, not started

    def test_phases_of_a_mission_with_a_speed_item(self):
        self.started(speed=6)                                      # items: home, takeoff, speed, wp1, wp2, rtl
        self.assertEqual(self.at(1)["phase"], "takeoff")
        self.assertEqual(self.at(2)["phase"], "takeoff")
        self.assertEqual(self.at(3), {"phase": "survey", "waypoint": 1, "waypoints": 2})
        self.assertEqual(self.at(4), {"phase": "survey", "waypoint": 2, "waypoints": 2})
        self.assertEqual(self.at(5), {"phase": "returning", "waypoint": 2, "waypoints": 2})

    def test_phases_of_a_mission_without_a_speed_item(self):
        self.started(speed=None)                                   # items: home, takeoff, wp1, wp2, rtl
        self.assertEqual(self.at(1)["phase"], "takeoff")
        self.assertEqual(self.at(2), {"phase": "survey", "waypoint": 1, "waypoints": 2})
        self.assertEqual(self.at(4)["phase"], "returning")

    def test_complete_when_the_autopilot_says_so(self):
        self.started()
        self.assertEqual(self.at(0, mission_state=5), {"phase": "complete", "waypoint": 2, "waypoints": 2})

    def test_leaving_auto_is_an_interruption_and_landing_ends_the_flight(self):
        self.started()
        self.at(3)
        self.assertEqual(self.at(3, mode="RTL"), {"phase": "interrupted", "waypoint": 0, "waypoints": 2, "mode": "RTL"})
        self.assertEqual(self.at(0, armed=False)["phase"], "ended")

    def test_a_flight_that_never_got_off_the_ground_is_reported_as_ended(self):
        self.started()
        self.drone.state.armed = False                             # the drone disarmed itself
        self.assertEqual(self.progress()["phase"], "ended")

    def test_unknown_position_in_the_mission_reports_nothing(self):
        self.started()
        self.assertIsNone(self.at(None))

    def test_a_new_upload_or_a_disconnect_clears_it(self):
        self.started()
        self.assertIsNotNone(self.at(3))
        self.drone.state.armed = False
        self.upload()
        self.assertIsNone(self.progress())
        self.started()
        self.assertIsNotNone(self.at(3))
        self.client.post("/live/disconnect")
        self.drone.state.connected = True
        self.assertIsNone(self.progress())


class TestProtection(Base):
    def test_commands_refuse_remote_clients_and_foreign_sites(self):
        remote = TestClient(api_module.app, client=("10.0.0.5", 4000))
        evil = {"Origin": "https://evil.example"}
        token = self.upload().json()["token"]
        self.drone.sent.clear()
        attempts = [
            ("/live/mission/upload", MISSION), ("/live/mission/start", {"token": token, "confirm": True}),
            ("/live/return-home", None),
        ]
        for path, body in attempts:
            self.assertEqual(remote.post(path, json=body).status_code, 403, path)
            self.assertEqual(self.client.post(path, json=body, headers=evil).status_code, 403, path)
        self.assertEqual(remote.get("/live/commands").status_code, 403)
        self.assertEqual(self.drone.sent, [])


class TestCommandLogFile(unittest.TestCase):
    def test_commands_are_written_to_the_log_file(self):
        with tempfile.TemporaryDirectory() as folder:
            logger = logging.getLogger("live.commands")
            for handler in list(logger.handlers):
                logger.removeHandler(handler)
            try:
                with patch.object(live, "LIVE_LOG_DIR", Path(folder)), patch.object(live, "_file_logger", None):
                    live._record_command("return_home", "ok", "", waypoints=None)
                    for handler in logger.handlers:
                        handler.flush()
                    text = (Path(folder) / "commands.log").read_text(encoding="utf-8")
                self.assertIn("return_home | ok", text)
            finally:
                for handler in list(logger.handlers):
                    handler.close()
                    logger.removeHandler(handler)


if __name__ == "__main__":
    unittest.main()
