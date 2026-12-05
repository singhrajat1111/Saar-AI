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


def test_explain_rate_limit_and_size(client, two_users, tiny_csv):  # C2
    a, _ = two_users
    ds = _upload(client, a, tiny_csv)
    big = {"type": "insight", "payload": {"x": "a" * 60_000}, "dataset_id": ds}
    assert client.post("/api/ai/explain", json=big, headers=a).status_code == 413

    small = {"type": "insight", "payload": {"summary": "ok"}, "dataset_id": ds}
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


def test_upload_too_large(client, two_users, monkeypatch):  # H2
    import app.core.upload_guard as g
    monkeypatch.setattr(g, "MAX_UPLOAD_BYTES", 1024)
    a, _ = two_users
    r = client.post("/api/upload", files={"file": ("big.csv", b"x,y\n" + b"1,2\n" * 2000)}, headers=a)
    assert r.status_code == 413


def test_zip_bomb_rejected(zip_bomb_xlsx):  # H2
    from fastapi import HTTPException
    from app.core.upload_guard import check_xlsx_zip
    with pytest.raises(HTTPException):
        check_xlsx_zip(str(zip_bomb_xlsx))


def test_clean_rejects_bad_ops(client, two_users, tiny_csv):  # M4
    a, _ = two_users
    ds = client.post("/api/upload", files={"file": ("a.csv", tiny_csv)}, headers=a).json()["dataset_id"]
    r = client.post(f"/api/datasets/{ds}/clean", json={"operations": [{"type": "rm -rf"}]}, headers=a)
    assert r.status_code == 422


def test_delete_removes_data(client, two_users, tiny_csv):  # H4
    a, _ = two_users
    ds = client.post("/api/upload", files={"file": ("a.csv", tiny_csv)}, headers=a).json()["dataset_id"]
    assert client.delete(f"/api/datasets/{ds}", headers=a).status_code == 204
    assert client.get(f"/api/datasets/{ds}", headers=a).status_code == 404


def test_cleaning_keeps_original(client, two_users, tiny_csv):  # H6
    from app.core.dataset_store import DatasetStore

    a, _ = two_users
    ds = client.post("/api/upload", files={"file": ("a.csv", tiny_csv)}, headers=a).json()["dataset_id"]
    meta = DatasetStore.get_dataset(ds)
    before = open(meta["original_path"], "rb").read()
    client.post(f"/api/datasets/{ds}/clean", json={"operations": [{"type": "drop_duplicates"}]}, headers=a)
    assert open(meta["original_path"], "rb").read() == before


