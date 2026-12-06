import os
import re
import secrets
import threading
import uuid
import structlog
import asyncio
import json
from typing import Dict, List, Any, Literal
from fastapi import APIRouter, BackgroundTasks, Depends, Form, UploadFile, File, WebSocket, WebSocketDisconnect, HTTPException, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
import pandas as pd
import redis.asyncio as aioredis

from app.core.auth import current_owner, owner_from_token
from app.core.config import ALLOWED_ORIGINS
from app.core.rate_limit import per_owner, per_ip
from app.core.upload_guard import save_upload_capped, check_xlsx_zip, safe_display_name
from app.workers.pipeline import process_dataset
from app.core.dataset_store import DatasetStore
from app.agents.cleaning_agent import CleaningAgent
from app.agents.schema_agent import SchemaAgent
from app.agents.eda_agent import EDAAgent
from app.agents.ml_agent import MLAgent
from app.agents.llm_agent import LLMAgent
from app.agents.visualization_agent import VisualizationAgent
from app.core.report_builder import ReportBuilder

logger = structlog.get_logger()
router = APIRouter()

MAX_EXPLAIN_BYTES = 50_000

REDIS_URL = os.getenv("REDIS_URL")
if not REDIS_URL:
    raise RuntimeError(
        "REDIS_URL environment variable is required. Configure Upstash Redis before starting SAAR AI."
    )


SAFE_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; img-src data:",
    "Cache-Control": "no-store",
}


def _disposition(name: str) -> str:
    return f'attachment; filename="{safe_display_name(name)}"'


_NUM = re.compile(r"^[+-]?(\d+\.?\d*|\.\d+)([eE][+-]?\d+)?$")
_RISKY = ("=", "+", "-", "@", "\t", "\r")
_INTERNAL_KEYS = {"owner", "file_path", "original_path"}


