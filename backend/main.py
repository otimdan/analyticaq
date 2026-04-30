"""
Analytiqa Backend — FastAPI app entry point.
Run: uvicorn main:app --reload --port 8000
"""
import os
from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

load_dotenv()

from routers.upload import router as upload_router
from routers.analyse import router as analyse_router

app = FastAPI(
    title="Analytiqa API",
    description="AI data analyst backend — E2B code execution + Fireworks LLM + OpenAlex literature",
    version="0.1.0",
)

# CORS
frontend_url = os.getenv("FRONTEND_URL", "http://localhost:3000")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[frontend_url, "http://localhost:3000", "http://127.0.0.1:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(upload_router, prefix="/api/v1")
app.include_router(analyse_router, prefix="/api/v1")

@app.get("/")
def root():
    provider = os.getenv("LLM_PROVIDER", "fireworks")
    e2b_set = bool(os.getenv("E2B_API_KEY"))
    llm_set = bool(os.getenv("FIREWORKS_API_KEY") if provider == "fireworks" else os.getenv("GEMINI_API_KEY"))
    return {
        "status": "ok",
        "version": "0.1.0",
        "llm_provider": provider,
        "e2b_configured": e2b_set,
        "llm_configured": llm_set,
    }

@app.get("/health")
def health():
    return {"status": "ok"}
