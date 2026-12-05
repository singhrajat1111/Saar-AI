import time
import pandas as pd
from app.core.ingest_helpers import (
    parse_datetime_column,
    infer_datetime_format,
    sniff_delimiter,
    sniff_decimal,
    leading_zero_columns,
)


def _upload(client, h, data, name="a.csv", **form):
    r = client.post("/api/upload", files={"file": (name, data)}, data=form, headers=h)
    assert r.status_code == 202, r.text
    return r.json()["dataset_id"]


def _meta(client, h, ds):
    return client.get(f"/api/datasets/{ds}", headers=h).json()


# ---- P1
def test_latin1_file_works_in_every_downstream_route(client, two_users, semicolon_latin1_csv):
    a, _ = two_users
    ds = _upload(client, a, semicolon_latin1_csv, "fr.csv")
    assert _meta(client, a, ds)["status"] == "completed"
    assert client.get(f"/api/datasets/{ds}/preview", headers=a).status_code == 200
    assert client.post(
        f"/api/datasets/{ds}/clean", json={"operations": [{"type": "drop_duplicates"}]}, headers=a
    ).status_code == 200
    assert client.get(f"/api/datasets/{ds}/download", headers=a).status_code == 200
    assert client.get(f"/api/datasets/{ds}/report?format=html", headers=a).status_code == 200
    assert client.post(f"/api/datasets/{ds}/reset", headers=a).status_code == 200


# ---- P2
def test_mixed_ddmm_dates_parse_consistently():
    s = pd.Series(["01/02/2023", "13/02/2023", "05/03/2023", "20/04/2023"])
    parsed, fmt, amb = parse_datetime_column(s)
    assert fmt == "%d/%m/%Y" and not amb and parsed.notna().all()
    assert parsed.dt.strftime("%Y-%m-%d").tolist() == [
        "2023-02-01",
        "2023-02-13",
        "2023-03-05",
        "2023-04-20",
    ]


def test_ambiguous_dates_emit_warning(client, two_users):
    a, _ = two_users
    rows = "\n".join(
        f"{d:02d}/{m:02d}/2023,{d+m}" for d, m in [(1, 2), (3, 4), (5, 6), (7, 8), (9, 10), (11, 12)] * 6
    )
    ds = _upload(client, a, ("date,v\n" + rows + "\n").encode())
    codes = [w["code"] for w in _meta(client, a, ds)["warnings"]]
    assert "AMBIGUOUS_DATE_FORMAT" in codes


def test_non_dates_not_detected_as_dates():
    assert infer_datetime_format(pd.Series(["1", "2", "3", "4"]))[0] is None
    assert infer_datetime_format(pd.Series(["abc", "def", "ghi"]))[0] is None