def _sanitize_json_floats(obj: Any) -> Any:
    import math
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, dict):
        return {k: _sanitize_json_floats(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_sanitize_json_floats(v) for v in obj]
    return obj


def public_dataset(ds: dict) -> dict:
    """Strip server-internal keys and non-finite floats from dataset payloads returned to clients."""
    return _sanitize_json_floats({k: v for k, v in ds.items() if k not in _INTERNAL_KEYS})


def neutralize_formulas(df: pd.DataFrame) -> pd.DataFrame:
    """Prefix formula-like string cells with an apostrophe, leaving plain numbers intact."""
    out = df.copy()
    for c in out.select_dtypes(include=["object", "string"]).columns:
        out[c] = out[c].map(
            lambda v: "'" + v if isinstance(v, str) and v[:1] in _RISKY and not _NUM.match(v) else v
        )
    return out


_JOBS = threading.BoundedSemaphore(int(os.getenv("MAX_CONCURRENT_JOBS", "2")))
TMP_DIR = "/tmp/saar_ai_uploads"


def _run_job(path: str, owner: str, dataset_id: str, use_ai: bool = True, sheet: str | None = None) -> None:
    with _JOBS:
        try:
            process_dataset(path, owner, dataset_id, use_ai=use_ai, sheet=sheet)
        except Exception as e:
            logger.error("job_crashed", dataset_id=dataset_id, error=repr(e))
            try:
                DatasetStore.update_dataset(
                    dataset_id,
                    {
                        "status": "failed",
                        "failed_step": "pipeline",
                        "validation_message": "An unexpected server error occurred.",
                    },
                )
            except KeyError:
                pass


class CleanOp(BaseModel):
    type: Literal["drop_duplicates", "drop_columns", "impute_missing", "handle_outliers", "cast_types"]
    column: str | None = Field(None, max_length=200)
    columns: list[str] = Field(default_factory=list, max_length=200)
    strategy: Literal["mean", "median", "mode", "value"] = "median"
    fill_value: str | float | int | None = None
    target_type: Literal["numeric", "categorical", "datetime"] | None = None


class CleanRequest(BaseModel):
    operations: list[CleanOp] = Field(default_factory=list, max_length=100)


class ExplainRequest(BaseModel):
    type: Literal[
        "recommendation",
        "chart",
        "statistical_test",
        "executive_summary",
        "quality_score",
        "insight",
        "report",
    ]
    level: Literal["beginner", "intermediate", "expert"] = "intermediate"
    payload: dict
    dataset_id: str = Field(min_length=36, max_length=36)


@router.post("/session", dependencies=[Depends(per_ip("session", 60, 3600))])
async def create_session():
    """Issue an unguessable session bearer token."""
    return {"token": secrets.token_urlsafe(32)}


@router.post("/upload", status_code=202, dependencies=[Depends(per_owner("upload", 10, 3600))])
async def upload_dataset(
    background: BackgroundTasks,
    file: UploadFile = File(...),
    use_ai: bool = Form(default=True),
    sheet: str | None = Form(default=None),
    owner: str = Depends(current_owner),
):
    """
    Streams upload with size/zip-bomb guards, registers it in DatasetStore,
    and schedules processing in the background (returns 202).
    """
    display = safe_display_name(file.filename or "dataset.csv")
    ext = os.path.splitext(file.filename or "")[1].lower()
    if ext not in {".csv", ".xlsx"}:
        raise HTTPException(status_code=400, detail="Only .csv and .xlsx files are supported.")

    logger.info("api_upload_start", filename=display, owner=owner)
    os.makedirs(TMP_DIR, exist_ok=True)
    tmp = os.path.join(TMP_DIR, f"{uuid.uuid4()}{ext}")

    try:
        await save_upload_capped(file, tmp)
        if ext == ".xlsx":
            check_xlsx_zip(tmp)
        dataset_id = DatasetStore.register_dataset(display, tmp, owner, use_ai=use_ai)
    finally:
        if os.path.exists(tmp):
            try:
                os.remove(tmp)
            except Exception:
                pass

    dataset = DatasetStore.get_dataset(dataset_id, owner)
    if not dataset:
        raise HTTPException(status_code=500, detail="Failed to register dataset.")

    background.add_task(_run_job, dataset["file_path"], owner, dataset_id, use_ai, sheet)
    return {"status": "processing", "dataset_id": dataset_id, "filename": display}

@router.get("/datasets")
def list_datasets(owner: str = Depends(current_owner)):
    """
    Returns list of uploaded datasets owned by the current session.
    """
    return [public_dataset(d) for d in DatasetStore.list_for_owner(owner)]


@router.delete("/datasets", status_code=204, dependencies=[Depends(per_owner("delete", 60, 3600))])
def delete_all_datasets(owner: str = Depends(current_owner)):
    """Deletes all datasets owned by the current session."""
    DatasetStore.delete_all_for_owner(owner)

@router.get("/datasets/{dataset_id}")
def get_dataset_details(dataset_id: str, owner: str = Depends(current_owner)):
    """
    Returns all metadata and profile results for a dataset.
    """
    dataset = DatasetStore.get_dataset(dataset_id, owner)
    if not dataset:
        raise HTTPException(status_code=404, detail="Dataset not found")
    return public_dataset(dataset)

@router.get("/datasets/{dataset_id}/preview", dependencies=[Depends(per_owner("preview", 300, 3600))])
def get_dataset_preview(dataset_id: str, owner: str = Depends(current_owner)):
    """
    Returns the first 100 rows of the dataset as a list of dictionaries for table preview.
    """
    try:
        df = DatasetStore.get_dataframe(dataset_id, owner)
        # Select first 100 rows
        preview_df = df.head(100)
        # Handle non-JSON serializable values like NaN
        preview_df = preview_df.replace({pd.NA: None, float('nan'): None})
        
        return {
            "columns": df.columns.tolist(),
            "data": preview_df.to_dict(orient="records"),
            "total_rows": len(df)
        }
    except KeyError:
        raise HTTPException(status_code=404, detail="Dataset not found")
    except Exception as e:
        logger.error("preview_failed", dataset_id=dataset_id, error=str(e))
        raise HTTPException(status_code=500, detail="Failed to load dataset preview.")

@router.post("/datasets/{dataset_id}/clean", dependencies=[Depends(per_owner("clean", 20, 3600))])
def clean_dataset(dataset_id: str, body: CleanRequest, owner: str = Depends(current_owner)):
    """
    Applies selected cleaning operations, re-runs statistical profiling,
    saves the cleaned dataset, and updates the registry.
    """
    logger.info("api_clean_dataset_start", dataset_id=dataset_id, owner=owner)
    
    dataset = DatasetStore.get_dataset(dataset_id, owner)
    if not dataset:
        raise HTTPException(status_code=404, detail="Dataset not found")
        
    operations = [o.model_dump() for o in body.operations]
    if not operations:
        return public_dataset(dataset)
        
    try:
        # Load df
        df = DatasetStore.get_dataframe(dataset_id, owner)
        
        # Apply cleaning ops
        cleaner = CleaningAgent()
        cleaned_df = cleaner.apply_operations(df, operations)
        
        # Re-run profiles
        schema_res = SchemaAgent(cleaned_df).execute()
        if schema_res["status"] == "failed":
            raise HTTPException(status_code=500, detail=f"Schema inference failed: {schema_res.get('reason')}")
            
        eda_res = EDAAgent(cleaned_df).execute()
        if eda_res["status"] == "failed":
            raise HTTPException(status_code=500, detail=f"EDA calculation failed: {eda_res.get('reason')}")
            
        # Re-detect issues
        cleaning_rec = cleaner.detect_issues(schema_res.get("schema", []), eda_res)
        
        # Re-run ML recommendation
        ml_res = MLAgent(schema_res, eda_res).execute()
        
        # Re-run visualizations
        viz_res = VisualizationAgent(cleaned_df, schema_res.get("schema", []), eda_res).execute()
        viz_charts = viz_res.get("recommended_charts", []) if viz_res["status"] == "success" else []
        
        # Re-run LLM insights (honouring dataset's use_ai preference)
        use_ai = bool(dataset.get("use_ai", True))
        llm_res = LLMAgent(schema_res, eda_res, ml_res, use_ai=use_ai).execute()
        
        # Save dataframe
        DatasetStore.save_dataframe(dataset_id, cleaned_df, owner)
        
        # Record cleaning operation history
        history = dataset.get("cleaning_history", [])
        history.append({
            "timestamp": pd.Timestamp.now().isoformat(),
            "operations": operations
        })
        
        # Update registry
        DatasetStore.update_dataset(dataset_id, {
            "rows_count": len(cleaned_df),
            "columns_count": len(cleaned_df.columns),
            "missing_values_count": int(cleaned_df.isnull().sum().sum()),
            "duplicates_count": int(cleaned_df.duplicated().sum()),
            "schema": schema_res.get("schema", []),
            "eda": eda_res,
            "cleaning_recommendations": cleaning_rec,
            "cleaning_history": history,
            "ml_recommendations": ml_res,
            "visualizations": viz_charts,
            "ai_insights": llm_res
        })
        
        updated_dataset = DatasetStore.get_dataset(dataset_id, owner)
        return public_dataset(updated_dataset)
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error("cleaning_endpoint_failed", dataset_id=dataset_id, error=str(e))
        raise HTTPException(status_code=500, detail="Failed to apply cleaning operations.")

@router.delete("/datasets/{dataset_id}", status_code=204, dependencies=[Depends(per_owner("delete", 60, 3600))])
def delete_dataset(dataset_id: str, owner: str = Depends(current_owner)):
    """Deletes a dataset and its physical files."""
    if not DatasetStore.delete(dataset_id, owner):
        raise HTTPException(status_code=404, detail="Dataset not found")


@router.post("/datasets/{dataset_id}/reset", dependencies=[Depends(per_owner("reset", 10, 3600))])
def reset_dataset(dataset_id: str, owner: str = Depends(current_owner)):
    """Restores working copy from immutable original and re-runs the pipeline."""
    ds = DatasetStore.reset_to_original(dataset_id, owner)
    if not ds:
        raise HTTPException(status_code=404, detail="Dataset not found")
    with _JOBS:
        process_dataset(
            ds["original_path"],
            owner,
            dataset_id,
            use_ai=bool(ds.get("use_ai", True)),
            sheet=ds.get("active_sheet"),
        )
    updated = DatasetStore.get_dataset(dataset_id, owner)
    return public_dataset(updated)


@router.get("/datasets/{dataset_id}/download", dependencies=[Depends(per_owner("download", 60, 3600))])
def download_dataset(
    dataset_id: str,
    version: Literal["cleaned", "original"] = "cleaned",
    safe_export: bool = True,
    owner: str = Depends(current_owner),
):
    """
    Downloads the cleaned or original dataset file.
    When safe_export=True (default), neutralizes spreadsheet formula cells.
    """
    dataset = DatasetStore.get_dataset(dataset_id, owner)
    if not dataset:
        raise HTTPException(status_code=404, detail="Dataset not found")
    
    file_path = dataset.get("original_path") if version == "original" else dataset.get("file_path")
    filename = safe_display_name(dataset.get("filename", "dataset.csv"))
    
    if not file_path or not os.path.exists(file_path):
        raise HTTPException(status_code=404, detail="Physical file not found")

    if version == "original":
        return FileResponse(file_path, filename=filename, media_type="application/octet-stream")

    fmt = dataset.get("working_format") or dataset.get("format", "csv")
    out_name = os.path.splitext(filename)[0] + ".csv" if fmt == "csv" else filename

    if safe_export:
        import io
        lz = dataset.get("leading_zero_columns") or []
        dtype_map = {c: str for c in lz} if lz else None
        df = pd.read_csv(file_path, encoding="utf-8", dtype=dtype_map) if fmt == "csv" else pd.read_excel(file_path, engine="openpyxl")
        safe_df = neutralize_formulas(df)
        if fmt == "csv":
            return Response(
                content=safe_df.to_csv(index=False).encode("utf-8"),
                media_type="text/csv",
                headers={"Content-Disposition": _disposition(out_name), "X-Content-Type-Options": "nosniff"},
            )
        buf = io.BytesIO()
        safe_df.to_excel(buf, index=False, engine="openpyxl")
        return Response(
            content=buf.getvalue(),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": _disposition(out_name), "X-Content-Type-Options": "nosniff"},
        )

    return FileResponse(file_path, filename=out_name, media_type="application/octet-stream")

@router.get("/datasets/{dataset_id}/report", dependencies=[Depends(per_owner("report", 30, 3600))])
def get_dataset_report(dataset_id: str, format: str = "html", report_type: str = "technical", owner: str = Depends(current_owner)):
    """
    Generates and returns the analytical report in HTML, PDF, Markdown, or JSON.
    """
    dataset = DatasetStore.get_dataset(dataset_id, owner)
    if not dataset:
        raise HTTPException(status_code=404, detail="Dataset not found")
        
    fmt = format.lower().strip()
    rtype = report_type.lower().strip()
    if rtype not in ("technical", "executive"):
        rtype = "technical"
        
    filename = dataset.get("filename", "dataset")
    base_name = os.path.splitext(filename)[0]
    
    from app.core.reports.data_compiler import compile_report_data, generate_filename
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc)
    
    out_filename = generate_filename(base_name, rtype, fmt, now)
    
    if fmt == "html":
        from app.core.reports.html_renderer import render_technical, render_executive
        data = compile_report_data(dataset, rtype)
        html_content = render_executive(data) if rtype == "executive" else render_technical(data)
        return Response(
            content=html_content,
            media_type="text/html",
            headers={"Content-Disposition": _disposition(out_filename), **SAFE_HEADERS},
        )
    elif fmt == "pdf":
        from app.core.reports.pdf_renderer import render_technical, render_executive
        data = compile_report_data(dataset, rtype)
        pdf_bytes = render_executive(data) if rtype == "executive" else render_technical(data)
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": _disposition(out_filename), **SAFE_HEADERS},
        )
    elif fmt in ("markdown", "md"):
        from app.core.reports.markdown_renderer import render_technical, render_executive
        data = compile_report_data(dataset, rtype)
        md_content = render_executive(data) if rtype == "executive" else render_technical(data)
        return Response(
            content=md_content,
            media_type="text/markdown",
            headers={"Content-Disposition": _disposition(out_filename), **SAFE_HEADERS},
        )
    elif fmt == "json":
        from app.core.reports.json_renderer import render_json
        data = compile_report_data(dataset, rtype)
        json_content = render_json(data)
        return Response(
            content=json_content,
            media_type="application/json",
            headers={"Content-Disposition": _disposition(out_filename), **SAFE_HEADERS},
        )
    else:
        raise HTTPException(status_code=400, detail="Invalid format. Supported formats are html, pdf, markdown, json.")

