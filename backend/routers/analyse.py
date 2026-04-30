"""
Analysis router — orchestrates the full analysis pipeline with SSE streaming.

Flow:
  POST /analyse/recommend  → LLM recommends approach (instant JSON response)
  POST /analyse/run        → SSE stream: code gen → E2B exec → explanation → literature
  POST /analyse/followup   → SSE stream: conversational follow-up answer
"""
import json
import asyncio
from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from services.llm_service import llm
from services.e2b_service import e2b
from services.literature_service import literature
from routers.upload import file_store

router = APIRouter(prefix="/analyse", tags=["analyse"])


# ── Request/Response models ────────────────────────────────────────────────────

class RecommendRequest(BaseModel):
    file_id: str
    question: str


class RunRequest(BaseModel):
    file_id: str
    question: str
    recommendation: dict  # From /recommend response


class FollowupRequest(BaseModel):
    question: str
    analysis_context: dict
    message_history: list[dict]


# ── SSE helpers ────────────────────────────────────────────────────────────────

def sse_event(event: str, data: dict | str) -> str:
    payload = data if isinstance(data, str) else json.dumps(data)
    return f"event: {event}\ndata: {payload}\n\n"


def sse_progress(step: str, message: str) -> str:
    return sse_event("progress", {"step": step, "message": message})


def sse_result(type_: str, content) -> str:
    return sse_event("result", {"type": type_, "content": content})


def sse_error(message: str) -> str:
    return sse_event("error", {"message": message})


def sse_done(data: dict = {}) -> str:
    return sse_event("done", data)


# ── Endpoints ──────────────────────────────────────────────────────────────────

@router.post("/recommend")
async def recommend(req: RecommendRequest):
    """
    Get LLM recommendation for the best analysis approach.
    Returns immediately (no streaming) — frontend shows recommendation card.
    """
    if req.file_id not in file_store:
        raise HTTPException(404, "File not found. Please re-upload your dataset.")

    meta = file_store[req.file_id]

    # Get column metadata from the stored file
    import io, pandas as pd
    try:
        if meta["ext"] == "csv":
            df = pd.read_csv(io.BytesIO(meta["bytes"]))
        elif meta["ext"] in ("xlsx", "xls"):
            df = pd.read_excel(io.BytesIO(meta["bytes"]))
        elif meta["ext"] == "sav":
            import pyreadstat
            df, _ = pyreadstat.read_sav(io.BytesIO(meta["bytes"]))
        elif meta["ext"] == "dta":
            import pyreadstat
            df, _ = pyreadstat.read_dta(io.BytesIO(meta["bytes"]))
        else:
            raise ValueError("Unsupported file type")
    except Exception as e:
        raise HTTPException(422, f"Could not read dataset: {str(e)}")

    column_info = []
    for col in df.columns:
        is_num = pd.api.types.is_numeric_dtype(df[col])
        column_info.append({
            "name": str(col),
            "type": "num" if is_num else "cat",
            "sample": df[col].dropna().head(3).tolist()
        })

    sample_rows = df.head(5).fillna("").to_dict(orient="records")

    try:
        rec = await llm.recommend_analysis(req.question, column_info, sample_rows)
        return rec
    except Exception as e:
        raise HTTPException(500, f"LLM error: {str(e)}")


