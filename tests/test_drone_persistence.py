"""Drones the user adds are saved to disk and survive a restart."""
import pytest
from fastapi.testclient import TestClient

import api
from drone_catalog import BUILTIN_DRONES, CATALOG, DroneCatalog, validate_drone

AREA = [{"lat": 32.0, "lon": 34.0}, {"lat": 32.002, "lon": 34.0}, {"lat": 32.002, "lon": 34.002}, {"lat": 32.0, "lon": 34.002}]
SKYHAWK = {"model": "Acme SkyHawk/2", "series": "Acme", "cruise_speed_kmh": 40, "max_speed_kmh": 70, "max_flight_time_min": 35}


def test_builtin_drones_come_from_drones_json():
    assert len(BUILTIN_DRONES) == 16
    assert all(not d.custom for d in BUILTIN_DRONES)
    assert DroneCatalog().get("matrice-350-rtk").max_flight_time_min == 55


def test_custom_drone_is_saved_and_reloaded(tmp_path):
    catalog = DroneCatalog(custom_path=tmp_path / "drones_custom.json")
    drone = catalog.add_custom(SKYHAWK)
    assert drone.id == "custom-acme-skyhawk-2"              # URL-safe even with "/" in the name
    assert drone.custom and drone.safe_flight_time_min == pytest.approx(28.0)

    after_restart = DroneCatalog(custom_path=tmp_path / "drones_custom.json")
    assert after_restart.get(drone.id).to_dict() == drone.to_dict()
    with pytest.raises(KeyError):
        after_restart.add_custom(SKYHAWK)                    # same model twice
    assert after_restart.delete_custom(drone.id)
    assert not after_restart.delete_custom("mini-4-pro")     # built-ins stay
    assert DroneCatalog(custom_path=tmp_path / "drones_custom.json").get(drone.id) is None


def test_damaged_file_does_not_break_the_catalog(tmp_path):
    path = tmp_path / "drones_custom.json"
    path.write_text('{"drones": [{"model": "ok", "cruise_speed_kmh": 1, "max_speed_kmh": 2, "max_flight_time_min": 3}, {"model": ""}, 7]}')
    catalog = DroneCatalog(custom_path=path)
    assert [d.model for d in catalog.custom()] == ["ok"]
    path.write_text("not json")
    assert DroneCatalog(custom_path=path).custom() == []


@pytest.mark.parametrize("change, message", [
    ({"model": "  "}, "empty"),
    ({"model": "!!!"}, "letter or digit"),
    ({"cruise_speed_kmh": 0}, "positive"),
    ({"cruise_speed_kmh": 90}, "higher than the maximum"),
    ({"max_flight_time_min": "soon"}, "numbers"),
    ({"max_speed_kmh": 1000, "cruise_speed_kmh": 50}, "at most 400"),
])
def test_invalid_drones_are_rejected(change, message):
    with pytest.raises(ValueError, match=message):
        validate_drone({**SKYHAWK, **change}, custom=True)


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(CATALOG, "custom_path", tmp_path / "drones_custom.json")
    monkeypatch.setattr(CATALOG, "_custom", None)
    with TestClient(api.app) as client:
        yield client


def test_add_restart_plan_delete(client):
    response = client.post("/drones", json=SKYHAWK)
    assert response.status_code == 200
    drone_id = response.json()["drone"]["id"]
    assert client.post("/drones", json=SKYHAWK).status_code == 409

    CATALOG._custom = None                                   # as if the server restarted
    listed = {d["id"]: d for d in client.get("/drones").json()["drones"]}
    assert listed[drone_id]["custom"] is True and listed[drone_id]["series"] == "Acme"

    plan = client.post("/plan_mission", json={"area": AREA, "drone_id": drone_id})
    assert plan.status_code == 200
    assert plan.json()["feasibility"]["safe_flight_time_min"] == pytest.approx(28.0)
    recommend = client.post("/flight_params/recommend", json={
        "target_gsd_cm_px": 2.0, "sensor_width_mm": 13.2, "sensor_height_mm": 8.8, "focal_length_mm": 8.8,
        "image_width_px": 5472, "image_height_px": 3648, "drone_id": drone_id})
    assert recommend.status_code == 200

    assert client.delete(f"/drones/{drone_id}").status_code == 200
    assert client.delete("/drones/mini-4-pro").status_code == 404
    assert client.post("/plan_mission", json={"area": AREA, "drone_id": drone_id}).status_code == 400


def test_bad_drone_request_is_a_client_error(client):
    assert client.post("/drones", json={**SKYHAWK, "cruise_speed_kmh": 500}).status_code == 400
