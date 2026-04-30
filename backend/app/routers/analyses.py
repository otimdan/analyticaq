import json
import asyncio
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from app.database import supabase
from app.routers.auth import get_current_user
from app.models.schemas import AnalysisRecommendRequest, AnalysisRunRequest, AnalysisUpdate
from app.services.llm_service import llm_service
from app.services.execution_service import execution_service
from app.services.literature_service import fetch_literature
from app.services.file_service import parse_dataset, df_to_sample_rows

router = APIRouter(tags=["analyses"])

FREE_PLAN_MONTHLY_LIMIT = 10


# ── RECOMMEND ────────────────────────────────────────────────

@router.post("/datasets/{dataset_id}/recommend")
async def recommend_analysis(dataset_id: str, body: AnalysisRecommendRequest, user=Depends(get_current_user)):
    """Returns recommendation text before execution. Student confirms before running."""
    ds = _get_dataset_for_user(dataset_id, user["id"])
    col_info = ds["column_metadata"]["columns"]

    # Download file from storage for sample rows
    sample_rows = []
    try:
        file_bytes = supabase.storage.from_("datasets").download(ds["file_path"])
        df, _ = parse_dataset(file_bytes, ds["name"])
        sample_rows = df_to_sample_rows(df, max_rows=10)
    except Exception:
        pass

    result = await llm_service.recommend_analysis(body.question, col_info, sample_rows)
    return result


# ── ANALYSE (SSE Stream) ─────────────────────────────────────

@router.post("/datasets/{dataset_id}/analyse")
async def run_analysis(dataset_id: str, body: AnalysisRunRequest, user=Depends(get_current_user)):
    """SSE stream. Executes confirmed analysis and streams progress + results."""

    # Check monthly limit for free plan
    if user.get("plan", "free") == "free":
        if user.get("analyses_used_this_month", 0) >= FREE_PLAN_MONTHLY_LIMIT:
            raise HTTPException(
                402,
                detail="You've reached the 10 analyses/month limit on the free plan. Upgrade to Pro for unlimited analyses."
            )

    ds = _get_dataset_for_user(dataset_id, user["id"])

    async def event_stream():
        # Step 1: Download and parse dataset
        yield _sse("progress", {"step": "reading", "message": "Reading your dataset…"})
        await asyncio.sleep(0.1)

        try:
            file_bytes = supabase.storage.from_("datasets").download(ds["file_path"])
            df, metadata = parse_dataset(file_bytes, ds["name"])
            data_rows = df_to_sample_rows(df, max_rows=150)
            col_info = metadata["columns"]
        except Exception as e:
            yield _sse("error", {"message": f"Could not read dataset: {str(e)}"})
            return

        # Step 2: LLM generates analysis + code
        yield _sse("progress", {"step": "planning", "message": "Planning the analysis…"})
        await asyncio.sleep(0.1)

        try:
            llm_result = await llm_service.run_analysis(
                body.question, body.recommendation, col_info, data_rows
            )
        except Exception as e:
            yield _sse("error", {"message": f"Analysis planning failed: {str(e)}"})
            return

        python_code = llm_result.get("python_code", "")

        # Step 3: Execute in E2B sandbox
        yield _sse("progress", {"step": "executing", "message": "Running the analysis in sandbox…"})
        await asyncio.sleep(0.1)

        execution_result = {}
        charts = []
        if python_code:
            execution_result = execution_service.execute_analysis(
                python_code, file_bytes, ds["name"]
            )
            charts = execution_result.get("charts", [])
            # If sandbox produced stdout JSON, prefer it over LLM-computed results
            if execution_result.get("structured"):
                llm_result["results"]["stats"] = execution_result["structured"]

        # Step 4: Stream explanation
        yield _sse("progress", {"step": "explaining", "message": "Generating explanation…"})
        await asyncio.sleep(0.1)
        yield _sse("result", {"type": "explanation", "content": llm_result.get("explanation", {})})

        # Step 5: Stream stats table
        yield _sse("result", {"type": "stats", "content": llm_result.get("results", {})})

        # Step 6: Stream charts
        if charts:
            yield _sse("result", {"type": "charts", "content": charts})
        elif llm_result.get("chart"):
            yield _sse("result", {"type": "chart_data", "content": llm_result.get("chart")})

        # Step 7: Assumption warnings
        warnings = llm_result.get("assumption_warnings", [])
        if warnings:
            yield _sse("result", {"type": "assumption_warnings", "content": warnings})

        # Step 8: Literature
        yield _sse("progress", {"step": "literature", "message": "Searching for related papers…"})
        await asyncio.sleep(0.1)

        papers = []
        try:
            keywords = llm_result.get("literature_keywords", body.question)
            papers = await fetch_literature(keywords, max_results=5)
            yield _sse("result", {"type": "literature", "content": papers})
        except Exception:
            pass  # Literature failure is non-blocking

        # Step 9: Persist to DB
        try:
            analysis_row = supabase.table("analyses").insert({
                "project_id": ds["project_id"],
                "dataset_id": dataset_id,
                "question": body.question,
                "recommended_approach": body.recommendation,
                "analysis_type": llm_result.get("analysis_type"),
                "generated_code": python_code,
                "result_summary": llm_result.get("results", {}).get("summary"),
                "result_raw": llm_result.get("results"),
                "charts": {"sandbox_charts": charts, "llm_chart": llm_result.get("chart")},
                "assumption_warnings": warnings,
            }).execute()

            analysis_id = analysis_row.data[0]["id"]

            # Save literature
            if papers:
                supabase.table("literature_results").insert([
                    {**p, "analysis_id": analysis_id}
                    for p in papers
                ]).execute()

            # Increment usage counter
            supabase.table("users").update({
                "analyses_used_this_month": (user.get("analyses_used_this_month", 0) + 1)
            }).eq("id", user["id"]).execute()

            yield _sse("done", {"analysis_id": analysis_id})
        except Exception as e:
            yield _sse("done", {"analysis_id": None, "error": str(e)})

    return StreamingResponse(event_stream(), media_type="text/event-stream", headers={
        "Cache-Control": "no-cache",
        "X-Accel-Buffering": "no",
    })


