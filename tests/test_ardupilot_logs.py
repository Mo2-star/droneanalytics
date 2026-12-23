"""ArduPilot .tlog / .bin adapters, against logs of a real ArduPilot SITL flight.

tests/data/ardupilot holds one survey flown in ArduCopter SITL (V4.8.0-dev):
take-off to 40 m, four east-west legs over Tel Aviv, land.  The .tlog was
recorded by pymavlink as a ground station; the .bin is the autopilot's own
DataFlash log.  Both were cut down to the messages the adapters read, with
the packets left byte-for-byte as the simulator sent them.
"""
from datetime import datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import api
from drone_formats import UnknownFormat, parse_telemetry
from drone_formats.ardupilot import _quaternion_pitch_yaw, _yaw_in_earth_frame

DATA = Path(__file__).parent / "data" / "ardupilot"
TLOG = (DATA / "sitl_survey.tlog").read_bytes()
BIN = (DATA / "sitl_survey.bin").read_bytes()


@pytest.mark.parametrize("raw, fmt", [(TLOG, "ardupilot_tlog"), (BIN, "ardupilot_bin")])
def test_detected_by_content_whatever_the_name(raw, fmt):
    assert parse_telemetry("download.dat", raw)[1] == fmt


@pytest.mark.parametrize("raw, drone", [(TLOG, "ArduPilot Copter"), (BIN, "ArduCopter V4.8.0-dev")])
def test_the_survey_comes_out_as_flown(raw, drone):
    missions, _ = parse_telemetry("sitl_survey.log", raw)
    rows = missions["SITL_SURVEY"]
    assert len(rows) > 100
    assert {r["Drone_ID"] for r in rows} == {drone}
    lats = [float(r["Latitude"]) for r in rows]
    lons = [float(r["Longitude"]) for r in rows]
    alts = [float(r["Altitude_m"]) for r in rows]
    # home 32.0853, 34.7818; legs between +0.0002 and +0.0022 deg east, up to +0.0016 deg north
    assert min(lats) == pytest.approx(32.0853, abs=1e-4) and max(lats) == pytest.approx(32.0869, abs=1e-4)
    assert max(lons) == pytest.approx(34.7840, abs=2e-4)
    assert max(alts) == pytest.approx(40.0, abs=0.5)
    assert alts[-1] < 3                                         # landed
    battery = [float(r["Battery_pct"]) for r in rows if r["Battery_pct"]]
    assert battery[0] == 100 and battery[-1] < 60 and battery == sorted(battery, reverse=True)
    cruise = [r for r in rows if float(r["Altitude_m"]) > 39]
    assert all(-90.5 <= float(r["Gimbal_Pitch"]) <= 0 for r in cruise)
    assert all(0 <= float(r["Gimbal_Yaw"]) < 360 for r in cruise)
    east = [r for r in cruise if 80 < float(r["Heading"]) < 100]
    west = [r for r in cruise if 260 < float(r["Heading"]) < 280]
    assert east and west                                        # both directions of the lawnmower
    times = [datetime.strptime(r["Timestamp"], "%Y-%m-%d %H:%M:%S.%fZ") for r in rows]
    assert times == sorted(times)


def test_tlog_keeps_only_the_armed_flight():
    # The recording starts >10 s before arming; only the seconds between arming and lift-off remain.
    rows = parse_telemetry("f.tlog", TLOG)[0]["F"]
    on_ground = next(i for i, r in enumerate(rows) if float(r["Altitude_m"]) > 0.5)
    assert 1 <= on_ground <= 4


def _tlog(*messages) -> bytes:
    """A .tlog of MAVLink messages, the way a ground station writes it."""
    import struct
    from pymavlink.dialects.v20 import ardupilotmega as mav
    link = mav.MAVLink(None, srcSystem=1, srcComponent=1)
    return b"".join(struct.pack(">Q", 1_765_000_000_000_000 + i * 100_000) + m.pack(link)
                    for i, m in enumerate(messages))


def test_tlog_without_a_gps_fix_is_a_clear_error():
    from pymavlink.dialects.v20 import ardupilotmega as mav
    raw = _tlog(mav.MAVLink_heartbeat_message(2, 3, 0, 0, 3, 3),
                mav.MAVLink_global_position_int_message(1000, 0, 0, 10_000, 0, 0, 0, 0, 65535))
    with pytest.raises(ValueError, match="no GPS positions"):
        parse_telemetry("nofix.tlog", raw)


def test_bin_cut_before_any_fix_is_a_clear_error():
    with pytest.raises(ValueError, match="no GPS positions"):
        parse_telemetry("cut.bin", BIN[:3000])


def test_random_binary_is_not_mistaken_for_a_log():
    with pytest.raises(UnknownFormat):
        parse_telemetry("noise.bin", bytes(range(256)) * 20)


def test_gimbal_yaw_frame_follows_the_mavlink_flags():
    assert _yaw_in_earth_frame(64) is True             # YAW_IN_EARTH_FRAME
    assert _yaw_in_earth_frame(32 | 16) is False       # YAW_IN_VEHICLE_FRAME beats YAW_LOCK
    assert _yaw_in_earth_frame(16) is True             # neither: YAW_LOCK means earth frame
    assert _yaw_in_earth_frame(44) is False            # what ArduPilot's servo mount sends
    pitch, yaw = _quaternion_pitch_yaw([0.7071068, 0.0, -0.7071068, 0.0])
    assert pitch == pytest.approx(-90.0, abs=0.01)


@pytest.fixture
def client():
    saved = api._missions.copy()
    with TestClient(api.app) as client:
        yield client
    api._missions.clear()
    api._missions.update(saved)


def test_upload_tlog_and_bin_to_the_map(client):
    response = client.post("/upload", files=[("files", ("survey.tlog", TLOG)), ("files", ("survey.bin", BIN))])
    assert response.status_code == 200
    assert [f["format"] for f in response.json()["files"]] == ["ardupilot_tlog", "ardupilot_bin"]
    for mission_id in response.json()["missions"]:
        footprints = client.get(f"/mission/{mission_id}/footprints").json()
        assert footprints["count"] > 100
        assert footprints["footprints"][0]["drone_id"].startswith("Ardu")


def test_rows_on_the_ground_do_not_break_the_mosaic(client):
    # Logs start and end at ~0.01 m; those footprints used to round to zero width
    # and /mosaic divided by zero.
    response = client.post("/upload", files={"file": ("survey.tlog", TLOG)})
    mission_id = response.json()["missions"][0]
    mosaic = client.get(f"/mission/{mission_id}/mosaic")
    assert mosaic.status_code == 200
    assert mosaic.json()["gsd_m"] > 0
    first = client.get(f"/mission/{mission_id}/footprints").json()["footprints"][0]
    assert first["altitude_m"] == pytest.approx(0.01) and first["width_m"] > 0
