from fastapi import APIRouter, Depends, HTTPException
from app.database import supabase
from app.models.schemas import ProjectCreate, ProjectUpdate
from app.routers.auth import get_current_user

router = APIRouter(prefix="/projects", tags=["projects"])


@router.get("")
async def list_projects(user=Depends(get_current_user)):
    res = (
        supabase.table("projects")
        .select("*, datasets(count), analyses(count)")
        .eq("user_id", user["id"])
        .order("created_at", desc=True)
        .execute()
    )
    return res.data


@router.post("", status_code=201)
async def create_project(body: ProjectCreate, user=Depends(get_current_user)):
    # Enforce free plan: max 2 projects
    if user.get("plan", "free") == "free":
        existing = supabase.table("projects").select("id").eq("user_id", user["id"]).eq("is_demo", False).execute()
        if len(existing.data) >= 2:
            raise HTTPException(
                status_code=402,
                detail="Free plan allows 2 projects. Upgrade to Pro for unlimited projects."
            )

    res = supabase.table("projects").insert({
        "user_id": user["id"],
        "name": body.name,
        "description": body.description,
    }).execute()
    return res.data[0]


@router.get("/{project_id}")
async def get_project(project_id: str, user=Depends(get_current_user)):
    res = (
        supabase.table("projects")
        .select("*, datasets(*), analyses(id, name, question, analysis_type, pinned, created_at)")
        .eq("id", project_id)
        .eq("user_id", user["id"])
        .single()
        .execute()
    )
    if not res.data:
        raise HTTPException(404, "Project not found")
    return res.data


@router.patch("/{project_id}")
async def update_project(project_id: str, body: ProjectUpdate, user=Depends(get_current_user)):
    _assert_owns_project(project_id, user["id"])
    updates = {k: v for k, v in body.dict().items() if v is not None}
    res = supabase.table("projects").update(updates).eq("id", project_id).execute()
    return res.data[0]


@router.delete("/{project_id}", status_code=204)
async def delete_project(project_id: str, user=Depends(get_current_user)):
    _assert_owns_project(project_id, user["id"])
    supabase.table("projects").delete().eq("id", project_id).execute()


def _assert_owns_project(project_id: str, user_id: str):
    res = supabase.table("projects").select("id").eq("id", project_id).eq("user_id", user_id).execute()
    if not res.data:
        raise HTTPException(404, "Project not found")
