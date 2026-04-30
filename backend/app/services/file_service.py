"""
File Service — Parse uploaded datasets
Supports: CSV, Excel (.xlsx/.xls), SPSS (.sav), Stata (.dta)
Returns column metadata and sample rows for LLM context.
"""
import io
import json
import pandas as pd
import pyreadstat
from typing import Tuple


PLAN_FILE_LIMITS = {
    "free": 5 * 1024 * 1024,   # 5MB
    "pro": 50 * 1024 * 1024,    # 50MB
}


def get_file_type(filename: str) -> str:
    ext = filename.rsplit(".", 1)[-1].lower()
    if ext not in ("csv", "xlsx", "xls", "sav", "dta"):
        raise ValueError(f"Unsupported file type: .{ext}. Use CSV, Excel, SPSS, or Stata.")
    return ext


def parse_dataset(file_bytes: bytes, filename: str) -> Tuple[pd.DataFrame, dict]:
    """Parse file bytes into a DataFrame. Returns (df, metadata)."""
    ext = get_file_type(filename)

    if ext == "csv":
        df = pd.read_csv(io.BytesIO(file_bytes))
    elif ext in ("xlsx", "xls"):
        df = pd.read_excel(io.BytesIO(file_bytes))
    elif ext == "sav":
        with io.BytesIO(file_bytes) as f:
            df, meta = pyreadstat.read_sav(f)
    elif ext == "dta":
        with io.BytesIO(file_bytes) as f:
            df, meta = pyreadstat.read_dta(f)
    else:
        raise ValueError("Unsupported format")

    # Build column metadata
    col_meta = []
    for col in df.columns:
        series = df[col].dropna()
        dtype = str(df[col].dtype)
        is_numeric = pd.api.types.is_numeric_dtype(df[col])
        sample_vals = series.head(5).tolist()

        col_info = {
            "name": col,
            "dtype": dtype,
            "is_numeric": is_numeric,
            "missing_count": int(df[col].isna().sum()),
            "unique_count": int(df[col].nunique()),
            "sample_values": [str(v) for v in sample_vals[:3]],
        }

        if is_numeric and len(series) > 0:
            col_info["min"] = float(series.min())
            col_info["max"] = float(series.max())
            col_info["mean"] = round(float(series.mean()), 4)

        col_meta.append(col_info)

    metadata = {
        "row_count": len(df),
        "col_count": len(df.columns),
        "columns": col_meta,
        "file_type": ext,
    }

    return df, metadata


def df_to_sample_rows(df: pd.DataFrame, max_rows: int = 150) -> list:
    """Convert DataFrame to list of dicts for LLM context."""
    sample = df.head(max_rows)
    # Replace NaN with None for JSON serialisation
    return json.loads(sample.to_json(orient="records"))


def check_file_size(size_bytes: int, plan: str):
    limit = PLAN_FILE_LIMITS.get(plan, PLAN_FILE_LIMITS["free"])
    if size_bytes > limit:
        limit_mb = limit // (1024 * 1024)
        raise ValueError(f"File too large for your plan. Upgrade to Pro for up to {limit_mb}MB datasets.")


file_service_module = {
    "parse_dataset": parse_dataset,
    "df_to_sample_rows": df_to_sample_rows,
    "get_file_type": get_file_type,
    "check_file_size": check_file_size,
}
