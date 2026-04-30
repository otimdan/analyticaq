import io
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from app.database import supabase
from app.routers.auth import get_current_user
from app.services.file_service import parse_dataset, df_to_sample_rows, get_file_type, check_file_size

router = APIRouter(tags=["datasets"])


@router.post("/projects/{project_id}/datasets", status_code=201)
async def upload_dataset(
    project_id: str,
    file: UploadFile = File(...),
    user=Depends(get_current_user),
):
    # Verify project ownership
    proj = supabase.table("projects").select("id").eq("id", project_id).eq("user_id", user["id"]).execute()
    if not proj.data:
        raise HTTPException(404, "Project not found")

    file_bytes = await file.read()
    file_size = len(file_bytes)

    # Plan-based size check
    check_file_size(file_size, user.get("plan", "free"))

    # Parse
    try:
        file_type = get_file_type(file.filename)
        df, metadata = parse_dataset(file_bytes, file.filename)
    except Exception as e:
        raise HTTPException(400, f"Could not parse file: {str(e)}")

    # Upload to Supabase Storage
    storage_path = f"{user['id']}/{project_id}/{file.filename}"
    try:
        supabase.storage.from_("datasets").upload(
            storage_path,
            file_bytes,
            {"content-type": file.content_type or "application/octet-stream"},
        )
    except Exception as e:
        raise HTTPException(500, f"Storage upload failed: {str(e)}")

    # Save metadata to DB
    res = supabase.table("datasets").insert({
        "project_id": project_id,
        "name": file.filename,
        "file_path": storage_path,
        "file_type": file_type,
        "file_size_bytes": file_size,
        "column_metadata": metadata,
        "row_count": metadata["row_count"],
    }).execute()

    return res.data[0]


@router.get("/projects/{project_id}/datasets")
async def list_datasets(project_id: str, user=Depends(get_current_user)):
    # Verify ownership
    proj = supabase.table("projects").select("id").eq("id", project_id).eq("user_id", user["id"]).execute()
    if not proj.data:
        raise HTTPException(404, "Project not found")

    res = supabase.table("datasets").select("*").eq("project_id", project_id).order("created_at", desc=True).execute()
    return res.data


@router.get("/datasets/{dataset_id}")
async def get_dataset(dataset_id: str, user=Depends(get_current_user)):
    res = supabase.table("datasets").select("*").eq("id", dataset_id).single().execute()
    if not res.data:
        raise HTTPException(404, "Dataset not found")

    # Verify ownership via project
    proj = supabase.table("projects").select("id").eq("id", res.data["project_id"]).eq("user_id", user["id"]).execute()
    if not proj.data:
        raise HTTPException(403, "Access denied")

    return res.data


@router.delete("/datasets/{dataset_id}", status_code=204)
async def delete_dataset(dataset_id: str, user=Depends(get_current_user)):
    ds = supabase.table("datasets").select("*").eq("id", dataset_id).single().execute()
    if not ds.data:
        raise HTTPException(404, "Dataset not found")

    # Ownership check
    proj = supabase.table("projects").select("id").eq("id", ds.data["project_id"]).eq("user_id", user["id"]).execute()
    if not proj.data:
        raise HTTPException(403, "Access denied")

    # Delete from storage
    try:
        supabase.storage.from_("datasets").remove([ds.data["file_path"]])
    except Exception:
        pass  # Don't block DB deletion if storage fails

    supabase.table("datasets").delete().eq("id", dataset_id).execute()
