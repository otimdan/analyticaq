#!/bin/bash
# Quick start script — runs both backend and frontend

echo "Starting Analytiqa v0..."
echo ""

# Check .env files
if [ ! -f backend/.env ]; then
  echo "⚠  backend/.env not found. Copying from .env.example..."
  cp backend/.env.example backend/.env
  echo "→ Edit backend/.env with your API keys before starting"
fi

if [ ! -f frontend/.env.local ]; then
  cp frontend/.env.local.example frontend/.env.local
fi

# Start backend
echo "Starting FastAPI backend on :8000..."
cd backend && source venv/bin/activate 2>/dev/null || true && uvicorn main:app --reload --port 8000 &
BACKEND_PID=$!

# Start frontend
echo "Starting Next.js frontend on :3000..."
cd ../frontend && npm run dev &
FRONTEND_PID=$!

echo ""
echo "✓ Backend: http://localhost:8000"
echo "✓ Frontend: http://localhost:3000"
echo ""
echo "Press Ctrl+C to stop both servers"

trap "kill $BACKEND_PID $FRONTEND_PID 2>/dev/null" EXIT
wait
