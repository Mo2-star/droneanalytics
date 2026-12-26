from fastapi import FastAPI
from fastapi.testclient import TestClient
from unittest.mock import patch

from backend.routers.mission_agent import router
from backend.services.mission_agent import Requirements, compare, match_intent
from backend.state import _missions


def test_comparison_counts_evidence_and_missing_samples():
    rows = [
        {"Altitude_m": "81", "Speed_m_s": "8", "Battery_pct": "60", "Timestamp": "t1"},
        {"Altitude_m": "70", "Speed_m_s": "", "Battery_pct": "95", "Timestamp": "t2"},
        {"Altitude_m": "80", "Speed_m_s": "NaN", "Battery_pct": "40", "Timestamp": "t3"},
    ]
    req = Requirements(objective="Inspection", max_altitude_m=80, max_speed_m_s=10, min_battery_pct=50, min_signal_pct=60)
    result = compare(req, rows, True)
    checks = {x["metric"]: x for x in result["checks"]}
    assert result["overall"] == "fail"
    assert checks["max_altitude_m"]["observed"] == 81
    assert checks["max_altitude_m"]["evidence"] == [{"row": 1, "timestamp": "t1", "value": 81}]
    assert checks["max_speed_m_s"]["status"] == "unknown"
    assert checks["max_speed_m_s"]["reason"] == "partial_data"
    assert checks["min_battery_pct"]["violations"] == 1
    assert checks["min_signal_pct"]["valid_samples"] == 0


def test_altitude_datum_must_be_confirmed_and_incomplete_data_never_passes():
    req = Requirements(objective="Survey", max_altitude_m=100, min_battery_pct=20)
    rows = [{"Altitude_m": "99", "Battery_pct": "100"}, {"Altitude_m": "100", "Battery_pct": "101"}]
    result = compare(req, rows, False)
    assert result["overall"] == "unknown"
    assert result["checks"][0]["reason"] == "altitude_reference_unconfirmed"
    assert result["checks"][1]["reason"] == "partial_data"
    assert compare(req, [{"Altitude_m": "100", "Battery_pct": "20"}], True)["overall"] == "pass"


def test_partial_data_with_violation_still_fails_and_evidence_is_bounded():
    rows = [{"Speed_m_s": "20"}] * 8 + [{}]
    result = compare(Requirements(objective="Survey", max_speed_m_s=10), rows, False)["checks"][0]
    assert result["status"] == "fail" and result["violations"] == 8
    assert len(result["evidence"]) == 5 and result["valid_samples"] == 8


def test_local_intent_multilingual_and_unknown():
    assert match_intent("Please compare logs", "en") == "comparison"
    assert match_intent("תכנון מסלול", "he") == "planning"
    assert match_intent("تعريف المهمة", "ar") == "requirements"
    assert match_intent("hello", "en") == "unknown"


def test_api_uses_selected_store_and_validates():
    app = FastAPI()
    app.include_router(router)
    with patch.dict(_missions, {"agent-test": [{"Battery_pct": "19"}]}):
        _check_api(TestClient(app))


def _check_api(client):
    body = {"mission_id": "agent-test", "requirements": {"objective": "Survey", "min_battery_pct": 20}}
    response = client.post("/mission_agent/compare", json=body)
    assert response.status_code == 200
    assert response.json()["overall"] == "fail"
    assert _missions["agent-test"] == [{"Battery_pct": "19"}]
    assert client.post("/mission_agent/compare", json={**body, "mission_id": "missing-test"}).status_code == 404
    assert client.post("/mission_agent/compare", json={**body, "requirements": {"objective": "Survey", "min_battery_pct": 101}}).status_code == 422
    assert client.post("/mission_agent/compare", json={**body, "requirements": {"objective": "Survey"}}).status_code == 422
    assert client.post("/mission_agent/chat", json={"message": "compare logs"}).json() == {"intent": "comparison", "mode": "local_rules"}
    assert client.post("/mission_agent/chat", json={"message": "x" * 501}).status_code == 422


if __name__ == "__main__":
    import unittest
    suite = unittest.TestSuite(unittest.FunctionTestCase(test) for name, test in globals().copy().items() if name.startswith("test_"))
    raise SystemExit(not unittest.TextTestRunner(verbosity=2).run(suite).wasSuccessful())
