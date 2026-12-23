"""Offline map and storage smoke tests; no network calls required."""
from io import BytesIO
import sqlite3

from PIL import Image
from fastapi.testclient import TestClient

from backend.main import app
from backend.routers import maps


def test_local_tile_and_absence_of_online_fallback(tmp_path, monkeypatch):
    monkeypatch.setattr(maps, "MAPS_DIR", tmp_path)
    data = BytesIO()
    Image.new("RGB", (256, 256), "#eeeeee").save(data, format="PNG")
    with sqlite3.connect(tmp_path / "demo.mbtiles") as db:
        db.execute("CREATE TABLE tiles (zoom_level INTEGER, tile_column INTEGER, tile_row INTEGER, tile_data BLOB)")
        db.execute("INSERT INTO tiles VALUES (2,1,2,?)", (data.getvalue(),))
    client = TestClient(app)
    assert client.get("/maps").json()["maps"]["demo"]
    r = client.get("/tiles/demo/2/1/1")
    assert r.status_code == 200 and r.content == data.getvalue()
    assert client.get("/tiles/demo/2/1/2").status_code == 404
    assert client.get("/tiles/light/2/1/1").status_code == 404
    assert client.get("/tiles/demo/2/4/1").status_code == 404


def test_persistent_telemetry_snapshot(tmp_path, monkeypatch):
    from backend.services import offline_persistence as store
    from backend.state import _missions
    monkeypatch.setenv("DRONE_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(store, "DATA_DIR", tmp_path)
    original = dict(_missions)
    try:
        _missions.clear()
        _missions["test"] = [{"_file_id": "local", "Latitude": "32.0", "Longitude": "34.8"}]
        store.save_snapshot()
        _missions.clear()
        store.restore_snapshot()
        assert _missions["test"][0]["Latitude"] == "32.0"
    finally:
        _missions.clear()
        _missions.update(original)
