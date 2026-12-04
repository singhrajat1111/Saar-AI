import os
import sys
import tempfile

# Must be set BEFORE importing app modules
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("SAAR_STORAGE_DIR", tempfile.mkdtemp())

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient


@pytest.fixture(autouse=True)
def no_redis(monkeypatch):
    import app.core.rate_limit as rl
    if not hasattr(rl, "_hit_real"):
        rl._hit_real = rl._hit
    monkeypatch.setattr("app.workers.pipeline.broadcast_update", lambda *a, **k: None)
    counters: dict[str, int] = {}

    async def fake_hit(key: str, limit: int, window_s: int) -> None:
        counters[key] = counters.get(key, 0) + 1
        if counters[key] > limit:
            raise HTTPException(
                429,
                "Too many requests",
                headers={"Retry-After": str(window_s)},
            )

    monkeypatch.setattr("app.core.rate_limit._hit", fake_hit)


@pytest.fixture
def client():
    from main import app
    return TestClient(app)


@pytest.fixture
def two_users(client):
    def make_headers():
        token = client.post("/api/session").json()["token"]
        return {"X-Session-Token": token}

    return make_headers(), make_headers()


@pytest.fixture
def tiny_csv() -> bytes:
    return b"id,price,city\n1,10.5,Agra\n2,11.0,Delhi\n3,,Delhi\n3,,Delhi\n"


@pytest.fixture
def evil_csv() -> bytes:
    return (
        '"<script>alert(1)</script>","<img src=""file:///etc/hostname"" width=""9"" height=""9""/>",'
        '"=HYPERLINK(""http://evil"")","a|b`c"\n1,2,3,4\n'
    ).encode()


@pytest.fixture
def zip_bomb_xlsx(tmp_path):
    import zipfile
    p = tmp_path / "bomb.xlsx"
    with zipfile.ZipFile(p, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("xl/sheet.xml", b"0" * 5_000_000)
    return p
