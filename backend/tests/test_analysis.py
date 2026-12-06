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


# ---- P3
def test_titanic_target_is_survived_and_ids_excluded(client, two_users, titanic_csv):
    a, _ = two_users
    m = _meta(client, a, _upload(client, a, titanic_csv))
    ml = m["ml_recommendations"]
    assert ml["potential_targets"][0]["column"] == "Survived"
    assert "Sex" not in [t["column"] for t in ml["potential_targets"]]
    assert "PassengerId" not in ml["potential_features"] and "Survived" not in ml["potential_features"]
    assert ml["potential_targets"][0]["reasons"]


def test_regression_target_prefers_revenue(client, two_users, ddmm_sales_csv):
    a, _ = two_users
    m = _meta(client, a, _upload(client, a, ddmm_sales_csv))
    assert m["ml_recommendations"]["potential_targets"][0]["column"] == "revenue"


# ---- P4
def test_semicolon_decimal_comma_detected(client, two_users, semicolon_latin1_csv):
    a, _ = two_users
    m = _meta(client, a, _upload(client, a, semicolon_latin1_csv, "fr.csv"))
    cols = {c["column_name"]: c for c in m["schema"]}
    assert list(cols) == ["id", "nom", "ville", "montant"]
    assert cols["montant"]["semantic_type"] == "numeric"


def test_sniffers():
    assert sniff_delimiter("a;b;c\n1;2;3\n4;5;6\n") == ";"
    assert sniff_delimiter("a\tb\n1\t2\n") == "\t"
    assert sniff_decimal("id;m\n1;12,50\n2;7,25\n", ";") == ","
    assert (
        leading_zero_columns(pd.DataFrame({"zip": ["00123", "04567", "10001"], "n": ["1", "2", "3"]}))
        == ["zip"]
    )


def test_leading_zeros_survive_cleaned_download(client, two_users):
    a, _ = two_users
    raw = ("zip,v\n" + "\n".join(f"{'%05d' % (1000 + i)},{i}" for i in range(80)) + "\n").encode()
    ds = _upload(client, a, raw)
    out = client.get(f"/api/datasets/{ds}/download", headers=a).text.splitlines()
    assert out[1].startswith("01000,")


# ---- P5
def test_multisheet_xlsx_warns_and_supports_sheet_choice(client, two_users, two_sheet_xlsx):
    a, _ = two_users
    m = _meta(client, a, _upload(client, a, two_sheet_xlsx, "w.xlsx"))
    assert "MULTIPLE_SHEETS" in [w["code"] for w in m["warnings"]]
    assert m["sheet_names"] == ["data", "other"] and m["active_sheet"] == "data"
    m2 = _meta(client, a, _upload(client, a, two_sheet_xlsx, "w.xlsx", sheet="other"))
    assert [c["column_name"] for c in m2["schema"]] == ["x", "y"]


# ---- P6
def test_wide_dataset_is_fast_and_recommendations_are_aggregated(client, two_users, wide_csv):
    a, _ = two_users
    t0 = time.time()
    ds = _upload(client, a, wide_csv)
    dt = time.time() - t0
    print(f"\nWIDE_500x200_SECONDS={dt:.2f}")
    assert dt < 8, f"too slow: {dt:.1f}s (target < 4s locally, CI allowance 2x)"
    outlier_recs = [
        r for r in _meta(client, a, ds)["cleaning_recommendations"] if r["type"] == "handle_outliers"
    ]
    assert len(outlier_recs) <= 5


def test_job_timeout_marks_dataset_failed(client, two_users, titanic_csv, monkeypatch):
    monkeypatch.setenv("JOB_TIMEOUT_S", "0.0001")
    a, _ = two_users
    m = _meta(client, a, _upload(client, a, titanic_csv))
    assert m["status"] == "failed" and "time limit" in m["validation_message"].lower()


# ---- P7
def test_all_null_column_is_empty_not_constant(client, two_users):
    a, _ = two_users
    raw = b"a,empty_col,const_col\n1,,x\n2,,x\n3,,x\n4,,x\n"
    m = _meta(client, a, _upload(client, a, raw, "empty.csv"))
    codes_by_col = {}
    for w in m.get("warnings", []):
        codes_by_col.setdefault(w.get("column"), set()).add(w.get("code"))
    assert "EMPTY_COLUMN" in codes_by_col.get("empty_col", set())
    assert "CONSTANT_COLUMN" not in codes_by_col.get("empty_col", set())
    assert "CONSTANT_COLUMN" in codes_by_col.get("const_col", set())
    schema_map = {c["column_name"]: c for c in m["schema"]}
    assert schema_map["empty_col"]["semantic_type"] == "unknown"
    empty_recs = [
        r for r in m["cleaning_recommendations"]
        if r.get("column") == "empty_col" or "empty_col" in (r.get("columns") or [])
    ]
    assert any("drop" in (r.get("type", "") + " " + r.get("recommendation", "")).lower() for r in empty_recs)


