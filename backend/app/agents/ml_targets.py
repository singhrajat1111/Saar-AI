import re

_BINARY_NAMES = {
    "target", "label", "class", "y", "outcome", "survived", "churn", "default",
    "fraud", "response", "converted", "is_fraud", "is_churn", "attrition",
    "diagnosis", "approved",
}
_REG_PRIORITY = [
    "revenue", "sales", "profit", "salary", "income", "price", "cost",
    "amount", "total", "score", "rating",
]
_ID_NAME = re.compile(
    r"(^|_)(id|key|uuid|guid|index|idx)$|^id($|_)|passengerid|customerid|orderid",
    re.I,
)


def is_identifier_like(col: dict, n_rows: int) -> bool:
    if col.get("semantic_type") == "identifier":
        return True
    if _ID_NAME.search(col.get("column_name", "")):
        return True
    return (
        "int" in str(col.get("pandas_dtype", ""))
        and n_rows >= 20
        and col.get("unique_values") == n_rows
        and col.get("null_count") == 0
    )


def score_target(col: dict, n_rows: int):
    name = col.get("column_name", "").lower()
    sem = col.get("semantic_type", "")
    uniq = col.get("unique_values", 0)
    if is_identifier_like(col, n_rows) or sem in ("datetime", "text", "identifier"):
        return None
    score, reasons = 0.0, []
    toks = set(re.split(r"[^a-z0-9]+", name))
    if name in _BINARY_NAMES or toks & _BINARY_NAMES:
        score += 4
        reasons.append("column name looks like a target/label")
    if sem == "boolean":
        score += 3
        reasons.append("binary (two-value) column")
    if sem == "numeric":
        for i, k in enumerate(_REG_PRIORITY):
            if k in name:
                score += 3 + (len(_REG_PRIORITY) - i) * 0.05
                reasons.append(f"name contains '{k}'")
                break
    if sem == "categorical" and 2 <= uniq <= 10:
        score += 1
        reasons.append(f"{uniq} classes")
    if col.get("null_percentage", 0) > 30:
        score -= 2
        reasons.append("many missing values")
    if score < 3:
        return None
    task = "Regression" if sem == "numeric" else "Classification"
    return {
        "column": col["column_name"],
        "task": task,
        "score": round(score, 2),
        "reasons": reasons,
    }


def rank_targets(schema: list[dict], n_rows: int, top: int = 3):
    ranked = [t for c in schema if (t := score_target(c, n_rows))]
    if ranked:
        return sorted(ranked, key=lambda t: -t["score"])[:top]
    low_cats = [
        c for c in schema
        if c.get("semantic_type") == "categorical"
        and 2 <= c.get("unique_values", 0) <= 10
        and not is_identifier_like(c, n_rows)
        and (c.get("null_percentage") or 0) <= 30
    ]
    if len(low_cats) == 1:
        c = low_cats[0]
        return [{
            "column": c["column_name"],
            "task": "Classification",
            "score": 1.0,
            "confidence": "low",
            "reasons": [
                f"{c.get('unique_values', 0)} classes",
                "low confidence (only low-cardinality categorical column)",
            ],
        }]
    return []


def _usable_feature(c: dict, n_rows: int) -> bool:
    if c.get("semantic_type") != "categorical":
        return True
    if (c.get("null_percentage") or 0) > 50:
        return False
    if n_rows > 0 and (c.get("unique_values") or 0) / n_rows > 0.5:
        return False
    return True


def feature_columns(schema: list[dict], n_rows: int, exclude=()):
    excl = set(exclude)
    return [
        c["column_name"]
        for c in schema
        if c.get("semantic_type") in ("numeric", "categorical", "boolean")
        and not is_identifier_like(c, n_rows)
        and _usable_feature(c, n_rows)
        and c["column_name"] not in excl
    ]
