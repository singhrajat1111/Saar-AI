import json
import os
import shutil
import sqlite3
import time
import uuid
from typing import Any, Dict, List, Optional

import pandas as pd
import structlog

logger = structlog.get_logger()

DEFAULT_STORAGE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../../storage"))
STORAGE_DIR = os.path.abspath(os.getenv("SAAR_STORAGE_DIR", DEFAULT_STORAGE_DIR))
DB_PATH = os.path.join(STORAGE_DIR, "saar.db")

os.makedirs(STORAGE_DIR, exist_ok=True)


def _conn() -> sqlite3.Connection:
    c = sqlite3.connect(DB_PATH, timeout=10, isolation_level=None)
    c.row_factory = sqlite3.Row
    c.execute("PRAGMA journal_mode=WAL")
    return c


with _conn() as _init_conn:
    _init_conn.execute(
        """CREATE TABLE IF NOT EXISTS datasets(
            id TEXT PRIMARY KEY,
            owner TEXT NOT NULL,
            created_at REAL NOT NULL,
            data TEXT NOT NULL
        )"""
    )
    _init_conn.execute("CREATE INDEX IF NOT EXISTS ix_datasets_owner ON datasets(owner)")


class DatasetStore:
    """
    Manages the physical files (immutable original + mutable working copy)
    and SQLite WAL metadata registry for uploaded datasets.
    """

    @classmethod
    def register_dataset(cls, filename: str, file_path: str, owner: str, use_ai: bool = True) -> str:
        """
        Generates a unique dataset_id, stores an immutable original copy and a
        working copy, and inserts the metadata row into SQLite.
        """
        dataset_id = str(uuid.uuid4())
        ext = os.path.splitext(filename)[1].lower()
        orig = os.path.join(STORAGE_DIR, f"{dataset_id}.orig{ext}")
        work = os.path.join(STORAGE_DIR, f"{dataset_id}{ext}")

        shutil.copy2(file_path, orig)
        shutil.copy2(file_path, work)

        data = {
            "id": dataset_id,
            "owner": owner,
            "use_ai": use_ai,
            "filename": filename,
            "file_path": work,
            "original_path": orig,
            "format": ext.lstrip("."),
            "status": "upload_completed",
            "metadata": {},
            "schema": {},
            "eda": {},
            "cleaning_history": [],
            "ml_recommendations": {},
            "ai_insights": {},
        }
        c = _conn()
        try:
            c.execute(
                "INSERT INTO datasets(id, owner, created_at, data) VALUES (?, ?, ?, ?)",
                (dataset_id, owner, time.time(), json.dumps(data)),
            )
        finally:
            c.close()
        logger.info("dataset_registered", dataset_id=dataset_id, filename=filename)
        return dataset_id

    @classmethod
    def update_dataset(cls, dataset_id: str, update_dict: Dict[str, Any]) -> None:
        """
        Transactionally merges update_dict into the dataset's JSON metadata.
        """
        c = _conn()
        try:
            c.execute("BEGIN IMMEDIATE")
            row = c.execute("SELECT data FROM datasets WHERE id=?", (dataset_id,)).fetchone()
            if not row:
                c.execute("ROLLBACK")
                raise KeyError(f"Dataset {dataset_id} not found in registry.")
            data = json.loads(row["data"])
            data.update(update_dict)
            c.execute("UPDATE datasets SET data=? WHERE id=?", (json.dumps(data), dataset_id))
            c.execute("COMMIT")
        except Exception:
            try:
                c.execute("ROLLBACK")
            except Exception:
                pass
            raise
        finally:
            c.close()
        logger.debug("dataset_updated", dataset_id=dataset_id, keys=list(update_dict.keys()))

    @classmethod
    def get_dataset(cls, dataset_id: str, owner: Optional[str] = None) -> Optional[Dict[str, Any]]:
        """
        Retrieves registry entry for a dataset, enforcing owner isolation if owner is provided.
        """
        c = _conn()
        try:
            row = c.execute("SELECT owner, data FROM datasets WHERE id=?", (dataset_id,)).fetchone()
        finally:
            c.close()
        if not row or (owner is not None and row["owner"] != owner):
            return None
        return json.loads(row["data"])

    @classmethod
    def list_for_owner(cls, owner: str) -> List[Dict[str, Any]]:
        """
        Retrieves all registered datasets belonging to the given owner.
        """
        c = _conn()
        try:
            rows = c.execute(
                "SELECT data FROM datasets WHERE owner=? ORDER BY created_at DESC",
                (owner,),
            ).fetchall()
        finally:
            c.close()
        return [json.loads(r["data"]) for r in rows]

    @classmethod
    def get_dataframe(cls, dataset_id: str, owner: Optional[str] = None) -> pd.DataFrame:
        """
        Reads the working dataset file into a Pandas DataFrame.
        """
        meta = cls.get_dataset(dataset_id, owner)
        if not meta:
            raise KeyError(f"Dataset {dataset_id} not found.")

        file_path = meta["file_path"]
        fmt = meta.get("working_format") or meta["format"]

        if fmt == "csv":
            lz = meta.get("leading_zero_columns") or []
            dtype_map = {c: str for c in lz} if lz else None
            return pd.read_csv(file_path, encoding="utf-8", dtype=dtype_map)
        elif fmt == "xlsx":
            return pd.read_excel(file_path, engine="openpyxl")
        else:
            raise ValueError(f"Unsupported format: {fmt}")

    @classmethod
    def write_working_copy(cls, dataset_id: str, df: pd.DataFrame) -> None:
        """Normalize the working copy to UTF-8 comma-delimited CSV atomically."""
        ds = cls.get_dataset(dataset_id)
        if not ds:
            raise KeyError(f"Dataset {dataset_id} not found.")
        base = os.path.splitext(ds["file_path"])[0]
        work = base + ".csv"
        tmp = work + ".tmp"
        df.to_csv(tmp, index=False, encoding="utf-8")
        os.replace(tmp, work)
        cls.update_dataset(dataset_id, {"file_path": work, "working_format": "csv"})

    @classmethod
    def save_dataframe(cls, dataset_id: str, df: pd.DataFrame, owner: Optional[str] = None) -> None:
        """
        Saves a modified Pandas DataFrame to the working file (never overwrites original_path).
        """
        meta = cls.get_dataset(dataset_id, owner)
        if not meta:
            raise KeyError(f"Dataset {dataset_id} not found.")

        file_path = meta["file_path"]
        fmt = meta.get("working_format") or meta["format"]

        if fmt == "csv":
            tmp = file_path + ".tmp"
            df.to_csv(tmp, index=False, encoding="utf-8")
            os.replace(tmp, file_path)
        elif fmt == "xlsx":
            df.to_excel(file_path, index=False, engine="openpyxl")
        else:
            raise ValueError(f"Unsupported format: {fmt}")

        logger.info("dataframe_saved", dataset_id=dataset_id)

    @classmethod
    def reset_to_original(cls, dataset_id: str, owner: str) -> Optional[Dict[str, Any]]:
        """
        Restores the working copy from the immutable original_path and clears cleaning_history.
        """
        meta = cls.get_dataset(dataset_id, owner)
        if not meta:
            return None
        orig = meta.get("original_path")
        work = meta.get("file_path")
        if not orig or not work or not os.path.exists(orig):
            return None
        shutil.copy2(orig, work)
        cls.update_dataset(dataset_id, {"cleaning_history": []})
        return cls.get_dataset(dataset_id, owner)

    @classmethod
    def delete(cls, dataset_id: str, owner: str) -> bool:
        """
        Deletes physical files and database row for a dataset owned by owner.
        """
        ds = cls.get_dataset(dataset_id, owner)
        if not ds:
            return False
        for p in (ds.get("file_path"), ds.get("original_path")):
            if p and os.path.exists(p):
                try:
                    os.remove(p)
                except Exception as e:
                    logger.warning("file_delete_failed", path=p, error=str(e))
        c = _conn()
        try:
            c.execute("DELETE FROM datasets WHERE id=?", (dataset_id,))
        finally:
            c.close()
        logger.info("dataset_deleted", dataset_id=dataset_id)
        return True

    @classmethod
    def delete_all_for_owner(cls, owner: str) -> int:
        """
        Deletes all datasets and physical files belonging to owner.
        """
        c = _conn()
        try:
            rows = c.execute("SELECT id FROM datasets WHERE owner=?", (owner,)).fetchall()
        finally:
            c.close()
        return sum(1 for r in rows if cls.delete(r["id"], owner))

    @classmethod
    def purge_older_than(cls, hours: int) -> int:
        """
        Deletes all datasets older than `hours` hours.
        """
        cutoff = time.time() - hours * 3600
        c = _conn()
        try:
            rows = c.execute(
                "SELECT id, owner FROM datasets WHERE created_at < ?",
                (cutoff,),
            ).fetchall()
        finally:
            c.close()
        deleted = 0
        for r in rows:
            if cls.delete(r["id"], r["owner"]):
                deleted += 1
        if deleted:
            logger.info("retention_purge_completed", deleted=deleted, hours=hours)
        return deleted
