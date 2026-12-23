import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

import api as api_module
from backend.routers import live
from backend.services.live_mavlink import LiveState

LOCAL = ("127.0.0.1", 50000)


def flying(**over):
    base = dict(connected=True, address="tcp:127.0.0.1:5760", lat=32.0853, lon=34.7818,
                alt_agl_m=40.0, heading_deg=90.0, battery_pct=80.0, updated_at=1796553187.0)
    base.update(over)
    return LiveState(**base)


class LiveRouteBase(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(api_module.app, client=LOCAL)
        self._saved = api_module._missions.copy()

    def tearDown(self):
        api_module._missions.clear()
        api_module._missions.update(self._saved)
        live._recorder.stop()


class TestConnect(LiveRouteBase):
    def test_connect_starts_mission_and_reader(self):
        with patch.object(live._telemetry, "connect") as connect, patch.object(live._telemetry, "disconnect"):
            r = self.client.post("/live/connect", json={"address": "tcp:127.0.0.1:5760", "drone_id": "D1"})
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["address"], "tcp:127.0.0.1:5760")
        self.assertTrue(body["mission_id"].startswith("LIVE_"))
        connect.assert_called_once_with("tcp:127.0.0.1:5760")
        self.assertIn(body["mission_id"], api_module._missions)

    def test_bad_address_is_rejected_and_changes_nothing(self):
        with patch.object(live._telemetry, "connect") as connect, patch.object(live._telemetry, "disconnect") as disc:
            for bad in ("/dev/ttyUSB0", "file:x.tlog", "tcp:host", ""):
                r = self.client.post("/live/connect", json={"address": bad})
                self.assertEqual(r.status_code, 422, bad)
        connect.assert_not_called()
        disc.assert_not_called()  # the current connection survives a bad request

    def test_bad_drone_id_is_rejected(self):
        r = self.client.post("/live/connect", json={"address": "tcp:127.0.0.1:5760", "drone_id": "a b;c"})
        self.assertEqual(r.status_code, 422)

    def test_non_local_client_is_forbidden(self):
        remote = TestClient(api_module.app, client=("10.0.0.5", 4000))
        with patch.object(live._telemetry, "connect") as connect:
            r = remote.post("/live/connect", json={"address": "tcp:127.0.0.1:5760"})
        self.assertEqual(r.status_code, 403)
        connect.assert_not_called()
        self.assertEqual(remote.get("/live/status").status_code, 403)

    def test_foreign_website_origin_is_forbidden(self):
        with patch.object(live._telemetry, "connect") as connect:
            r = self.client.post("/live/connect", json={"address": "tcp:127.0.0.1:5760"},
                                 headers={"Origin": "https://evil.example"})
            ok = self.client.post("/live/connect", json={"address": "tcp:127.0.0.1:5760"},
                                  headers={"Origin": "http://localhost:5173"})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(ok.status_code, 200)
        connect.assert_called_once()

    def test_disconnect_and_status(self):
        with patch.object(live._telemetry, "disconnect") as disc:
            r = self.client.post("/live/disconnect")
        self.assertEqual(r.status_code, 200)
        disc.assert_called_once()
        self.assertFalse(r.json()["connected"])
        self.assertEqual(self.client.get("/live/status").json()["rows"], 0)


class TestStream(LiveRouteBase):
    def test_stream_sends_state_and_footprint(self):
        with patch.object(live._telemetry, "snapshot", return_value=flying()):
            with self.client.websocket_connect("/live/stream") as ws:
                msg = ws.receive_json()
        self.assertTrue(msg["connected"])
        self.assertEqual(msg["state"]["lat"], 32.0853)
        self.assertEqual(len(msg["footprint"]["corners"]), 4)
        self.assertEqual(msg["footprint"]["altitude_m"], 40.0)

    def test_no_footprint_on_the_ground(self):
        with patch.object(live._telemetry, "snapshot", return_value=flying(alt_agl_m=0.0)):
            with self.client.websocket_connect("/live/stream") as ws:
                msg = ws.receive_json()
        self.assertIsNone(msg["footprint"])
        self.assertEqual(msg["state"]["lat"], 32.0853)

    def test_stream_refuses_foreign_origin_and_remote_client(self):
        with self.assertRaises(WebSocketDisconnect):
            with self.client.websocket_connect("/live/stream", headers={"Origin": "https://evil.example"}):
                pass
        remote = TestClient(api_module.app, client=("10.0.0.5", 4000))
        with self.assertRaises(WebSocketDisconnect):
            with remote.websocket_connect("/live/stream"):
                pass


class TestExport(LiveRouteBase):
    def test_csv_export_of_a_live_mission(self):
        api_module._missions["LIVE_X"] = [
            {"Mission_ID": "LIVE_X", "Latitude": 32.0, "Longitude": 34.0, "Altitude_m": 30.0},
            {"Mission_ID": "LIVE_X", "Latitude": 32.1, "Longitude": 34.1, "Altitude_m": 31.0},
        ]
        r = self.client.get("/live/mission/LIVE_X/csv")
        self.assertEqual(r.status_code, 200)
        self.assertIn("attachment", r.headers["content-disposition"])
        lines = r.text.strip().splitlines()
        self.assertEqual(lines[0], "Mission_ID,Latitude,Longitude,Altitude_m")
        self.assertEqual(len(lines), 3)

    def test_only_live_missions_can_be_exported(self):
        api_module._missions["CSV_MISSION"] = [{"Latitude": 1}]
        self.assertEqual(self.client.get("/live/mission/CSV_MISSION/csv").status_code, 404)
        self.assertEqual(self.client.get("/live/mission/LIVE_NOPE/csv").status_code, 404)


if __name__ == "__main__":
    unittest.main()
