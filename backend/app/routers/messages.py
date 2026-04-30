import json
import asyncio
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from app.database import supabase
from app.routers.auth import get_current_user
from app.models.schemas import MessageRequest
from app.services.llm_service import llm_service

router = APIRouter(tags=["messages"])


@router.post("/analyses/{analysis_id}/messages")
async def send_message(analysis_id: str, body: MessageRequest, user=Depends(get_current_user)):
    """SSE stream — follow-up question within an analysis context."""
    analysis = _get_analysis_for_user(analysis_id, user["id"])

    # Save user message
    supabase.table("messages").insert({
        "analysis_id": analysis_id,
        "role": "user",
        "content": body.content,
    }).execute()

    # Fetch message history
    history_res = (
        supabase.table("messages")
        .select("role, content")
        .eq("analysis_id", analysis_id)
        .order("created_at")
        .execute()
    )
    history = history_res.data or []

    async def event_stream():
        try:
            answer = await llm_service.answer_followup(
                question=body.content,
                analysis_context={
                    "question": analysis.get("question"),
                    "analysis_type": analysis.get("analysis_type"),
                    "results": analysis.get("result_raw"),
                },
                message_history=history[:-1],  # Exclude the message we just saved
            )

            # Save assistant response
            supabase.table("messages").insert({
                "analysis_id": analysis_id,
                "role": "assistant",
                "content": answer,
            }).execute()

            yield f"event: message\ndata: {json.dumps({'content': answer})}\n\n"
            yield f"event: done\ndata: {{}}\n\n"

        except Exception as e:
            yield f"event: error\ndata: {json.dumps({'message': str(e)})}\n\n"

    return StreamingResponse(event_stream(), media_type="text/event-stream", headers={
        "Cache-Control": "no-cache",
        "X-Accel-Buffering": "no",
    })


@router.get("/analyses/{analysis_id}/messages")
async def get_messages(analysis_id: str, user=Depends(get_current_user)):
    _get_analysis_for_user(analysis_id, user["id"])
    res = (
        supabase.table("messages")
        .select("*")
        .eq("analysis_id", analysis_id)
        .order("created_at")
        .execute()
    )
    return res.data


def _get_analysis_for_user(analysis_id: str, user_id: str) -> dict:
    res = supabase.table("analyses").select("*, projects(user_id)").eq("id", analysis_id).single().execute()
    if not res.data:
        raise HTTPException(404, "Analysis not found")
    if res.data["projects"]["user_id"] != user_id:
        raise HTTPException(403, "Access denied")
    return res.data
