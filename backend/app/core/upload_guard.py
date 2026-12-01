import os
import re
import unicodedata
import zipfile
from fastapi import HTTPException, UploadFile

MAX_UPLOAD_BYTES = int(os.getenv("MAX_UPLOAD_MB", "25")) * 1024 * 1024
MAX_ROWS = 500_000
MAX_COLS = 500


async def save_upload_capped(file: UploadFile, dest: str) -> int:
    """Stream upload to disk, aborting with 413 as soon as MAX_UPLOAD_BYTES is exceeded."""
    written = 0
    with open(dest, "wb") as out:
        while chunk := await file.read(1024 * 1024):
            written += len(chunk)
            if written > MAX_UPLOAD_BYTES:
                out.close()
                if os.path.exists(dest):
                    os.remove(dest)
                raise HTTPException(
                    status_code=413,
                    detail=f"File exceeds {MAX_UPLOAD_BYTES // (1024 * 1024)} MB limit.",
                )
            out.write(chunk)
    return written


def check_xlsx_zip(
    path: str, max_uncompressed: int = 200 * 1024 * 1024, max_ratio: int = 100
) -> None:
    """Reject malformed .xlsx archives or zip bombs before openpyxl parses them."""
    try:
        with zipfile.ZipFile(path) as z:
            infos = z.infolist()
            total = sum(i.file_size for i in infos)
            comp = sum(i.compress_size for i in infos) or 1
    except zipfile.BadZipFile:
        raise HTTPException(status_code=400, detail="Not a valid .xlsx file.")
    if total > max_uncompressed or total / comp > max_ratio:
        raise HTTPException(
            status_code=400, detail="Spreadsheet expands too much and was rejected."
        )


def safe_display_name(name: str) -> str:
    """Sanitize a user-supplied filename to a safe ASCII display name."""
    base = os.path.basename((name or "").replace("\\", "/"))
    stem, ext = os.path.splitext(base)
    stem = unicodedata.normalize("NFKD", stem).encode("ascii", "ignore").decode()
    stem = re.sub(r"[^A-Za-z0-9._ -]", "_", stem).strip(" .")[:80] or "dataset"
    ext = ext.lower() if ext.lower() in {".csv", ".xlsx"} else ""
    return stem + ext
