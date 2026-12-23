import pytest
from fastapi.testclient import TestClient

import api
from backend.state import _format_profiles
from drone_formats import NeedsMapping, UnknownFormat, parse_telemetry
from drone_formats.mapped_csv import guess_mapping
from drone_formats.profiles import ProfileStore

NATIVE = "Mission_ID,Latitude,Longitude,Altitude_m\nM1,32.1,34.8,50\n"
SRT = (
    "1\n00:00:00,000 --> 00:00:00,033\n<font size=\"28\">2024-05-01 10:00:00.000\n"
    "[latitude: 32.100000] [longitude: 34.800000] [rel_alt: 50.000 abs_alt: 80.000]</font>\n"
)
# Shape of an AirData UAV export (DJI flight record converted to CSV), heights in feet.
AIRDATA = (
    "time(millisecond),datetime(utc),latitude,longitude,height_above_takeoff(feet),"
    "altitude_above_seaLevel(feet),compass_heading(degrees),gimbal_heading(degrees),"
    "gimbal_pitch(degrees),battery_percent\n"
    "0,2024-05-01 10:00:00,0.0,0.0,0,100,0,0,0,100\n"
    "100,2024-05-01 10:00:00,32.1,34.8,164.042,264,90,91,-90,99\n"
    "200,2024-05-01 10:00:01,32.1001,34.8,164.042,264,92,93,-90,99\n"
)
# Litchi mission log: no heading column, metres.
LITCHI = (
    "latitude;longitude;altitude(m);speed(mps);datetime(utc)\n"
    "32,1000;34,8000;40;0;2024-05-01 10:00:00\n"
    "32,1010;34,8000;40;5;2024-05-01 10:00:01\n"
)


def test_detects_by_content_not_extension():
    missions, fmt = parse_telemetry("flight.txt", SRT)
    assert fmt == "dji_srt"
    assert missions["FLIGHT"][0]["Latitude"] == "32.1"
    _, fmt = parse_telemetry("export.dat", NATIVE)
    assert fmt == "native_csv"


def test_unknown_columns_ask_for_a_mapping_with_a_guess():
    with pytest.raises(NeedsMapping) as info:
        parse_telemetry("Airdata_flight.csv", AIRDATA)
    payload = info.value.payload
    assert payload["code"] == "needs_mapping"
    assert payload["headers"][2] == "latitude"
    assert len(payload["sample_rows"]) == 3
    suggestion = payload["suggestion"]
    assert suggestion["altitude_unit"] == "ft"
    assert suggestion["mapping"] == {
        "latitude": "latitude",
        "longitude": "longitude",
        "altitude": "height_above_takeoff(feet)",    # height above take-off beats sea level
        "timestamp": "datetime(utc)",
        "heading": "compass_heading(degrees)",
        "gimbal_yaw": "gimbal_heading(degrees)",
        "gimbal_pitch": "gimbal_pitch(degrees)",
        "battery_pct": "battery_percent",
    }


def test_a_saved_profile_reads_the_log():
    headers = AIRDATA.split("\n", 1)[0].split(",")
    profile = {"id": "p1", "name": "AirData", "headers": headers, **guess_mapping(headers)}
    missions, fmt = parse_telemetry("Airdata_flight.csv", AIRDATA, [profile])
    assert fmt == "mapped_csv"
    rows = missions["AIRDATA_FLIGHT"]
    assert len(rows) == 2                                   # the no-fix 0,0 row is skipped
    assert rows[0]["Altitude_m"] == "50.0"                  # 164.042 ft
    assert rows[0]["Heading"] == "90.0"
    assert rows[0]["Gimbal_Pitch"] == "-90"
    assert rows[0]["Battery_pct"] == "99"
    assert rows[0]["Drone_ID"] == "AirData"


def test_semicolons_decimal_commas_and_derived_heading():
    headers = LITCHI.split("\n", 1)[0].split(";")
    profile = {"id": "p2", "name": "Litchi", "headers": headers, **guess_mapping(headers)}
    rows = parse_telemetry("litchi.csv", LITCHI, [profile])[0]["LITCHI"]
    assert [r["Latitude"] for r in rows] == ["32.1", "32.101"]
    assert rows[1]["Heading"] == "0.0"                      # flew due north


def test_profile_still_applies_when_the_log_gains_columns():
    headers = LITCHI.split("\n", 1)[0].split(";")
    profile = {"id": "p2", "name": "Litchi", "headers": headers, **guess_mapping(headers)}
    wider = LITCHI.replace("datetime(utc)\n", "datetime(utc);extra\n", 1)
    assert parse_telemetry("litchi.csv", wider, [profile])[1] == "mapped_csv"


@pytest.mark.parametrize("text", ["", "foo,bar\n1,2\n", "1,2,3\n4,5,6\n", "just some notes"])
def test_unrecognised_files_are_rejected(text):
    with pytest.raises(UnknownFormat):
        parse_telemetry("notes.csv", text)


