"""
Upload router — handles dataset file uploads and column metadata extraction.
Supports CSV, Excel, SPSS (.sav), Stata (.dta).
"""
import io
import json
from fastapi import APIRouter, UploadFile, File, HTTPException
from pydantic import BaseModel
import pandas as pd

router = APIRouter(prefix="/upload", tags=["upload"])

# In-memory file store (v0 — no auth, no database)
# Maps session_file_id -> {bytes, name, ext, metadata}
file_store: dict[str, dict] = {}


class ColumnInfo(BaseModel):
    name: str
    type: str  # "num" | "cat"
    missing: int
    sample: list


class DatasetMeta(BaseModel):
    file_id: str
    file_name: str
    file_type: str
    row_count: int
    col_count: int
    columns: list[ColumnInfo]


ALLOWED_EXTENSIONS = {"csv", "xlsx", "xls", "sav", "dta"}
MAX_FILE_SIZE = 50 * 1024 * 1024  # 50MB


@router.post("/dataset", response_model=DatasetMeta)
async def upload_dataset(file: UploadFile = File(...)):
    """
    Upload a dataset file. Returns column metadata.
    File is stored in memory and referenced by file_id for subsequent analysis.
    """
    ext = (file.filename or "").rsplit(".", 1)[-1].lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(400, f"Unsupported file type: .{ext}. Use CSV, Excel, SPSS, or Stata.")

    raw = await file.read()
    if len(raw) > MAX_FILE_SIZE:
        raise HTTPException(413, "File too large. Maximum 50MB.")

    try:
        df = _parse_file(raw, ext, file.filename or "dataset")
    except Exception as e:
        raise HTTPException(422, f"Could not parse file: {str(e)}")

    # Generate file_id
    import hashlib, time
    file_id = hashlib.md5(f"{file.filename}{time.time()}".encode()).hexdigest()[:12]

    # Store in memory
    file_store[file_id] = {
        "bytes": raw,
        "name": file.filename,
        "ext": ext,
    }

    # Build column metadata
    columns = []
    for col in df.columns:
        series = df[col]
        is_num = pd.api.types.is_numeric_dtype(series)
        sample_vals = series.dropna().head(5).tolist()
        # Convert numpy types to Python native
        sample_vals = [float(v) if isinstance(v, (float, int)) else str(v) for v in sample_vals]
        columns.append(ColumnInfo(
            name=str(col),
            type="num" if is_num else "cat",
            missing=int(series.isna().sum()),
            sample=sample_vals,
        ))

    return DatasetMeta(
        file_id=file_id,
        file_name=file.filename or "dataset",
        file_type=ext,
        row_count=len(df),
        col_count=len(df.columns),
        columns=columns,
    )


def _parse_file(raw: bytes, ext: str, filename: str) -> pd.DataFrame:
    """Parse uploaded file into a DataFrame."""
    if ext == "csv":
        # Try utf-8 first, fall back to latin-1
        try:
            return pd.read_csv(io.BytesIO(raw), encoding="utf-8")
        except UnicodeDecodeError:
            return pd.read_csv(io.BytesIO(raw), encoding="latin-1")
    elif ext in ("xlsx", "xls"):
        return pd.read_excel(io.BytesIO(raw))
    elif ext == "sav":
        import pyreadstat
        df, _ = pyreadstat.read_sav(io.BytesIO(raw))
        return df
    elif ext == "dta":
        import pyreadstat
        df, _ = pyreadstat.read_dta(io.BytesIO(raw))
        return df
    raise ValueError(f"Unsupported extension: {ext}")
