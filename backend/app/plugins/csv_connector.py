import pandas as pd
import os
from typing import Dict, Any
from .base_connector import BaseDataConnector

class CSVConnector(BaseDataConnector):
    """
    Connector for handling CSV files.
    """

    def read_data(self, source: str, **kwargs) -> pd.DataFrame:
        if not self.validate_source(source):
            raise ValueError(f"Invalid or inaccessible CSV file: {source}")
        return pd.read_csv(source, **kwargs)

    def validate_source(self, source: str) -> bool:
        return os.path.exists(source) and source.lower().endswith('.csv')

    def get_metadata(self, source: str, **kwargs) -> Dict[str, Any]:
        if not self.validate_source(source):
            from app.core.dataset_validator import ValidationErrorModel, ValidationCode, DatasetValidator
            return {
                "is_valid": False,
                "error_object": ValidationErrorModel(
                    code=ValidationCode.UNSUPPORTED_FILE,
                    message="Unsupported file format. Please upload a CSV file.",
                    recovery=DatasetValidator.get_recovery_guidance(ValidationCode.UNSUPPORTED_FILE),
                ).model_dump()
            }
        
        try:
            file_size_bytes = os.path.getsize(source)
            if file_size_bytes == 0:
                from app.core.dataset_validator import ValidationErrorModel, ValidationCode, DatasetValidator
                return {
                    "is_valid": False,
                    "error_object": ValidationErrorModel(
                        code=ValidationCode.EMPTY_FILE,
                        message="The uploaded file is empty (0 bytes).",
                        recovery=DatasetValidator.get_recovery_guidance(ValidationCode.EMPTY_FILE),
                    ).model_dump()
                }
            
            # Extract raw headers before pandas renaming
            try:
                raw_headers_df = pd.read_csv(source, header=None, nrows=1, **kwargs)
                raw_headers = raw_headers_df.iloc[0].tolist() if not raw_headers_df.empty else []
            except Exception:
                raw_headers = []
                
            from app.core.upload_guard import MAX_ROWS, MAX_COLS
            from app.core.ingest_helpers import leading_zero_columns

            lz_cols: list[str] = []
            try:
                str_kwargs = {k: v for k, v in kwargs.items() if k != "thousands"}
                sample_str = pd.read_csv(source, nrows=2000, dtype=str, keep_default_na=False, **str_kwargs)
                lz_cols = leading_zero_columns(sample_str)
            except Exception:
                lz_cols = []

            read_kwargs = {**kwargs}
            if lz_cols:
                read_kwargs["dtype"] = {c: str for c in lz_cols}

            df = pd.read_csv(source, nrows=MAX_ROWS + 1, **read_kwargs)
            from app.core.dataset_validator import DatasetValidator, ValidationErrorModel, ValidationCode
            if len(df) > MAX_ROWS or len(df.columns) > MAX_COLS:
                return {
                    "is_valid": False,
                    "error_object": ValidationErrorModel(
                        code=ValidationCode.CORRUPTED_FILE,
                        message=f"Dataset exceeds maximum allowed dimensions ({MAX_ROWS:,} rows or {MAX_COLS} columns).",
                        recovery=DatasetValidator.get_recovery_guidance(ValidationCode.CORRUPTED_FILE),
                    ).model_dump()
                }
            is_valid, validation_error, warnings = DatasetValidator.validate(df, raw_headers)
            
            if not is_valid and validation_error:
                return {
                    "is_valid": False,
                    "error_object": validation_error.model_dump()
                }
                
            return {
                "file_size_bytes": file_size_bytes,
                "columns": df.columns.tolist(),
                "inferred_types": {col: str(dtype) for col, dtype in df.dtypes.items()},
                "is_valid": True,
                "warnings": [w.model_dump() for w in warnings],
                "delimiter": kwargs.get("sep", ","),
                "decimal": kwargs.get("decimal", "."),
                "leading_zero_columns": lz_cols,
                "dataframe": df,
            }
        except pd.errors.EmptyDataError:
            from app.core.dataset_validator import ValidationErrorModel, ValidationCode, DatasetValidator
            return {
                "is_valid": False,
                "error_object": ValidationErrorModel(
                    code=ValidationCode.EMPTY_DATASET,
                    message="The uploaded dataset contains no data.",
                    recovery=DatasetValidator.get_recovery_guidance(ValidationCode.EMPTY_DATASET),
                ).model_dump()
            }
        except UnicodeDecodeError:
            from app.core.dataset_validator import ValidationErrorModel, ValidationCode, DatasetValidator
            return {
                "is_valid": False,
                "error_object": ValidationErrorModel(
                    code=ValidationCode.INVALID_ENCODING,
                    message=(
                        "The file could not be read with the detected encoding. "
                        "Please save the file with UTF-8 encoding and re-upload."
                    ),
                    recovery=DatasetValidator.get_recovery_guidance(ValidationCode.INVALID_ENCODING),
                ).model_dump()
            }
        except Exception:
            from app.core.dataset_validator import ValidationErrorModel, ValidationCode, DatasetValidator
            return {
                "is_valid": False,
                "error_object": ValidationErrorModel(
                    code=ValidationCode.CORRUPTED_FILE,
                    message="The CSV file structure appears corrupted and could not be parsed.",
                    recovery=DatasetValidator.get_recovery_guidance(ValidationCode.CORRUPTED_FILE),
                ).model_dump()
            }
