# Analytiqa v0

> AI data analyst for graduate researchers — E2B code execution + Fireworks LLM + OpenAlex literature

## What this is

A lightweight prototype of Analytiqa with:
- **Real code execution** via E2B sandboxed Python environment
- **Fireworks AI** as the LLM (free tier, abstracted — swap to Gemini in `.env`)
- **OpenAlex** for automatic literature discovery (free, no auth)
- **Split-screen UI** — chat on left, live results canvas on right
- **No authentication** — run locally, just you

---

## API Keys needed (all free)

| Service | Where to get it | Env var |
|---|---|---|
| **Fireworks AI** | https://fireworks.ai → API Keys | `FIREWORKS_API_KEY` |
| **E2B** | https://e2b.dev → Dashboard | `E2B_API_KEY` |

---

## Setup

### 1. Backend

```bash
cd backend
cp .env.example .env
# Edit .env with your API keys

python -m venv venv
source venv/bin/activate   # Windows: venv\Scripts\activate
pip install -r requirements.txt

uvicorn main:app --reload --port 8000
```

Visit http://localhost:8000 — you should see `{"status":"ok","llm_provider":"fireworks",...}`

### 2. Frontend

```bash
cd frontend
cp .env.local.example .env.local

npm install
npm run dev
```

Visit http://localhost:3000

---

## Switching to Gemini

In `backend/.env`:
```
LLM_PROVIDER=gemini
GEMINI_API_KEY=your_gemini_key_here
```

Restart the backend. That's it — the `LLMService` abstraction handles the rest.

---

## File formats supported

| Format | Extension | Library |
|---|---|---|
| CSV | .csv | pandas |
| Excel | .xlsx / .xls | openpyxl |
| SPSS | .sav | pyreadstat |
| Stata | .dta | pyreadstat |

---

## How an analysis works

1. Upload dataset → FastAPI parses columns + metadata
2. Type question → LLM (Fireworks) recommends statistical approach
3. Confirm → LLM generates Python code
4. Code executes in **E2B sandbox** (isolated, secure)
5. LLM generates 3-layer explanation from results
6. OpenAlex searched for related papers
7. Everything streams to frontend via SSE

---

## Project structure

```
analytiqa/
  backend/
    main.py                    # FastAPI app
    routers/
      upload.py                # File upload + parsing
      analyse.py               # Analysis pipeline (SSE)
    services/
      llm_service.py           # Fireworks/Gemini abstraction
      e2b_service.py           # E2B sandbox execution
      literature_service.py    # OpenAlex search
    requirements.txt
    .env.example
  frontend/
    src/
      app/
        page.tsx               # Main split-screen UI
        globals.css            # Dark theme CSS vars
      lib/
        api.ts                 # Backend API client
    .env.local.example
  README.md
```

---

## V2 items not in this build

- Full auth (Supabase)
- Project/dataset persistence (database)
- Pre-analysis assumption checking
- PDF upload for literature
- Methods section write-up generator
- Paddle billing
