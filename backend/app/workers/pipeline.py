import os
import json
import redis
import pandas as pd
import structlog

from app.agents.validation_agent import ValidationAgent
from app.agents.schema_agent import SchemaAgent
from app.agents.eda_agent import EDAAgent
from app.agents.ml_agent import MLAgent
from app.agents.llm_agent import LLMAgent
from app.agents.cleaning_agent import CleaningAgent
from app.agents.visualization_agent import VisualizationAgent
from app.core.dataset_store import DatasetStore
from app.core.dataset_validator import ValidationErrorModel, ValidationCode, VALIDATOR_VERSION
from app.core.deadline import Deadline, JobTimeout

from typing import Optional, Dict, Any

logger = structlog.get_logger()
REDIS_URL = os.getenv("REDIS_URL")
if not REDIS_URL:
    raise RuntimeError(
        "REDIS_URL environment variable is required. Configure Upstash Redis before starting SAAR AI."
    )

_r = redis.Redis.from_url(REDIS_URL, decode_responses=True)
GENERIC_STEP_ERROR = "This analysis step failed. Please try a different file or retry."


def _fail(
    dataset_id: Optional[str],
    owner: str,
    step: str,
    code: str = "PIPELINE_STEP_FAILED",
    message: str = GENERIC_STEP_ERROR,
) -> Dict[str, Any]:
    broadcast_update(owner, step, "failed", message)
    if dataset_id:
        try:
            DatasetStore.update_dataset(
                dataset_id,
                {
                    "status": "failed",
                    "validation_failed": True,
                    "failed_step": step,
                    "validation_code": code,
                    "validation_message": message,
                    "failed_at": pd.Timestamp.now().isoformat(),
                },
            )
        except KeyError:
            pass
    return {"status": "failed", "step": step}


def broadcast_update(
    owner: str,
    step: str,
    status: str,
    message: str = "",
    type_: str = "timeline_update",
    results: Optional[dict] = None,
    extra: Optional[dict] = None,
):
    """
    Publishes a status message to the Redis Pub/Sub channel for the owner.
    Never ships full analysis results over pub/sub.
    """
    try:
        payload: Dict[str, Any] = {
            "type": type_,
            "step": step,
            "status": status,
            "message": message,
            "validation_duration_ms": None,
            "error_code": None,
            "validator_version": None,
        }
        if results is not None:
            payload["validation_duration_ms"] = results.get("validation_duration_ms")
            payload["error_code"] = results.get("error_code")
            payload["validator_version"] = results.get("validator_version")
            if "error_object" in results:
                payload["results"] = {"error_object": results["error_object"]}
        if extra:
            payload.update(extra)

        _r.publish(f"saar_channel_{owner}", json.dumps(payload))
        logger.info("broadcast_published", owner=owner, step=step, status=status)
    except JobTimeout:
        logger.warning("workflow_timeout", dataset_id=dataset_id)
        return _fail(dataset_id, owner, "Pipeline", code="JOB_TIMEOUT", message="Analysis exceeded the time limit.")
    except Exception as e:
        logger.error("broadcast_publish_failed", error=str(e))

