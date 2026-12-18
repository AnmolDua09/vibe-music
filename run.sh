#!/usr/bin/env bash
# Start Mehfil: backend (FastAPI) + frontend (Vite), plus Ollama if that's the LLM in use.
# Ctrl+C stops everything this script started.
set -e
cd "$(dirname "$0")"
pids=()
trap 'kill "${pids[@]}" 2>/dev/null' EXIT

if grep -q "^LLM_BACKEND=ollama" backend/.env 2>/dev/null && ! curl -s -m 2 localhost:11434 >/dev/null; then
  echo "Starting Ollama…"; ollama serve >/dev/null 2>&1 & pids+=($!)
fi

[ -d frontend/node_modules ] || (cd frontend && npm install)

(cd backend && .venv/bin/python -m uvicorn main:app --port 8000) & pids+=($!)
(cd frontend && npm run dev -- --open) & pids+=($!)
wait
