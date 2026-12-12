"""Record live telemetry as a mission in the in-memory telemetry store.

The recorder turns the drone's latest state into one telemetry row per sample
interval and appends it to ``_missions[mission_id]``. Because the rows look
like CSV rows, the existing footprint and heatmap code works on a live mission
with no changes, and it shows up in ``/missions`` like any other.

Each mission keeps only the newest ``LIVE_MAX_ROWS`` rows, and only the newest
``LIVE_MAX_MISSIONS`` live missions are kept at all. Nothing is written to disk.
"""
from __future__ import annotations

import time
from typing import Optional

from backend.config import LIVE_MAX_MISSIONS, LIVE_MAX_ROWS, LIVE_SAMPLE_INTERVAL_S
from backend.services.live_mavlink import LiveState, state_to_row
from backend.state import _missions


class LiveMissionRecorder:
    def __init__(self, store: Optional[dict] = None) -> None:
        self._store = _missions if store is None else store
        self._mission_id: Optional[str] = None
        self._drone_id = "LIVE"
        self._last_sample: Optional[float] = None
        self._live_ids: list[str] = []

    @property
    def mission_id(self) -> Optional[str]:
        return self._mission_id

    def start(self, drone_id: str = "LIVE") -> str:
        """Begin a new live mission and return its id. Older ones may be evicted."""
        base = "LIVE_" + time.strftime("%Y%m%d_%H%M%S", time.gmtime())
        mission_id, n = base, 1
        while mission_id in self._store:
            n += 1
            mission_id = f"{base}_{n}"
        self._store[mission_id] = []
        self._live_ids.append(mission_id)
        while len(self._live_ids) > LIVE_MAX_MISSIONS:
            self._store.pop(self._live_ids.pop(0), None)
        self._mission_id = mission_id
        self._drone_id = drone_id
        self._last_sample = None
        return mission_id

    def stop(self) -> None:
        """Stop recording. The mission and its rows stay available."""
        self._mission_id = None

    def on_state(self, state: LiveState) -> None:
        """Listener for ``LiveTelemetry``: store a row if one is due."""
        mission_id = self._mission_id
        if mission_id is None or state.updated_at is None:
            return
        rows = self._store.get(mission_id)
        if rows is None:  # the mission was removed elsewhere
            self._mission_id = None
            return
        if self._last_sample is not None and state.updated_at - self._last_sample < LIVE_SAMPLE_INTERVAL_S:
            return
        row = state_to_row(state, mission_id, self._drone_id)
        if row is None:
            return
        self._last_sample = state.updated_at
        # Replace the list instead of mutating it, so a request that is
        # iterating the old list on another thread is never disturbed.
        self._store[mission_id] = [*rows[-(LIVE_MAX_ROWS - 1):], row]
