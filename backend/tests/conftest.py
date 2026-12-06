import os
import sys
import tempfile

from dotenv import load_dotenv

BACKEND_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

# Load backend/.env if present (without overriding explicit env vars like CI's REDIS_URL)
load_dotenv(os.path.join(BACKEND_DIR, ".env"), override=False)

# Must be set BEFORE importing app modules
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("SAAR_STORAGE_DIR", tempfile.mkdtemp())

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
def titanic_csv() -> bytes:
    import numpy as np
    import pandas as pd

    rng = np.random.default_rng(1)
    n = 400
    return pd.DataFrame(
        {
            "PassengerId": range(1, n + 1),
            "Survived": rng.integers(0, 2, n),
            "Pclass": rng.integers(1, 4, n),
            "Name": [f"Person {i}, Mr. X" for i in range(n)],
            "Sex": rng.choice(["male", "female"], n),
            "Age": np.where(rng.random(n) < 0.2, np.nan, rng.normal(30, 12, n).round(1)),
            "Fare": rng.exponential(30, n).round(2),
        }
    ).to_csv(index=False).encode()


@pytest.fixture
def ddmm_sales_csv() -> bytes:
    import numpy as np
    import pandas as pd

    rng = np.random.default_rng(1)
    n = 300
    d = pd.DataFrame(
        {
            "order_date": pd.date_range("2023-01-01", periods=n, freq="1D").strftime("%d/%m/%Y"),
            "units": rng.integers(1, 50, n),
            "price": rng.uniform(5, 500, n).round(2),
        }
    )
    d["revenue"] = (d.units * d.price).round(2)
    return d.to_csv(index=False).encode()


@pytest.fixture
def semicolon_latin1_csv() -> bytes:
    import numpy as np

    rng = np.random.default_rng(1)
    rows = "\n".join(
        f"{i};Zoé {i};Montréal;{rng.uniform(1, 99):.2f}".replace(".", ",") for i in range(120)
    )
    return ("id;nom;ville;montant\n" + rows).encode("latin-1")


@pytest.fixture
def two_sheet_xlsx() -> bytes:
    import io
    import numpy as np
    import pandas as pd

    rng = np.random.default_rng(1)
    b = io.BytesIO()
    with pd.ExcelWriter(b, engine="openpyxl") as xw:
        pd.DataFrame({"a": range(60), "b": rng.normal(size=60)}).to_excel(
            xw, sheet_name="data", index=False
        )
        pd.DataFrame({"x": range(60), "y": rng.normal(size=60)}).to_excel(
            xw, sheet_name="other", index=False
        )
    return b.getvalue()


@pytest.fixture
def wide_csv() -> bytes:
    import numpy as np
    import pandas as pd

    rng = np.random.default_rng(1)
    return pd.DataFrame(
        rng.normal(size=(500, 200)), columns=[f"f{i}" for i in range(200)]
    ).to_csv(index=False).encode()


@pytest.fixture
def zip_bomb_xlsx(tmp_path):
    import zipfile
    p = tmp_path / "bomb.xlsx"
    with zipfile.ZipFile(p, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("xl/sheet.xml", b"0" * 5_000_000)
    return p
