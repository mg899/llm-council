#!/bin/bash

# LLM Council - Start script
#
# Starts the FastAPI backend and the Vite dev server. Works from any directory,
# and from inside a container: both servers bind all interfaces, and the
# frontend proxies /api to the backend so only the frontend port needs to be
# reachable from a browser.

set -euo pipefail

cd "$(dirname "$0")"

BACKEND_PORT="${BACKEND_PORT:-8001}"
FRONTEND_PORT="${FRONTEND_PORT:-5173}"
export BACKEND_PORT FRONTEND_PORT

echo "Starting LLM Council..."
echo ""

# An OpenRouter key has to come from somewhere: the environment or .env
if [ -z "${OPENROUTER_API_KEY:-}" ] && [ -z "${openrouter_key:-}" ] && \
   ! grep -qiE '^[[:space:]]*openrouter_(api_)?key=.' .env 2>/dev/null; then
  echo "Error: no OpenRouter API key found." >&2
  echo "  Set OPENROUTER_API_KEY in the environment, or put it in .env" >&2
  echo "  (see .env.example). Get a key at https://openrouter.ai/" >&2
  exit 1
fi

# Dependencies
echo "Syncing backend dependencies..."
uv sync --quiet

if [ ! -d frontend/node_modules ]; then
  echo "Installing frontend dependencies..."
  (cd frontend && npm install --silent)
fi

cleanup() {
  trap - SIGINT SIGTERM EXIT
  kill "${BACKEND_PID:-}" "${FRONTEND_PID:-}" 2>/dev/null || true
  wait "${BACKEND_PID:-}" "${FRONTEND_PID:-}" 2>/dev/null || true
}
trap cleanup SIGINT SIGTERM EXIT

# Start backend
echo "Starting backend on port ${BACKEND_PORT}..."
uv run python -m backend.main &
BACKEND_PID=$!

# Wait for the backend to answer before starting the frontend
for _ in $(seq 1 40); do
  if curl -sf "http://127.0.0.1:${BACKEND_PORT}/api/health" >/dev/null 2>&1; then
    break
  fi
  if ! kill -0 "$BACKEND_PID" 2>/dev/null; then
    echo "Error: backend exited during startup." >&2
    exit 1
  fi
  sleep 0.5
done

# Start frontend
echo "Starting frontend on port ${FRONTEND_PORT}..."
(cd frontend && npm run dev) &
FRONTEND_PID=$!

echo ""
echo "✓ LLM Council is running!"
echo "  App:     http://localhost:${FRONTEND_PORT}"
echo "  Backend: http://localhost:${BACKEND_PORT} (proxied at /api)"
echo ""
echo "Running in a container or remote sandbox? Forward port ${FRONTEND_PORT}"
echo "to reach the app; the frontend talks to the backend internally."
echo ""
echo "Press Ctrl+C to stop both servers"

wait
