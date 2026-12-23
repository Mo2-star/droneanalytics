import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import api
from camera_catalog import CATALOG, CameraCatalog, validate_camera
from exif_loader import RICOH_GR_II_FOV_H, _camera_from_exif, load_image_dir

MAKE, MODEL, FOCAL, F35, FPX, FPU = 0x010F, 0x0110, 0x920A, 0xA405, 0xA20E, 0xA210


@pytest.fixture
def catalog(tmp_path):
    builtin = tmp_path / "cameras.json"
    builtin.write_text(json.dumps({"cameras": [
        {"id": "sony-wx220", "name": "Sony WX220", "make": "SONY", "models": ["DSC-WX220"],
         "sensor_width_mm": 6.17, "sensor_height_mm": 4.55},
        {"id": "ricoh", "name": "Ricoh GR II", "make": "RICOH", "models": ["GR II"],
         "sensor_width_mm": 23.7, "focal_length_mm": 18.3, "fov_h": 65.8, "fov_v": 46.4},
        {"id": "broken", "models": []},
    ]}))
    return CameraCatalog(builtin, tmp_path / "custom.json")


def test_builtin_table_loads_and_skips_broken_entries():
    shipped = CameraCatalog()
    assert len(shipped.builtin()) >= 10
    assert shipped.lookup("DJI", "FC6310")["name"].startswith("DJI Phantom 4 Pro")
    assert CameraCatalog(Path(__file__)).builtin() == []          # not JSON: empty, no crash


def test_lookup_ignores_case_spacing_and_checks_make(catalog):
    assert catalog.lookup("SONY", "dsc wx220\x00")["id"] == "sony-wx220"
    assert catalog.lookup("", "DSC-WX220")["id"] == "sony-wx220"   # no make in the photo: model decides
    assert catalog.lookup("Canon", "DSC-WX220") is None             # another maker's model of the same name
    assert catalog.lookup("SONY", "") is None


def test_sensor_and_photo_focal_length_give_the_fov(catalog):
    # The Sony WX220 photos in task3_data: 4.45 mm, no 35 mm-equivalent tag.
    cam = _camera_from_exif({MAKE: "SONY", MODEL: "DSC-WX220", FOCAL: 4.45}, (4896, 3672), catalog)
    assert cam["camera_source"] == "model"
    assert cam["camera_known"] is True
    assert cam["camera_name"] == "Sony WX220"
    assert cam["fov_h"] == pytest.approx(69.46, abs=0.05)
    assert cam["fov_v"] == pytest.approx(54.94, abs=0.05)
    portrait = _camera_from_exif({MAKE: "SONY", MODEL: "DSC-WX220", FOCAL: 4.45}, (3672, 4896), catalog)
    assert (portrait["fov_h"], portrait["fov_v"]) == (cam["fov_v"], cam["fov_h"])


def test_table_beats_35mm_tag_and_fixed_fov_is_kept(catalog):
    cam = _camera_from_exif({MAKE: "RICOH IMAGING", MODEL: "GR II", F35: 28}, (4928, 3264), catalog)
    assert (cam["fov_h"], cam["fov_v"], cam["camera_source"]) == (65.8, 46.4, "model")


def test_unknown_camera_uses_focal_plane_then_default(catalog):
    # 6.4 mm sensor = 4000 px / 625 px per mm
    cam = _camera_from_exif({MAKE: "ACME", MODEL: "X1", FOCAL: 4.0, FPX: 625.0, FPU: 4}, (4000, 3000), catalog)
    assert cam["camera_source"] == "focal_plane"
    assert cam["fov_h"] == pytest.approx(77.32, abs=0.05)
    unknown = _camera_from_exif({MAKE: "ACME", MODEL: "X1", FOCAL: 4.0}, (4000, 3000), catalog)
    assert unknown["camera_source"] == "default"
    assert unknown["camera_known"] is False
    assert unknown["camera_name"] == "ACME X1"
    assert unknown["fov_h"] == pytest.approx(RICOH_GR_II_FOV_H)


