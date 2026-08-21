#!/usr/bin/env bash
#
# LLM Council - start both servers with a few sanity checks first.

set -euo pipefail

cd "$(dirname "$0")"

fail() { printf '\nError: %s\n\n' "$1" >&2; exit 1; }

# --- Preflight ------------------------------------------------------------
command -v uv >/dev/null 2>&1 || fail "uv is not installed. See https://docs.astral.sh/uv/"
command -v npm >/dev/null 2>&1 || fail "npm is not installed. Install Node.js 20+."

# A key in the environment is as good as one in .env - hosted environments
# inject it directly, and there may be no .env file at all.
if [ -n "${OPENROUTER_API_KEY:-}" ] || [ -n "${openrouter_key:-}" ]; then
    :
elif [ ! -f .env ]; then
    fail "No OpenRouter API key found.
  Either set OPENROUTER_API_KEY in the environment, or create a .env file:
    cp .env.example .env
  then add your key from https://openrouter.ai/settings/keys"
elif ! grep -qE '^OPENROUTER_API_KEY=.+' .env || grep -qE '^OPENROUTER_API_KEY=sk-or-v1-\.\.\.$' .env; then
    fail "OPENROUTER_API_KEY is not set in .env.
  Add your key from https://openrouter.ai/settings/keys"
fi

# Backend port: honor PORT from the environment, else .env, so both halves agree
BACKEND_PORT="${PORT:-}"
if [ -z "$BACKEND_PORT" ] && [ -f .env ]; then
    BACKEND_PORT="$(grep -E '^PORT=' .env | tail -1 | cut -d= -f2- | tr -d '[:space:]' || true)"
fi
BACKEND_PORT="${BACKEND_PORT:-8001}"
FRONTEND_PORT="${FRONTEND_PORT:-5173}"

echo "Starting LLM Council..."
echo ""

# --- Dependencies ---------------------------------------------------------
echo "Syncing backend dependencies..."
uv sync --quiet

if [ ! -d frontend/node_modules ]; then
    echo "Installing frontend dependencies (first run)..."
    (cd frontend && npm install --no-audit --no-fund)
fi

# --- Run ------------------------------------------------------------------
cleanup() {
    trap - SIGINT SIGTERM EXIT
    echo ""
    echo "Shutting down..."
    kill 0 2>/dev/null || true
}
trap cleanup SIGINT SIGTERM EXIT

echo "Starting backend on http://localhost:${BACKEND_PORT}..."
uv run python -m backend.main &

echo "Starting frontend on http://localhost:${FRONTEND_PORT}..."
(cd frontend && VITE_BACKEND_URL="http://127.0.0.1:${BACKEND_PORT}" \
    FRONTEND_PORT="${FRONTEND_PORT}" npm run dev) &

echo ""
echo "✓ LLM Council is running!"
echo "  Open:     http://localhost:${FRONTEND_PORT}"
echo "  Backend:  http://localhost:${BACKEND_PORT}"
echo ""
echo "In a container? Forward port ${FRONTEND_PORT} - the frontend reaches the"
echo "backend internally, so it can stay on loopback."
echo ""
echo "Press Ctrl+C to stop both servers"

wait