def test_profile_store_persists_and_replaces_same_columns(tmp_path):
    path = tmp_path / "profiles.json"
    store = ProfileStore(path)
    first = store.add("A", ["lat", "lon", "alt"], {"latitude": "lat", "longitude": "lon", "altitude": "alt"})
    second = store.add("B", ["lat", "lon", "alt"], {"latitude": "lat", "longitude": "lon", "altitude": "alt"}, "ft")
    reloaded = ProfileStore(path).all()
    assert [p["id"] for p in reloaded] == [second["id"]]
    assert reloaded[0]["altitude_unit"] == "ft"
    assert store.delete(second["id"]) and not store.delete(first["id"])


def test_profile_store_rejects_incomplete_mappings(tmp_path):
    store = ProfileStore(tmp_path / "p.json")
    with pytest.raises(ValueError, match="altitude"):
        store.add("A", ["lat", "lon"], {"latitude": "lat", "longitude": "lon"})
    with pytest.raises(ValueError, match="not in the file"):
        store.add("A", ["lat", "lon", "h"], {"latitude": "lat", "longitude": "lon", "altitude": "x"})


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(_format_profiles, "path", tmp_path / "format_profiles.json")
    monkeypatch.setattr(_format_profiles, "_profiles", None)
    saved = api._missions.copy()
    with TestClient(api.app) as client:
        yield client
    api._missions.clear()
    api._missions.update(saved)


def test_upload_map_once_then_upload_again(client):
    files = {"file": ("Airdata_flight.csv", AIRDATA.encode())}
    first = client.post("/upload", files=files)
    assert first.status_code == 400
    detail = first.json()["detail"]
    assert detail["code"] == "needs_mapping"
    assert "AIRDATA_FLIGHT" not in api._missions

    saved = client.post("/formats/profiles", json={
        "name": "AirData", "headers": detail["headers"], **detail["suggestion"],
    })
    assert saved.status_code == 200

    second = client.post("/upload", files=files)
    assert second.status_code == 200
    assert second.json()["files"] == [{"filename": "Airdata_flight.csv", "format": "mapped_csv", "rows": 2}]
    footprints = client.get(f"/mission/{second.json()['missions'][0]}/footprints").json()
    assert footprints["count"] == 2

    profiles = client.get("/formats/profiles").json()["profiles"]
    assert [p["name"] for p in profiles] == ["AirData"]
    assert client.delete(f"/formats/profiles/{profiles[0]['id']}").status_code == 200
    assert client.post("/upload", files=files).status_code == 400


def test_bad_profile_is_a_client_error(client):
    response = client.post("/formats/profiles", json={"headers": ["a"], "mapping": {"latitude": "a"}})
    assert response.status_code == 400


def test_formats_endpoint_lists_adapters(client):
    data = client.get("/formats").json()
    assert {f["id"] for f in data["telemetry"]} == {"native_csv", "dji_srt", "ardupilot_tlog", "ardupilot_bin", "mapped_csv"}
    assert {"id": "latitude", "required": True} in data["mapping_fields"]


def _inspect(client, name, text):
    response = client.post("/formats/inspect", files={"file": (name, text.encode() if isinstance(text, str) else text)})
    assert response.status_code == 200
    return response.json()


def test_inspect_says_new_then_saved_and_can_redefine(client):
    new = _inspect(client, "airdata.csv", AIRDATA)
    assert new["status"] == "new"
    assert new["mapping"]["suggestion"]["altitude_unit"] == "ft"
    assert "AIRDATA" not in api._missions          # inspecting never loads the file

    mapping = new["mapping"]
    first = client.post("/formats/profiles", json={
        "name": "AirData", "headers": mapping["headers"], **mapping["suggestion"]}).json()["profile"]

    again = _inspect(client, "other_flight.csv", AIRDATA)
    assert again["status"] == "saved"
    assert again["profile"]["id"] == first["id"]
    # The form is prefilled with what was saved, not with a fresh guess.
    assert again["mapping"]["suggestion"]["mapping"] == first["mapping"]

    # Redefining replaces the old profile instead of adding a second one.
    redefined = client.post("/formats/profiles", json={
        "name": "AirData v2", "headers": mapping["headers"] + ["extra"],
        "mapping": first["mapping"], "altitude_unit": "ft", "replaces": first["id"]})
    assert redefined.status_code == 200
    names = [p["name"] for p in client.get("/formats/profiles").json()["profiles"]]
    assert names == ["AirData v2"]


@pytest.mark.parametrize("name,text,label", [
    ("m.csv", NATIVE, "native_csv"),
    ("clip.txt", SRT, "dji_srt"),
])
def test_inspect_recognises_builtin_formats(client, name, text, label):
    result = _inspect(client, name, text)
    assert result["status"] == "builtin"
    assert result["format"]["id"] == label


def test_inspect_rejects_what_cannot_be_mapped(client):
    assert _inspect(client, "notes.txt", "just some text\nnothing tabular\n")["status"] == "unsupported"