def test_custom_camera_is_saved_and_wins(catalog, tmp_path):
    catalog.add_custom({"make": "SONY", "models": ["DSC-WX220"], "sensor_width_mm": 7.0})
    reopened = CameraCatalog(catalog.builtin_path, tmp_path / "custom.json")
    assert reopened.lookup("SONY", "DSC-WX220")["sensor_width_mm"] == 7.0
    camera = reopened.add_custom({"make": "SONY", "models": ["DSC-WX220"], "sensor_width_mm": 6.3})
    assert len(reopened.custom()) == 1                              # same model replaced, not duplicated
    assert reopened.delete_custom(camera["id"])["models"] == ["DSC-WX220"]
    assert reopened.lookup("SONY", "DSC-WX220")["sensor_width_mm"] == 6.17


@pytest.mark.parametrize("entry, message", [
    ({"models": [], "sensor_width_mm": 6}, "model"),
    ({"models": ["X"]}, "sensor width"),
    ({"models": ["X"], "sensor_width_mm": 0.2}, "between"),
    ({"models": ["X"], "sensor_width_mm": 6, "focal_length_mm": 5000}, "Focal"),
])
def test_invalid_cameras_are_rejected(entry, message):
    with pytest.raises(ValueError, match=message):
        validate_camera(entry)


def _write_photo(path: Path, model: str):
    from PIL import Image
    exif = Image.Exif()
    exif[0x8825] = {1: "N", 2: (32.0, 5.0, 0.0), 3: "E", 4: (34.0, 47.0, 0.0), 6: 100.0}
    exif[MAKE], exif[MODEL] = "ACME", model
    exif[0x8769] = {FOCAL: 4.0}
    Image.new("RGB", (400, 300), (90, 120, 80)).save(path, "JPEG", exif=exif.tobytes())


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(CATALOG, "custom_path", tmp_path / "cameras_custom.json")
    monkeypatch.setattr(CATALOG, "_custom", None)
    photos = tmp_path / "photos"
    photos.mkdir()
    for i in range(3):
        _write_photo(photos / f"IMG_{i}.JPG", "TESTCAM-9")
    saved = dict(api._image_missions)
    api._image_missions["CAMTEST"] = load_image_dir(photos, agl_m=50.0)
    with TestClient(api.app) as client:
        yield client
    api._image_missions.clear()
    api._image_missions.update(saved)


def _camera_of(client, mission_id):
    return next(m["camera"] for m in client.get("/image_missions").json() if m["mission_id"] == mission_id)


def test_adding_a_camera_updates_loaded_missions(client):
    before = _camera_of(client, "CAMTEST")
    assert before == {**before, "known": False, "source": "default", "model": "TESTCAM-9", "name": "ACME TESTCAM-9"}
    api._image_preview_cache[("single", "CAMTEST", 1)] = b"old"

    response = client.post("/cameras", json={"make": "ACME", "model": "TESTCAM-9", "name": "Acme 9",
                                             "sensor_width_mm": 6.4, "sensor_height_mm": 4.8})
    assert response.status_code == 200
    assert response.json()["refreshed_missions"] == ["CAMTEST"]
    after = _camera_of(client, "CAMTEST")
    assert (after["known"], after["source"], after["name"]) == (True, "model", "Acme 9")
    assert after["fov_h"] == pytest.approx(77.32, abs=0.05)
    assert ("single", "CAMTEST", 1) not in api._image_preview_cache
    assert client.get("/image_mission/CAMTEST/footprints").status_code == 200

    camera = next(c for c in client.get("/cameras").json()["cameras"] if c["custom"])
    assert client.delete(f"/cameras/{camera['id']}").status_code == 200
    assert _camera_of(client, "CAMTEST")["source"] == "default"
    assert client.delete("/cameras/dji-phantom-4-pro").status_code == 404   # built-ins stay


def test_bad_camera_request_is_a_client_error(client):
    assert client.post("/cameras", json={"model": "X", "sensor_width_mm": -1}).status_code == 400
