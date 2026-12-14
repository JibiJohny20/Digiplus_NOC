import sqlite3

from fastapi.testclient import TestClient

from noc import api


def test_every_response_has_handover_ref(tmp_path, monkeypatch):
    db = tmp_path / "noc.db"
    conn = sqlite3.connect(db)
    conn.executescript("""
        CREATE TABLE traffic(cell_id, ts, site_id, vol_bytes, prb, avail_sec);
        CREATE TABLE incidents(id, site_id, start_ts, end_ts, cells, planned);
        CREATE TABLE suspects(cell_id, start_ts, end_ts, expected_bytes,
                              observed_bytes, score, reason);
        CREATE TABLE cells(cell_id, site_id, vendor);
        CREATE TABLE meta(key, value);
        INSERT INTO cells VALUES('S-1', 'S', 'v');
        INSERT INTO traffic VALUES('S-1', '2026-12-07T00:00:00Z', 'S', 5, 1.0, 300);
    """)
    conn.close()
    monkeypatch.setattr(api, "DB_PATH", db)
    client = TestClient(api.app, raise_server_exceptions=False)

    paths = {"/api/summary": 200, "/api/incidents": 200, "/api/heatmap": 200,
             "/api/suspects": 200, "/api/cells/S-1": 200, "/api/cells/nope": 404, "/bad": 404}
    for path, status in paths.items():
        response = client.get(path)
        assert response.status_code == status, path
        assert response.json()["handover_ref"] == "NOC-2135", path

    monkeypatch.setattr(api, "DB_PATH", tmp_path / "gone.db")   # forces a 500
    response = client.get("/api/summary")
    assert response.status_code == 500
    assert response.json()["handover_ref"] == "NOC-2135"
