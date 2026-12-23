"""Offline map router smoke/integration tests, using only synthetic raster tiles."""
import io
import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from backend.routers.maps import router
from backend.services import offline_maps as maps

HEADERS = {"X-Drone-Map-Action": "1", "Content-Type": "application/octet-stream"}


def fixture(path, *, fmt="png", row=2):
    img = io.BytesIO()
    Image.new("RGB", (256, 256), (42, 100, 150)).save(img, format="PNG")
    tile = img.getvalue()
    with sqlite3.connect(path) as db:
        db.executescript("""
            CREATE TABLE metadata (name TEXT, value TEXT);
            CREATE TABLE tiles (zoom_level INTEGER, tile_column INTEGER, tile_row INTEGER, tile_data BLOB);
            CREATE UNIQUE INDEX tile_index ON tiles(zoom_level,tile_column,tile_row);
        """)
        db.executemany("INSERT INTO metadata VALUES (?,?)", [
            ("name", "Synthetic tile"), ("format", fmt),
            ("attribution", "Test only"), ("bounds", "-90,-66,0,0"),
        ])
        db.execute("INSERT INTO tiles VALUES (3,2,?,?)", (row, tile))
    return path.read_bytes(), tile


class OfflineMapTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.env = patch.dict(os.environ, {"DRONE_MAPS_DIR": str(self.root / "maps")})
        self.env.start()
        app = FastAPI()
        app.include_router(router)
        self.client = TestClient(app)
        self.payload, self.tile = fixture(self.root / "data.mbtiles")

    def tearDown(self):
        self.client.close()
        self.env.stop()
        self.tmp.cleanup()

    def upload(self, style="satellite", payload=None):
        return self.client.put(f"/maps/{style}", content=self.payload if payload is None else payload, headers=HEADERS)

    def test_catalog_and_import(self):
        self.assertEqual(len(self.client.get("/maps").json()["layers"]), 5)
        self.assertFalse(any(row["available"] for row in self.client.get("/maps").json()["layers"]))
        response = self.upload()
        self.assertEqual(response.status_code, 200, response.text)
        row = response.json()
        self.assertEqual(row["filename"], "satellite.mbtiles")
        self.assertEqual((row["min_zoom"], row["max_zoom"], row["tile_count"]), (3, 3, 1))
        self.assertTrue(row["available"])
        # TMS row 2 is XYZ row 5 at z=3.
        tile = self.client.get("/tiles/satellite/3/2/5")
        self.assertEqual(tile.status_code, 200)
        self.assertEqual(tile.content, self.tile)
        self.assertEqual(tile.headers["content-type"], "image/png")
        self.assertEqual(self.client.get("/tiles/satellite/3/2/2").status_code, 404)

    def test_invalid_import_preserves_previous(self):
        self.assertEqual(self.upload().status_code, 200)
        self.assertEqual(self.upload(payload=b"not a database").status_code, 422)
        self.assertEqual(self.client.get("/tiles/satellite/3/2/5").content, self.tile)
        self.assertEqual(list(maps.map_directory().glob("*.upload")), [])

    def test_reject_vector_invalid_coords(self):
        vector, _ = fixture(self.root / "vector.mbtiles", fmt="pbf")
        invalid, _ = fixture(self.root / "bad.mbtiles", row=99)
        self.assertEqual(self.upload(payload=vector).status_code, 422)
        self.assertEqual(self.upload(payload=invalid).status_code, 422)

    def test_delete_and_refresh(self):
        for style in maps.MANAGED_STYLES:
            self.assertEqual(self.upload(style).status_code, 200)
        self.assertEqual(self.client.delete("/maps/light", headers=HEADERS).status_code, 200)
        self.assertFalse(self.client.get("/maps").json()["maps"]["light"])
        self.assertEqual(self.client.get("/tiles/light/3/2/5").status_code, 404)
        self.assertEqual(self.client.get("/tiles/dark/3/2/5").status_code, 200)

    def test_invalid_requests(self):
        self.assertEqual(self.client.put("/maps/satellite", content=self.payload).status_code, 403)
        self.assertEqual(self.upload("unknown").status_code, 404)
        self.assertEqual(self.client.delete("/maps/satellite").status_code, 403)
        self.assertEqual(self.client.get("/tiles/satellite/999/0/0").status_code, 404)
        with patch.object(maps, "MAX_UPLOAD_BYTES", 128):
            self.assertEqual(self.upload().status_code, 413)

    def test_demo_remains_read_only_and_legacy_catalog_is_preserved(self):
        demo = maps.map_path("demo")
        demo.parent.mkdir()
        demo.write_bytes(self.payload)
        catalog = self.client.get("/maps").json()
        self.assertTrue(catalog["offline"])
        self.assertTrue(catalog["maps"]["demo"])
        self.assertEqual(self.client.get("/tiles/demo/3/2/5").content, self.tile)
        self.assertEqual(self.upload("demo").status_code, 403)
        self.assertEqual(self.client.delete("/maps/demo", headers=HEADERS).status_code, 403)
        self.assertEqual(demo.read_bytes(), self.payload)

    def test_manual_file(self):
        path = maps.map_path("terrain")
        path.parent.mkdir()
        path.write_bytes(self.payload)
        self.assertTrue(maps.status("terrain")["available"])
        path.write_bytes(b"bad file")
        self.assertFalse(maps.status("terrain")["available"])


def test_online_availability_and_offline_dashboard_policy(tmp_path, monkeypatch):
    from backend import main
    monkeypatch.setenv("DRONE_MAPS_DIR", str(tmp_path / "maps"))
    (tmp_path / "index.html").write_text("<html>test dashboard</html>", encoding="utf-8")
    monkeypatch.setattr(main, "DIST_DIR", tmp_path)
    client = TestClient(main.app)

    monkeypatch.delenv("DRONE_MAPS_OFFLINE_ONLY", raising=False)
    assert client.get("/maps").json()["offline_only"] is False
    normal = client.get("/")
    assert normal.status_code == 200
    assert "content-security-policy" not in normal.headers
    assert normal.headers["referrer-policy"] == "strict-origin-when-cross-origin"

    monkeypatch.setenv("DRONE_MAPS_OFFLINE_ONLY", "1")
    assert client.get("/maps").json()["offline_only"] is True
    restricted = client.get("/")
    assert restricted.status_code == 200
    assert restricted.headers["content-security-policy"] == "img-src 'self' data: blob:"
    # The local router must never proxy the online basemap.
    assert client.get("/tiles/osm-online/1/0/0").status_code == 404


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