# ── CRUD ─────────────────────────────────────────────────────

@router.get("/projects/{project_id}/analyses")
async def list_analyses(project_id: str, user=Depends(get_current_user)):
    _assert_owns_project(project_id, user["id"])
    res = (
        supabase.table("analyses")
        .select("id, name, question, analysis_type, pinned, created_at")
        .eq("project_id", project_id)
        .order("pinned", desc=True)
        .order("created_at", desc=True)
        .execute()
    )
    return res.data


@router.get("/analyses/{analysis_id}")
async def get_analysis(analysis_id: str, user=Depends(get_current_user)):
    res = supabase.table("analyses").select("*, literature_results(*), messages(*)").eq("id", analysis_id).single().execute()
    if not res.data:
        raise HTTPException(404, "Analysis not found")
    _assert_owns_project(res.data["project_id"], user["id"])
    return res.data


@router.patch("/analyses/{analysis_id}")
async def update_analysis(analysis_id: str, body: AnalysisUpdate, user=Depends(get_current_user)):
    analysis = supabase.table("analyses").select("project_id").eq("id", analysis_id).single().execute()
    if not analysis.data:
        raise HTTPException(404, "Analysis not found")
    _assert_owns_project(analysis.data["project_id"], user["id"])

    # Enforce: only Pro users can pin analyses
    if body.pinned and user.get("plan", "free") == "free":
        raise HTTPException(402, "Pinned analyses require a Pro plan.")

    updates = {k: v for k, v in body.dict().items() if v is not None}
    res = supabase.table("analyses").update(updates).eq("id", analysis_id).execute()
    return res.data[0]


@router.delete("/analyses/{analysis_id}", status_code=204)
async def delete_analysis(analysis_id: str, user=Depends(get_current_user)):
    analysis = supabase.table("analyses").select("project_id").eq("id", analysis_id).single().execute()
    if not analysis.data:
        raise HTTPException(404, "Analysis not found")
    _assert_owns_project(analysis.data["project_id"], user["id"])
    supabase.table("analyses").delete().eq("id", analysis_id).execute()


# ── HELPERS ──────────────────────────────────────────────────

def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


def _get_dataset_for_user(dataset_id: str, user_id: str) -> dict:
    ds = supabase.table("datasets").select("*").eq("id", dataset_id).single().execute()
    if not ds.data:
        raise HTTPException(404, "Dataset not found")
    _assert_owns_project(ds.data["project_id"], user_id)
    return ds.data


def _assert_owns_project(project_id: str, user_id: str):
    proj = supabase.table("projects").select("id").eq("id", project_id).eq("user_id", user_id).execute()
    if not proj.data:
        raise HTTPException(403, "Access denied")
