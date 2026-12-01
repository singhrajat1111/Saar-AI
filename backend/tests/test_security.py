import pytest
from starlette.websockets import WebSocketDisconnect


def test_tenant_isolation(client, two_users, tiny_csv):  # C1
    a, b = two_users
    r = client.post("/api/upload", files={"file": ("a.csv", tiny_csv, "text/csv")}, headers=a)
    assert r.status_code in (200, 202)
    ds = r.json()["dataset_id"]
    assert client.get(f"/api/datasets/{ds}", headers=a).status_code == 200
    assert client.get(f"/api/datasets/{ds}", headers=b).status_code == 404
    assert client.get("/api/datasets", headers=b).json() == []
    assert client.get(f"/api/datasets/{ds}").status_code == 401
    for path in ("download", "preview", "report"):
        assert client.get(f"/api/datasets/{ds}/{path}", headers=b).status_code == 404


def test_explain_rate_limit_and_size(client, two_users):  # C2
    a, _ = two_users
    big = {"type": "insight", "payload": {"x": "a" * 60_000}}
    assert client.post("/api/ai/explain", json=big, headers=a).status_code == 413

    small = {"type": "insight", "payload": {"summary": "ok"}}
    for _ in range(29):
        resp = client.post("/api/ai/explain", json=small, headers=a)
        assert resp.status_code != 429
    assert client.post("/api/ai/explain", json=small, headers=a).status_code == 429


def test_ws_requires_token(client):  # C1, M8
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/api/ws", headers={"origin": "http://localhost:3000"}) as ws:
            ws.send_json({"token": "bad"})
            ws.receive_text()

    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/api/ws", headers={"origin": "https://evil.example"}) as ws:
            ws.receive_text()