def test_high_null_column_recommends_drop_or_flag(client, two_users):
    a, _ = two_users
    raw = b"code,sparse\n1,10\n2,20\n3,30\n4,\n5,\n6,\n7,\n8,\n9,\n10,\n"
    m = _meta(client, a, _upload(client, a, raw, "sparse.csv"))
    sparse_recs = [
        r for r in m["cleaning_recommendations"]
        if r.get("column") == "sparse" or "sparse" in (r.get("columns") or [])
    ]
    assert any(
        "drop" in r.get("recommendation", "").lower() and "flag" in r.get("recommendation", "").lower()
        for r in sparse_recs
    )


def test_unique_integer_column_is_identifier(client, two_users):
    a, _ = two_users
    raw = b"row_num,amount\n100,12.5\n101,15.0\n102,9.0\n103,20.0\n104,18.0\n"
    m = _meta(client, a, _upload(client, a, raw, "uniq.csv"))
    schema_map = {c["column_name"]: c for c in m["schema"]}
    assert schema_map["row_num"]["semantic_type"] == "identifier"
    assert "row_num" not in m["eda"].get("numeric_stats", {})

    # 2-row integer column must not crash SchemaAgent
    raw_2 = b"a,b\n1,2\n3,4\n"
    m2 = _meta(client, a, _upload(client, a, raw_2, "two_rows.csv"))
    assert m2["status"] == "completed"


# ---- P8
def test_rank_targets_unit_cases():
    from app.agents.ml_targets import rank_targets

    # 1. Titanic-style
    titanic_schema = [
        {"column_name": "PassengerId", "semantic_type": "identifier", "unique_values": 891, "null_percentage": 0.0},
        {"column_name": "Survived", "semantic_type": "boolean", "unique_values": 2, "null_percentage": 0.0},
        {"column_name": "Sex", "semantic_type": "categorical", "unique_values": 2, "null_percentage": 0.0},
        {"column_name": "Age", "semantic_type": "numeric", "unique_values": 88, "null_percentage": 19.9},
        {"column_name": "Fare", "semantic_type": "numeric", "unique_values": 248, "null_percentage": 0.0},
    ]
    top_titanic = rank_targets(titanic_schema, n_rows=891)
    assert top_titanic[0]["column"] == "Survived"
    assert top_titanic[0]["task"] == "Classification"

    # 2. Sales-style
    sales_schema = [
        {"column_name": "order_id", "semantic_type": "identifier", "unique_values": 200, "null_percentage": 0.0},
        {"column_name": "revenue", "semantic_type": "numeric", "unique_values": 190, "null_percentage": 0.0},
        {"column_name": "region", "semantic_type": "categorical", "unique_values": 4, "null_percentage": 0.0},
    ]
    top_sales = rank_targets(sales_schema, n_rows=200)
    assert top_sales[0]["column"] == "revenue"
    assert top_sales[0]["task"] == "Regression"

    # 3. Binary 'y'
    y_schema = [
        {"column_name": "x1", "semantic_type": "numeric", "unique_values": 50, "null_percentage": 0.0},
        {"column_name": "y", "semantic_type": "boolean", "unique_values": 2, "null_percentage": 0.0},
    ]
    top_y = rank_targets(y_schema, n_rows=100)
    assert top_y[0]["column"] == "y"
    assert top_y[0]["task"] == "Classification"

    # 4. No-target schema
    no_target_schema = [
        {"column_name": "id", "semantic_type": "identifier", "unique_values": 50, "null_percentage": 0.0},
        {"column_name": "notes", "semantic_type": "text", "unique_values": 50, "null_percentage": 0.0},
    ]
    assert rank_targets(no_target_schema, n_rows=50) == []


def test_deadline_raises_job_timeout():
    import pytest
    from app.core.deadline import Deadline, JobTimeout

    Deadline(10.0).check()
    with pytest.raises(JobTimeout):
        Deadline(-0.01).check()