def process_dataset(
    file_path: str,
    owner: str,
    dataset_id: Optional[str] = None,
    use_ai: bool = True,
    sheet: Optional[str] = None,
):
    """
    The Core Workflow Engine Pipeline.
    Chains the execution of all intelligent agents sequentially.
    """
    import time
    logger.info("workflow_started", file_path=file_path, dataset_id=dataset_id)
    deadline = Deadline()

    if dataset_id:
        DatasetStore.update_dataset(dataset_id, {"status": "processing"})
        
    try:
        deadline.check()
        # Determine format from file path extension
        ext = os.path.splitext(file_path)[1].lower()
        file_type = ext.replace(".", "")
        
        # 1. Validation
        broadcast_update(owner, "Validation", "processing")
        start_time = time.time()
        validation = ValidationAgent(file_path, file_type=file_type, sheet=sheet).execute()
        duration_ms = int((time.time() - start_time) * 1000)
        
        if validation["status"] == "failed":
            error_obj = validation.get("error_object")
            broadcast_update(
                owner, 
                "Validation", 
                "failed", 
                message=error_obj.get("message") if error_obj else "Validation failed",
                results={
                    "error_object": error_obj,
                    "validation_duration_ms": duration_ms,
                    "error_code": error_obj.get("code") if error_obj else None,
                    "validator_version": error_obj.get("version", VALIDATOR_VERSION) if error_obj else VALIDATOR_VERSION
                }
            )
            if dataset_id and error_obj:
                DatasetStore.update_dataset(dataset_id, {
                    "status": "failed",
                    "validation_failed": True,
                    "validation_code": error_obj.get("code"),
                    "validation_message": error_obj.get("message"),
                    "failed_step": "validation",
                    "failed_at": pd.Timestamp.now().isoformat(),
                    "validator_version": error_obj.get("version", VALIDATOR_VERSION),
                    "validation_duration_ms": duration_ms
                })
            return {"status": "failed", "step": "validation", "error_object": error_obj}
            
        broadcast_update(
            owner,
            "Validation",
            "completed",
            results={
                "validation_duration_ms": duration_ms,
                "error_code": None,
                "validator_version": VALIDATOR_VERSION,
            },
        )
        
        # Extract quality warnings and reuse parsed DataFrame from validation
        meta = validation.get("metadata", {})
        warnings = meta.get("warnings", [])
        delimiter = meta.get("delimiter", ",")
        decimal = meta.get("decimal", ".")
        lz_cols = meta.get("leading_zero_columns", [])
        sheet_names = meta.get("sheet_names")
        active_sheet = meta.get("active_sheet")
        df = meta.pop("dataframe", None)

        if df is None:
            if dataset_id:
                df = DatasetStore.get_dataframe(dataset_id)
            elif file_type == "csv":
                df = pd.read_csv(file_path)
            elif file_type == "xlsx":
                df = pd.read_excel(file_path, engine="openpyxl")
            else:
                raise ValueError(f"Unsupported file type: {file_type}")

        if dataset_id:
            DatasetStore.write_working_copy(dataset_id, df)
        
        # 2. Schema Detection
        deadline.check()
        broadcast_update(owner, "Schema Detection", "processing")
        schema = SchemaAgent(df).execute()
        if schema["status"] == "failed":
            return _fail(dataset_id, owner, "Schema Detection")
        for col_info in schema.get("schema", []):
            if col_info.get("datetime_ambiguous"):
                warnings.append({
                    "code": "AMBIGUOUS_DATE_FORMAT",
                    "column": col_info["column_name"],
                    "message": (
                        f"Dates in '{col_info['column_name']}' like 01/02/2023 are ambiguous; "
                        f"interpreted as day/month/year ({col_info.get('datetime_format')})."
                    ),
                    "severity": "warning",
                })
        broadcast_update(owner, "Schema Detection", "completed")
        
        # 3. EDA & Statistics
        deadline.check()
        broadcast_update(owner, "EDA & Statistics", "processing")
        eda = EDAAgent(df, deadline=deadline, schema_data=schema["schema"]).execute()
        if eda["status"] == "failed":
            return _fail(dataset_id, owner, "EDA & Statistics")
        broadcast_update(owner, "EDA & Statistics", "completed")
        
        # 3.5. Data Cleaning Detection
        deadline.check()
        broadcast_update(owner, "Cleaning", "processing")
        cleaning_rec = CleaningAgent().detect_issues(schema.get("schema", []), eda)
        broadcast_update(owner, "Cleaning", "completed")
        
        # 4. ML Recommendation
        deadline.check()
        broadcast_update(owner, "ML Recommendation", "processing")
        ml = MLAgent(schema, eda).execute()
        if ml["status"] == "failed":
            return _fail(dataset_id, owner, "ML Recommendation")
        broadcast_update(owner, "ML Recommendation", "completed")
        
        # 4.5. Visualization Recommendations
        deadline.check()
        broadcast_update(owner, "Visualizations", "processing")
        viz = VisualizationAgent(df, schema.get("schema", []), eda).execute()
        broadcast_update(owner, "Visualizations", "completed")
        
        # 5. LLM Prompting & Insight Generation
        deadline.check()
        broadcast_update(owner, "AI Insight Generation", "processing")
        llm = LLMAgent(schema, eda, ml, use_ai=use_ai).execute()
        if llm["status"] == "failed":
            return _fail(dataset_id, owner, "AI Insight Generation")
        
        # Inject Warnings into AI insights report object
        if isinstance(llm, dict):
            llm["dataset_warnings"] = warnings
            
        broadcast_update(owner, "AI Insight Generation", "completed")

        results = {
            "schema": schema.get("schema", []),
            "eda": eda,
            "cleaning_recommendations": cleaning_rec,
            "ml_recommendations": ml,
            "visualizations": viz.get("recommended_charts", []) if viz["status"] == "success" else [],
            "ai_insights": llm,
            "warnings": warnings
        }
        
        # Complete & Save to Registry
        if dataset_id:
            num_rows = len(df)
            num_cols = len(df.columns)
            missing_count = int(df.isnull().sum().sum())
            duplicates_count = int(df.duplicated().sum())
            
            DatasetStore.update_dataset(dataset_id, {
                "status": "completed",
                "rows_count": num_rows,
                "columns_count": num_cols,
                "missing_values_count": missing_count,
                "duplicates_count": duplicates_count,
                "schema": schema.get("schema", []),
                "eda": eda,
                "cleaning_recommendations": cleaning_rec,
                "ml_recommendations": ml,
                "visualizations": viz.get("recommended_charts", []) if viz["status"] == "success" else [],
                "ai_insights": llm,
                "warnings": warnings,
                "delimiter": delimiter,
                "decimal": decimal,
                "leading_zero_columns": lz_cols,
                **({"sheet_names": sheet_names, "active_sheet": active_sheet} if sheet_names else {}),
            })
            
        logger.info("workflow_completed", file_path=file_path)
        
        # Broadcast workflow complete event with only dataset_id (client fetches results via authenticated GET)
        broadcast_update(owner, "", "", type_="workflow_complete", extra={"dataset_id": dataset_id})
        
        return {
            "status": "success",
            "results": results
        }
        
    except JobTimeout:
        logger.warning("workflow_timeout", dataset_id=dataset_id)
        return _fail(dataset_id, owner, "Pipeline", code="JOB_TIMEOUT", message="Analysis exceeded the time limit.")
    except Exception as e:
        import traceback
        tb = traceback.format_exc()
        logger.error("workflow_fatal_error", error=str(e), traceback=tb)
        
        unexpected_error = ValidationErrorModel(
            code=ValidationCode.UNEXPECTED_PIPELINE_ERROR,
            message="An unexpected server error occurred during data processing.",
            severity="critical",
            recoverable=True
        ).model_dump()
        
        broadcast_update(
            owner, 
            "Pipeline", 
            "failed", 
            message=str(unexpected_error.get("message", "An unexpected server error occurred.")), 
            results={"error_object": unexpected_error}
        )
        
        if dataset_id:
            DatasetStore.update_dataset(dataset_id, {
                "status": "failed",
                "validation_failed": True,
                "validation_code": unexpected_error.get("code"),
                "validation_message": unexpected_error.get("message"),
                "failed_step": "pipeline",
                "failed_at": pd.Timestamp.now().isoformat(),
                "validator_version": "1.0",
            })
            
        return {
            "status": "failed", 
            "error_object": unexpected_error
        }