@router.post("/ai/explain", dependencies=[Depends(per_owner("explain", 30, 3600))])
def explain_insight(body: ExplainRequest, owner: str = Depends(current_owner)):
    """
    On-demand AI explanation endpoint scoped to an owned dataset_id.
    """
    if len(json.dumps(body.payload)) > MAX_EXPLAIN_BYTES:
        raise HTTPException(status_code=413, detail="Payload too large")

    ds = DatasetStore.get_dataset(body.dataset_id, owner)
    if not ds:
        raise HTTPException(status_code=404, detail="Dataset not found")

    try:
        from app.services.ai.explanation_service import ExplanationService
        use_ai = bool(ds.get("use_ai", True))
        result = ExplanationService.explain(
            body.type, body.level, body.payload, body.dataset_id, use_ai=use_ai
        )
        return result
    except Exception as e:
        logger.error("ai_explain_endpoint_failed", error=str(e))
        raise HTTPException(status_code=500, detail="Failed to generate AI explanation.")


_WS_CONNS: dict[str, int] = {}
MAX_WS_PER_OWNER = 3


@router.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    """
    Authenticated WebSocket endpoint for the Live Analysis Timeline.
    Validates origin, authenticates via first JSON message {token},
    enforces MAX_WS_PER_OWNER, and subscribes to Redis Pub/Sub.
    """
    origin = websocket.headers.get("origin")
    if origin not in ALLOWED_ORIGINS:
        await websocket.close(code=4403)
        return

    await websocket.accept()
    try:
        msg = await asyncio.wait_for(websocket.receive_json(), timeout=5)
        owner = owner_from_token(str(msg.get("token", "")))
    except Exception:
        await websocket.close(code=4401)
        return

    if _WS_CONNS.get(owner, 0) >= MAX_WS_PER_OWNER:
        await websocket.close(code=4429)
        return
    _WS_CONNS[owner] = _WS_CONNS.get(owner, 0) + 1

    logger.info("ws_client_connected", owner=owner)

    pubsub = None
    redis_client = None
    redis_task = None
    try:
        try:
            redis_client = aioredis.Redis.from_url(REDIS_URL, decode_responses=True)
            pubsub = redis_client.pubsub()
            await pubsub.subscribe(f"saar_channel_{owner}")
            logger.info("ws_redis_subscribed", channel=f"saar_channel_{owner}")
        except Exception as e:
            logger.error("ws_redis_connection_failed", error=str(e))
            await websocket.close(code=1011)
            return

        async def listen_redis():
            try:
                while True:
                    message = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
                    if message and message["type"] == "message":
                        data = message["data"] if isinstance(message["data"], str) else message["data"].decode("utf-8")
                        await websocket.send_text(data)
                    await asyncio.sleep(0.01)
            except asyncio.CancelledError:
                pass
            except Exception as e:
                logger.error("ws_listen_redis_error", error=str(e))

        redis_task = asyncio.create_task(listen_redis())

        try:
            while True:
                data = await asyncio.wait_for(websocket.receive_text(), timeout=300)
                if data == "ping":
                    await websocket.send_text("pong")
        except (WebSocketDisconnect, asyncio.TimeoutError):
            logger.info("ws_client_disconnected", owner=owner)
    finally:
        if redis_task:
            redis_task.cancel()
        if pubsub:
            await pubsub.unsubscribe(f"saar_channel_{owner}")
            await pubsub.close()
        if redis_client:
            await redis_client.aclose()
        _WS_CONNS[owner] -= 1
        if _WS_CONNS[owner] <= 0:
            _WS_CONNS.pop(owner, None)