# ---- Round 4 (1)
def test_reset_reingests_xlsx_latin1_and_bom(client, two_users, two_sheet_xlsx, semicolon_latin1_csv):
    a, _ = two_users
    bom_csv = "\ufeffid,city,val\n1,Montréal,10\n2,Québec,20\n".encode("utf-8")

    cases = [
        ("multi.xlsx", two_sheet_xlsx),
        ("latin1.csv", semicolon_latin1_csv),
        ("bom.csv", bom_csv),
    ]
    from app.core.dataset_store import DatasetStore
    from app.core.auth import owner_from_token

    owner_id = owner_from_token(a["X-Session-Token"])

    for fname, payload in cases:
        ds = _upload(client, a, payload, fname)
        assert _meta(client, a, ds)["status"] == "completed"
        r_reset = client.post(f"/api/datasets/{ds}/reset", headers=a)
        assert r_reset.status_code == 200
        meta = _meta(client, a, ds)
        assert meta["status"] == "completed", f"{fname} failed after reset: {meta}"

        stored = DatasetStore.get_dataset(ds, owner_id)
        with open(stored["file_path"], "rb") as fh:
            head = fh.read(4)
        assert not head.startswith(b"PK"), f"{fname} working copy is raw zip bytes"
        # Working file must be valid UTF-8 text
        with open(stored["file_path"], "r", encoding="utf-8") as fh:
            assert fh.read(100)

        assert client.get(f"/api/datasets/{ds}/preview", headers=a).status_code == 200
        assert client.post(
            f"/api/datasets/{ds}/clean",
            json={"operations": [{"type": "drop_duplicates"}]},
            headers=a,
        ).status_code == 200
        assert client.get(f"/api/datasets/{ds}/download?version=cleaned", headers=a).status_code == 200


# ---- Round 4 (2)
def test_european_thousands_dot_parsed_as_numeric(client, two_users):
    a, _ = two_users
    raw = (
        "article;prix\n"
        "A;1.234,50\n"
        "B;2.500,00\n"
        "C;500,25\n"
        "D;1.000,25\n"
    ).encode("utf-8")
    m = _meta(client, a, _upload(client, a, raw, "euro.csv"))
    schema_map = {c["column_name"]: c for c in m["schema"]}
    assert schema_map["prix"]["semantic_type"] == "numeric"
    assert abs(m["eda"]["numeric_stats"]["prix"]["mean"] - 1308.75) < 0.01


# ---- Round 4 (3)
def test_feature_columns_excludes_high_cardinality_and_high_null_categoricals():
    from app.agents.ml_targets import feature_columns

    real_titanic_schema = [
        {"column_name": "PassengerId", "semantic_type": "identifier", "unique_values": 891, "null_percentage": 0.0},
        {"column_name": "Survived", "semantic_type": "boolean", "unique_values": 2, "null_percentage": 0.0},
        {"column_name": "Sex", "semantic_type": "categorical", "unique_values": 2, "null_percentage": 0.0},
        {"column_name": "Age", "semantic_type": "numeric", "unique_values": 88, "null_percentage": 19.87},
        {"column_name": "Ticket", "semantic_type": "categorical", "unique_values": 681, "null_percentage": 0.0},
        {"column_name": "Cabin", "semantic_type": "categorical", "unique_values": 147, "null_percentage": 77.1},
        {"column_name": "Embarked", "semantic_type": "categorical", "unique_values": 3, "null_percentage": 0.22},
    ]
    feats = feature_columns(real_titanic_schema, n_rows=891, exclude={"Survived"})
    assert "Ticket" not in feats
    assert "Cabin" not in feats
    assert "PassengerId" not in feats
    assert "Sex" in feats
    assert "Age" in feats
    assert "Embarked" in feats


# ---- Round 4 (4)
def test_iris_low_confidence_fallback_target():
    from app.agents.ml_targets import rank_targets

    iris_schema = [
        {"column_name": "sepal_length", "semantic_type": "numeric", "unique_values": 35, "null_percentage": 0.0},
        {"column_name": "sepal_width", "semantic_type": "numeric", "unique_values": 23, "null_percentage": 0.0},
        {"column_name": "petal_length", "semantic_type": "numeric", "unique_values": 43, "null_percentage": 0.0},
        {"column_name": "petal_width", "semantic_type": "numeric", "unique_values": 22, "null_percentage": 0.0},
        {"column_name": "species", "semantic_type": "categorical", "unique_values": 3, "null_percentage": 0.0},
    ]
    targets = rank_targets(iris_schema, n_rows=150)
    assert len(targets) == 1
    assert targets[0]["column"] == "species"
    assert targets[0]["task"] == "Classification"
    assert targets[0].get("confidence") == "low"
    assert any("low confidence" in r.lower() for r in targets[0]["reasons"])


# ---- Round 4 (5)
def test_identifier_name_pattern_detected_even_with_duplicates(client, two_users):
    a, _ = two_users
    raw = (
        "order_id,amount\n"
        "1001,10.0\n"
        "1002,20.0\n"
        "1001,10.0\n"
        "1003,30.0\n"
        "1002,20.0\n"
    ).encode("utf-8")
    m = _meta(client, a, _upload(client, a, raw, "sales_dup.csv"))
    schema_map = {c["column_name"]: c for c in m["schema"]}
    assert schema_map["order_id"]["semantic_type"] == "identifier"
    assert "order_id" not in m["eda"].get("numeric_stats", {})