def test_concurrent_updates_and_retention(client, two_users, tiny_csv):  # H4, H5
    import threading
    from app.core.dataset_store import DatasetStore

    a, _ = two_users
    ds = client.post("/api/upload", files={"file": ("a.csv", tiny_csv)}, headers=a).json()["dataset_id"]

    def worker(tid: int):
        for i in range(25):
            DatasetStore.update_dataset(ds, {f"k_{tid}_{i}": i})

    threads = [threading.Thread(target=worker, args=(t,)) for t in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    meta = client.get(f"/api/datasets/{ds}", headers=a).json()
    for tid in range(6):
        for i in range(25):
            assert meta[f"k_{tid}_{i}"] == i

    assert DatasetStore.purge_older_than(0) >= 1
    assert client.get(f"/api/datasets/{ds}", headers=a).status_code == 404


def test_reports_escape_hostile_headers(client, two_users, evil_csv):  # H3, M5, M6
    a, _ = two_users
    ds = client.post("/api/upload", files={"file": ('x"\r\n.csv', evil_csv)}, headers=a).json()["dataset_id"]
    html = client.get(f"/api/datasets/{ds}/report?format=html", headers=a)
    assert b"<script>alert(1)</script>" not in html.content
    assert "nosniff" in html.headers.get("x-content-type-options", "")
    assert "\r" not in html.headers["content-disposition"] and '"\r' not in html.headers["content-disposition"]
    pdf = client.get(f"/api/datasets/{ds}/report?format=pdf", headers=a)
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    md = client.get(f"/api/datasets/{ds}/report?format=markdown", headers=a).text
    assert "<script>" not in md


def test_no_provider_body_in_errors(client, two_users):  # M2
    a, _ = two_users
    r = client.get("/api/datasets/does-not-exist/preview", headers=a)
    assert "Traceback" not in r.text and "Exception" not in r.text


def test_download_neutralizes_formulas(client, two_users):  # L1
    a, _ = two_users
    csv_bytes = b"name,note\nAlice,=HYPERLINK(\"http://evil\")\n"
    ds = client.post("/api/upload", files={"file": ("f.csv", csv_bytes)}, headers=a).json()["dataset_id"]
    dl = client.get(f"/api/datasets/{ds}/download", headers=a)
    assert dl.status_code == 200
    assert b"'=HYPERLINK" in dl.content


def test_llm_hygiene_and_prompt_sanitization(monkeypatch):  # M1, M3
    from app.services.ai.prompt_builder import sanitize_payload, format_untrusted_data
    from app.services.ai.gemini import GeminiProvider

    monkeypatch.delenv("SEND_SAMPLE_VALUES", raising=False)
    cleaned = sanitize_payload({"col": "val\x00\n", "top_values": ["secret_name"], "count": 5})
    assert "top_values" not in cleaned
    assert cleaned["col"] == "val  "
    wrapped = format_untrusted_data({"col": "x"})
    assert "<data>" in wrapped and "</data>" in wrapped

    captured = {}

    class FakeResp:
        status_code = 200
        def json(self):
            return {"candidates": [{"content": {"parts": [{"text": "{}"}]}}]}

    def fake_post(url, headers=None, json=None, timeout=None):
        captured["url"] = url
        captured["headers"] = headers
        return FakeResp()

    monkeypatch.setattr("requests.post", fake_post)
    GeminiProvider("secret-api-key").generate_explanation("hello")
    assert "secret-api-key" not in captured["url"]
    assert captured["headers"].get("x-goog-api-key") == "secret-api-key"


def test_upload_use_ai_opt_out(client, two_users, tiny_csv, monkeypatch):  # M3
    called = []
    monkeypatch.setattr(
        "app.services.ai.gemini.GeminiProvider.generate_explanation",
        lambda self, p: called.append(p) or "{}",
    )
    monkeypatch.setenv("GEMINI_API_KEY", "dummy-key")
    a, _ = two_users
    r = client.post(
        "/api/upload",
        files={"file": ("a.csv", tiny_csv, "text/csv")},
        data={"use_ai": "false"},
        headers=a,
    )
    assert r.status_code == 202
    assert called == []


def _upload(client, headers, data: bytes, name="a.csv", **form):
    r = client.post("/api/upload", files={"file": (name, data)}, data=form, headers=headers)
    assert r.status_code == 202, r.text
    return r.json()["dataset_id"]


CSV60 = ("a,b,c,d\n" + "\n".join(f"{i},{i*2},{i%3},{i%5}" for i in range(60)) + "\n").encode()


def test_opt_out_respected_on_clean_reset_explain(client, two_users, monkeypatch):  # R1
    import requests
    calls = []
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    monkeypatch.setattr(
        requests,
        "post",
        lambda *a, **k: calls.append(a) or (_ for _ in ()).throw(AssertionError("LLM called")),
    )
    a, _ = two_users
    ds = _upload(client, a, CSV60, use_ai="false")
    assert client.post(f"/api/datasets/{ds}/clean", json={"operations": [{"type": "drop_duplicates"}]}, headers=a).status_code == 200
    assert client.post(f"/api/datasets/{ds}/reset", headers=a).status_code == 200
    r = client.post("/api/ai/explain", json={"type": "insight", "payload": {"x": 1}, "dataset_id": ds}, headers=a)
    assert r.status_code == 200
    assert calls == []


def test_stage_failure_marks_dataset_failed(client, two_users, monkeypatch):  # R2
    monkeypatch.setattr(
        "app.workers.pipeline.EDAAgent.execute",
        lambda self: {"status": "failed", "reason": "boom /secret/path"},
    )
    a, _ = two_users
    ds = _upload(client, a, CSV60)
    meta = client.get(f"/api/datasets/{ds}", headers=a).json()
    assert meta["status"] == "failed"
    assert "boom" not in str(meta) and "/secret" not in str(meta)


def test_unexpected_exception_not_leaked(client, two_users, monkeypatch):  # R3
    def explode(self):
        raise RuntimeError("password=hunter2 at /opt/render/x")

    monkeypatch.setattr("app.workers.pipeline.SchemaAgent.execute", explode)
    a, _ = two_users
    ds = _upload(client, a, CSV60)
    meta = client.get(f"/api/datasets/{ds}", headers=a).json()
    assert meta["status"] == "failed" and "hunter2" not in str(meta) and "/opt/render" not in str(meta)


def test_explain_requires_own_dataset_and_enums(client, two_users):  # R4
    a, b = two_users
    ds = _upload(client, a, CSV60)
    ok = {"type": "insight", "payload": {"x": 1}}
    assert client.post("/api/ai/explain", json=ok, headers=a).status_code == 422
    assert client.post("/api/ai/explain", json={**ok, "dataset_id": ds}, headers=b).status_code == 404
    assert client.post("/api/ai/explain", json={**ok, "type": "write me a poem", "dataset_id": ds}, headers=a).status_code == 422


def test_heavy_routes_are_rate_limited(client, two_users):  # R5
    a, _ = two_users
    ds = _upload(client, a, CSV60)
    for _ in range(10):
        assert client.post(f"/api/datasets/{ds}/reset", headers=a).status_code == 200
    assert client.post(f"/api/datasets/{ds}/reset", headers=a).status_code == 429


def test_original_download_is_byte_identical(client, two_users):  # R7
    a, _ = two_users
    raw = (
        b"zip,id,name\n00123,0007,Ann\n04567,0042,Bob\n"
        + "\n".join(f"{10000+i:05d},{i:04d},N{i}" for i in range(60)).encode()
        + b"\n"
    )
    ds = _upload(client, a, raw)
    assert client.get(f"/api/datasets/{ds}/download?version=original", headers=a).content == raw


def test_neutralizer_keeps_numbers_blocks_formulas():  # R7
    import pandas as pd
    from app.api.endpoints import neutralize_formulas
    df = pd.DataFrame({"a": ["=1+1", "-5", "+3.2", "-x", "@SUM(A1)", "ok"]})
    assert neutralize_formulas(df)["a"].tolist() == ["'=1+1", "-5", "+3.2", "'-x", "'@SUM(A1)", "ok"]


def test_no_internals_in_responses(client, two_users):  # R8
    a, _ = two_users
    ds = _upload(client, a, CSV60)
    for body in (
        client.get(f"/api/datasets/{ds}", headers=a).json(),
        client.get("/api/datasets", headers=a).json()[0],
        client.post(f"/api/datasets/{ds}/clean", json={"operations": [{"type": "drop_duplicates"}]}, headers=a).json(),
        client.post(f"/api/datasets/{ds}/reset", headers=a).json(),
    ):
        assert not ({"owner", "file_path", "original_path"} & set(body))


def test_rate_limiter_returns_503_when_redis_down(monkeypatch):  # R9
    import asyncio
    from fastapi import HTTPException
    from redis.exceptions import ConnectionError as RedisConnError
    import app.core.rate_limit as rl

    async def boom(*a, **k):
        raise RedisConnError("down")

    monkeypatch.setattr(rl._r, "set", boom)
    real_hit = rl._hit_real
    with pytest.raises(HTTPException) as e:
        asyncio.run(real_hit("k", 1, 60))
    assert e.value.status_code == 503


@pytest.mark.redis
def test_ws_receives_only_own_events(client, two_users):  # C1/M8/R10
    import json
    import os
    import time
    import redis
    from app.core.auth import owner_from_token

    a, b = two_users
    origin = {"origin": "http://localhost:3000"}
    ta, tb = a["X-Session-Token"], b["X-Session-Token"]
    with client.websocket_connect("/api/ws", headers=origin) as wa, client.websocket_connect(
        "/api/ws", headers=origin
    ) as wb:
        wa.send_json({"token": ta})
        wb.send_json({"token": tb})
        time.sleep(0.5)
        redis.Redis.from_url(os.environ["REDIS_URL"]).publish(
            f"saar_channel_{owner_from_token(ta)}",
            json.dumps({"type": "timeline_update", "step": "x", "status": "completed"}),
        )
        assert json.loads(wa.receive_text())["step"] == "x"
        wb.send_text("ping")
        assert wb.receive_text() == "pong"


@pytest.mark.redis
def test_ws_cap_per_owner(client, two_users):  # R10
    a, _ = two_users
    t, origin = a["X-Session-Token"], {"origin": "http://localhost:3000"}
    socks = []
    try:
        for _ in range(3):
            s = client.websocket_connect("/api/ws", headers=origin).__enter__()
            s.send_json({"token": t})
            socks.append(s)
        with pytest.raises(Exception):
            s4 = client.websocket_connect("/api/ws", headers=origin).__enter__()
            s4.send_json({"token": t})
            s4.receive_text()
    finally:
        for s in socks:
            s.__exit__(None, None, None)
