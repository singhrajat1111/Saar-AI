import time
import pandas as pd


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
