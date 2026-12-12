"""A stand-in for LiveTelemetry that behaves like an ArduPilot copter.

It records everything sent to it and answers the way the real autopilot does:
mission requests and acknowledgements, command acknowledgements, and flight
mode / armed changes. Tests can make it refuse, stay silent or lie.
"""
import contextlib
import queue
import time
from types import SimpleNamespace

from backend.services.live_mavlink import COPTER_MODES, LiveState

MODE_IDS = {name: number for number, name in COPTER_MODES.items()}


def message(kind, **fields):
    return SimpleNamespace(get_type=lambda: kind, **fields)


class FakeDrone:
    def __init__(self, **state):
        base = dict(connected=True, address="tcp:127.0.0.1:5760", lat=32.0853, lon=34.7818, alt_agl_m=0.0,
                    armed=False, mode="STABILIZE", autopilot=3, vehicle_type=2, updated_at=time.time())
        base.update(state)
        self.state = LiveState(**base)
        self.listeners = []
        self.sent = []                   # ("command", id, p1, p2) / ("count", n) / ("item", seq, ...) / ("current", seq)
        self.items = []
        self.count = 0
        self.refuse = {}                 # command id -> (result, [status texts])
        self.silent_commands = set()     # commands that get no ACK
        self.mission_ack = 0             # MISSION_ACK type sent at the end of an upload
        self.silent_upload = False
        self.mav = self                  # the "link" is this object
        self.target_system = 1
        self.target_component = 1
        self.on_send = None              # optional hook(sent_entry)

    # ── LiveTelemetry interface ─────────────────────────────────────────────
    def snapshot(self):
        return LiveState(**self.state.__dict__)

    def send(self, action):
        if not self.state.connected:
            from backend.services.live_mavlink import NotConnectedError
            raise NotConnectedError("Not connected to a drone.")
        return action(self)

    @contextlib.contextmanager
    def listen(self, types):
        entry = (frozenset(types), queue.Queue())
        self.listeners.append(entry)
        try:
            yield entry[1]
        finally:
            self.listeners.remove(entry)

    def disconnect(self):
        self.state.connected = False

    # ── what the drone receives ─────────────────────────────────────────────
    def _deliver(self, msg):
        for types, q in self.listeners:
            if msg.get_type() in types:
                q.put(msg)

    def _record(self, entry):
        self.sent.append(entry)
        if self.on_send:
            self.on_send(entry)

    def mission_count_send(self, sys, comp, count, mission_type=0):
        self._record(("count", count))
        self.count, self.items = count, []
        if not self.silent_upload:
            self._deliver(message("MISSION_REQUEST_INT", seq=0))

    def mission_item_int_send(self, sys, comp, seq, frame, command, current, autocontinue,
                              p1, p2, p3, p4, x, y, z, mission_type=0):
        self._record(("item", seq, command))
        self.items.append(dict(seq=seq, frame=frame, command=command, p1=p1, p2=p2, p3=p3, p4=p4, x=x, y=y, z=z))
        if seq + 1 < self.count:
            self._deliver(message("MISSION_REQUEST_INT", seq=seq + 1))
        else:
            self._deliver(message("MISSION_ACK", type=self.mission_ack))

    def mission_set_current_send(self, sys, comp, seq):
        self._record(("current", seq))

    def command_long_send(self, sys, comp, command, confirmation, p1, p2, p3, p4, p5, p6, p7):
        self._record(("command", command, p1, p2))
        if command in self.silent_commands:
            return
        if command in self.refuse:
            result, texts = self.refuse[command]
            for text in texts:
                self._deliver(message("STATUSTEXT", text=text))
            self._deliver(message("COMMAND_ACK", command=command, result=result))
            return
        if command == 176:                       # set mode
            self.state.mode = COPTER_MODES[int(p2)]
        elif command == 400:                     # arm / disarm
            self.state.armed = p1 == 1.0
        self._deliver(message("COMMAND_ACK", command=command, result=0))
