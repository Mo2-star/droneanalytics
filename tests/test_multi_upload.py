from fastapi.testclient import TestClient
from backend.main import app
from backend.state import _missions


def test_batch_append_collision_and_delete():
    saved = _missions.copy()
    body = b'Mission_ID,Latitude,Longitude,Altitude_m\nMULTI,32,34,50\n'
    try:
        with TestClient(app) as client:
            response = client.post('/upload', files=[('files', ('same.csv', body)), ('files', ('same.csv', body))])
            assert response.status_code == 200
            ids = response.json()['missions']
            assert len(set(ids)) == 2
            assert client.post('/upload', files={'files': ('third.csv', body)}).status_code == 200
            before = _missions.copy()
            assert client.post('/upload', files=[('files', ('valid.csv', body)), ('files', ('bad.csv', b'bad'))]).status_code == 400
            assert _missions == before
            rows = client.get('/missions').json()
            first = next(r for r in rows if r['mission_id'] == ids[0])
            assert client.delete('/upload/' + first['file_id']).status_code == 200
            assert ids[0] not in _missions and ids[1] in _missions
            assert all(mid in _missions for mid in saved)
    finally:
        _missions.clear()
        _missions.update(saved)


BODY = b'Mission_ID,Latitude,Longitude,Altitude_m\nLIMIT,32,34,50\nLIMIT,32.001,34,50\n'


def _upload(client, n, body=BODY):
    return client.post('/upload', files=[('files', (f'f{i}.csv', body)) for i in range(n)])


def test_too_many_files_rejected(monkeypatch):
    monkeypatch.setattr('backend.routers.missions.MAX_TELEMETRY_UPLOAD_FILES', 2)
    before = _missions.copy()
    with TestClient(app) as client:
        response = _upload(client, 3)
    assert response.status_code == 413
    assert 'Too many files' in response.json()['detail']
    assert _missions == before


def test_batch_total_size_rejected(monkeypatch):
    monkeypatch.setattr('backend.routers.missions.MAX_TELEMETRY_BATCH_BYTES', len(BODY) * 2 - 1)
    before = _missions.copy()
    with TestClient(app) as client:
        assert _upload(client, 1).status_code == 200
        _missions.clear(); _missions.update(before)
        response = _upload(client, 2)
    assert response.status_code == 413
    assert _missions == before


def test_store_row_limit_rejects_and_delete_frees_space(monkeypatch):
    saved = _missions.copy()
    try:
        _missions.clear()
        monkeypatch.setattr('backend.routers.missions.MAX_STORED_TELEMETRY_ROWS', 4)
        with TestClient(app) as client:
            assert _upload(client, 2).status_code == 200          # 4 rows: exactly full
            response = _upload(client, 1)                         # +2 rows: over the limit
            assert response.status_code == 413
            assert 'Delete some files' in response.json()['detail']
            file_id = client.get('/missions').json()[0]['file_id']
            assert client.delete('/upload/' + file_id).status_code == 200
            assert _upload(client, 1).status_code == 200          # space freed
    finally:
        _missions.clear()
        _missions.update(saved)
