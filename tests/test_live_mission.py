import unittest
from types import SimpleNamespace

from backend.services.live_mavlink import LiveState, LiveTelemetry
from backend.services.live_mission import LiveMissionRecorder
from backend.services import live_mission


def state(t, **over):
    base = dict(lat=32.0853, lon=34.7818, alt_agl_m=50.0, heading_deg=10.0, updated_at=t)
    base.update(over)
    return LiveState(**base)


class TestRecorder(unittest.TestCase):
    def setUp(self):
        self.store = {}
        self.rec = LiveMissionRecorder(store=self.store)

    def test_nothing_recorded_before_start(self):
        self.rec.on_state(state(100.0))
        self.assertEqual(self.store, {})

    def test_samples_once_per_interval(self):
        mid = self.rec.start("DRN_1")
        for t in (100.0, 100.25, 100.5, 100.75, 101.0, 101.25, 102.1):
            self.rec.on_state(state(t))
        self.assertEqual(len(self.store[mid]), 3)  # at 100.0, 101.0, 102.1
        self.assertEqual(self.store[mid][0]["Drone_ID"], "DRN_1")
        self.assertEqual(self.store[mid][0]["Mission_ID"], mid)

    def test_ground_and_no_fix_are_skipped(self):
        mid = self.rec.start()
        self.rec.on_state(state(100.0, alt_agl_m=0.0))
        self.rec.on_state(LiveState())
        self.assertEqual(self.store[mid], [])
        self.rec.on_state(state(101.0))  # skipped samples must not delay the next one
        self.assertEqual(len(self.store[mid]), 1)

    def test_window_keeps_newest_rows(self):
        live_mission.LIVE_MAX_ROWS = 4
        try:
            mid = self.rec.start()
            for i in range(10):
                self.rec.on_state(state(100.0 + i * 2, lat=32.0 + i / 1000))
            lats = [r["Latitude"] for r in self.store[mid]]
            self.assertEqual(len(lats), 4)
            self.assertAlmostEqual(lats[-1], 32.009)
            self.assertAlmostEqual(lats[0], 32.006)
        finally:
            live_mission.LIVE_MAX_ROWS = 5_000

    def test_old_live_missions_are_evicted(self):
        live_mission.LIVE_MAX_MISSIONS = 2
        try:
            ids = [self.rec.start() for _ in range(3)]
            self.assertEqual(len(set(ids)), 3)  # same second -> still unique ids
            self.assertNotIn(ids[0], self.store)
            self.assertIn(ids[1], self.store)
            self.assertIn(ids[2], self.store)
        finally:
            live_mission.LIVE_MAX_MISSIONS = 3

    def test_unrelated_missions_are_untouched(self):
        self.store["CSV_1"] = [{"Latitude": "1"}]
        self.rec.start()
        self.rec.start()
        self.assertIn("CSV_1", self.store)

    def test_stop_keeps_rows_and_stops_recording(self):
        mid = self.rec.start()
        self.rec.on_state(state(100.0))
        self.rec.stop()
        self.rec.on_state(state(200.0))
        self.assertEqual(len(self.store[mid]), 1)

    def test_removed_mission_stops_recording(self):
        mid = self.rec.start()
        del self.store[mid]
        self.rec.on_state(state(100.0))
        self.assertNotIn(mid, self.store)
        self.assertIsNone(self.rec.mission_id)

    def test_live_rows_work_with_footprint_code(self):
        from backend.services.telemetry import _row_to_footprint
        mid = self.rec.start()
        self.rec.on_state(state(100.0))
        fp = _row_to_footprint(self.store[mid][0])
        self.assertEqual(len(fp["corners"]), 4)


class TestListenerWiring(unittest.TestCase):
    def _link(self, messages, tel):
        class Link:
            def recv_match(self_inner, blocking=True, timeout=None):
                if messages:
                    return messages.pop(0)
                tel._stop.set()
                return None
        return Link()

    def test_listener_gets_a_copy_after_each_changing_message(self):
        seen = []
        tel = LiveTelemetry(on_state=seen.append)
        msgs = [
            SimpleNamespace(get_type=lambda: "VFR_HUD", groundspeed=3.0),
            SimpleNamespace(get_type=lambda: "RAW_IMU"),  # ignored, no callback
            SimpleNamespace(get_type=lambda: "VFR_HUD", groundspeed=4.0),
        ]
        tel._read_loop(self._link(msgs, tel), tel._stop)
        self.assertEqual([s.groundspeed_m_s for s in seen], [3.0, 4.0])

    def test_failing_listener_does_not_break_reading(self):
        def boom(_):
            raise RuntimeError("bad listener")
        tel = LiveTelemetry(on_state=boom)
        msgs = [SimpleNamespace(get_type=lambda: "VFR_HUD", groundspeed=3.0)] * 2
        tel._read_loop(self._link(msgs, tel), tel._stop)
        self.assertIn("on_state failed", tel.snapshot().error)
        self.assertEqual(tel.snapshot().groundspeed_m_s, 3.0)


if __name__ == "__main__":
    unittest.main()