@router.post("/run")
async def run_analysis(req: RunRequest):
    """
    SSE streaming endpoint for full analysis pipeline:
    1. Generate Python code (LLM)
    2. Execute in E2B sandbox
    3. Generate layered explanation (LLM)
    4. Fetch literature (OpenAlex)
    """
    if req.file_id not in file_store:
        raise HTTPException(404, "File not found. Please re-upload your dataset.")

    meta = file_store[req.file_id]

    async def stream():
        try:
            # ── Step 1: Parse dataset for column info ─────────────────────────
            yield sse_progress("parsing", "Reading your dataset...")
            import io, pandas as pd

            try:
                if meta["ext"] == "csv":
                    df = pd.read_csv(io.BytesIO(meta["bytes"]))
                elif meta["ext"] in ("xlsx", "xls"):
                    df = pd.read_excel(io.BytesIO(meta["bytes"]))
                elif meta["ext"] == "sav":
                    import pyreadstat
                    df, _ = pyreadstat.read_sav(io.BytesIO(meta["bytes"]))
                elif meta["ext"] == "dta":
                    import pyreadstat
                    df, _ = pyreadstat.read_dta(io.BytesIO(meta["bytes"]))
                else:
                    yield sse_error("Unsupported file type")
                    return
            except Exception as e:
                yield sse_error(f"Could not read dataset: {str(e)}")
                return

            column_info = []
            for col in df.columns:
                is_num = pd.api.types.is_numeric_dtype(df[col])
                column_info.append({
                    "name": str(col),
                    "type": "num" if is_num else "cat",
                })

            # ── Step 2: Generate Python code ──────────────────────────────────
            yield sse_progress("codegen", "Generating analysis code...")
            try:
                code = await llm.generate_analysis_code(
                    question=req.question,
                    recommendation=req.recommendation,
                    column_info=column_info,
                    file_path=f"/home/user/dataset.{meta['ext']}",
                    file_type=meta["ext"],
                )
            except Exception as e:
                yield sse_error(f"Code generation failed: {str(e)}")
                return

            # Send code to frontend (for the toggle display)
            yield sse_result("code", code)

            # ── Step 3: Execute in E2B ────────────────────────────────────────
            yield sse_progress("executing", "Running analysis in secure sandbox...")
            try:
                exec_result = await e2b.execute_analysis(
                    code=code,
                    file_bytes=meta["bytes"],
                    file_name=f"dataset.{meta['ext']}",
                )
            except Exception as e:
                yield sse_error(f"Execution error: {str(e)}")
                return

            if exec_result.error and not exec_result.parsed:
                # Attempt retry with simplified code
                yield sse_progress("retrying", "Adjusting analysis approach...")
                try:
                    simpler_rec = dict(req.recommendation)
                    simpler_rec["recommendation"] += " Use only basic pandas operations, avoid statsmodels if causing issues."
                    code = await llm.generate_analysis_code(
                        question=req.question,
                        recommendation=simpler_rec,
                        column_info=column_info,
                        file_path=f"/home/user/dataset.{meta['ext']}",
                        file_type=meta["ext"],
                    )
                    yield sse_result("code", code)
                    exec_result = await e2b.execute_analysis(
                        code=code,
                        file_bytes=meta["bytes"],
                        file_name=f"dataset.{meta['ext']}",
                    )
                except Exception as e:
                    yield sse_error(f"Retry failed: {str(e)}")
                    return

            # Send raw stats result
            if exec_result.parsed:
                yield sse_result("stats", exec_result.parsed)
            else:
                yield sse_result("stats", {"summary": exec_result.stdout or "Analysis ran but produced no structured output.", "table": [], "stats": {}, "chart": {"type": "none", "data": []}, "assumption_warnings": [], "literature_keywords": req.question})

            # Send charts
            for chart_b64 in exec_result.charts:
                yield sse_result("chart", f"data:image/png;base64,{chart_b64}")

            # ── Step 4: Generate explanation ──────────────────────────────────
            yield sse_progress("explaining", "Generating layered explanation...")
            analysis_data = exec_result.parsed or {}
            try:
                explanation = await llm.generate_explanation(
                    question=req.question,
                    analysis_result=analysis_data,
                    recommendation=req.recommendation,
                )
                yield sse_result("explanation", explanation)
            except Exception as e:
                yield sse_result("explanation", {
                    "plain_english": analysis_data.get("summary", "Analysis completed."),
                    "research_implications": "Review the statistical output above for detailed findings.",
                    "raw_stats_note": "See table for detailed statistics.",
                })

            # ── Step 5: Fetch literature ──────────────────────────────────────
            yield sse_progress("literature", "Searching OpenAlex for related papers...")
            keywords = analysis_data.get("literature_keywords", req.question)
            try:
                papers = await literature.search(keywords, n=5)
                papers_data = [
                    {
                        "title": p.title,
                        "authors": p.authors,
                        "abstract": p.abstract,
                        "doi": p.doi,
                        "year": p.year,
                    }
                    for p in papers
                ]
                yield sse_result("literature", papers_data)
            except Exception:
                yield sse_result("literature", [])

            yield sse_done({"message": "Analysis complete"})

        except Exception as e:
            yield sse_error(f"Unexpected error: {str(e)}")

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


@router.post("/followup")
async def followup(req: FollowupRequest):
    """
    SSE streaming endpoint for conversational follow-up questions about an analysis.
    """
    async def stream():
        try:
            async for chunk in llm.answer_followup(
                question=req.question,
                analysis_context=req.analysis_context,
                message_history=req.message_history,
            ):
                yield sse_event("chunk", chunk)
            yield sse_done()
        except Exception as e:
            yield sse_error(str(e))

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
