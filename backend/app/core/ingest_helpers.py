import csv
import re
import pandas as pd

_DATE_FORMATS = [
    "%Y-%m-%d",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%dT%H:%M:%S",
    "%Y/%m/%d",
    "%d/%m/%Y",
    "%m/%d/%Y",
    "%d-%m-%Y",
    "%m-%d-%Y",
    "%d.%m.%Y",
    "%d %b %Y",
    "%b %d, %Y",
    "%d/%m/%Y %H:%M",
    "%m/%d/%Y %H:%M",
]


def infer_datetime_format(series: pd.Series, min_ratio: float = 0.95, sample: int = 1000):
    """Return (format|None, ambiguous). One format for the whole column, never per-element guessing."""
    s = series.dropna().astype(str).str.strip()
    s = s[s != ""].head(sample)
    if len(s) < 3:
        return None, False
    hits = []
    for fmt in _DATE_FORMATS:
        ratio = pd.to_datetime(s, format=fmt, errors="coerce").notna().mean()
        if ratio >= min_ratio:
            hits.append((fmt, ratio))
    if not hits:
        return None, False
    best = max(r for _, r in hits)
    top = [f for f, r in hits if r == best]
    if len(top) == 1:
        return top[0], False
    iso = [f for f in top if f.startswith("%Y")]
    if iso:
        return iso[0], False
    return top[0], True  # day-first listed before month-first; caller emits AMBIGUOUS_DATE_FORMAT


def parse_datetime_column(series: pd.Series):
    fmt, ambiguous = infer_datetime_format(series)
    if fmt is None:
        return None, None, False
    return (
        pd.to_datetime(series.astype("string").str.strip(), format=fmt, errors="coerce"),
        fmt,
        ambiguous,
    )


def sniff_delimiter(text_sample: str, candidates=(",", ";", "\t", "|")) -> str:
    lines = [line for line in text_sample.splitlines() if line.strip()][:50]
    best, best_score = ",", 0.0
    for d in candidates:
        try:
            counts = [len(r) for r in csv.reader(lines, delimiter=d)]
        except csv.Error:
            continue
        if not counts:
            continue
        mode = max(set(counts), key=counts.count)
        if mode < 2:
            continue
        score = (counts.count(mode) / len(counts)) * mode
        if score > best_score:
            best, best_score = d, score
    return best


_DEC_COMMA = re.compile(r"^-?\d{1,3}(?:\.\d{3})*,\d+$|^-?\d+,\d+$")
_DEC_DOT = re.compile(r"^-?\d+\.\d+$")
_THOUSANDS_DOT = re.compile(r"^-?\d{1,3}(?:\.\d{3})+,\d+$")


def sniff_decimal(text_sample: str, delimiter: str) -> str:
    if delimiter == ",":
        return "."
    comma = dot = 0
    for row in csv.reader(text_sample.splitlines()[1:60], delimiter=delimiter):
        for v in row:
            v = v.strip()
            comma += bool(_DEC_COMMA.match(v))
            dot += bool(_DEC_DOT.match(v))
    return "," if comma and not dot else "."


def sniff_thousands(text_sample: str, delimiter: str, decimal: str) -> str | None:
    if decimal != "," or delimiter == ".":
        return None
    for row in csv.reader(text_sample.splitlines()[1:60], delimiter=delimiter):
        for v in row:
            if _THOUSANDS_DOT.match(v.strip()):
                return "."
    return None


def leading_zero_columns(df_str: pd.DataFrame) -> list[str]:
    """df_str: first ~2000 rows read with dtype=str, keep_default_na=False."""
    out = []
    for c in df_str.columns:
        v = df_str[c][df_str[c] != ""]
        if len(v) and v.str.fullmatch(r"\d+").all() and v.str.fullmatch(r"0\d+").any():
            out.append(c)
    return out
