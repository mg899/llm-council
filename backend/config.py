"""Configuration for the LLM Council."""

import os
from pathlib import Path
from dotenv import load_dotenv

# Project root, so paths and .env lookups work no matter the current directory
PROJECT_ROOT = Path(__file__).resolve().parent.parent

load_dotenv(PROJECT_ROOT / ".env")


def _first_env(*names, default=None):
    """Return the value of the first environment variable that is set."""
    for name in names:
        value = os.getenv(name)
        if value:
            return value
    return default


# OpenRouter API key. Hosted environments inject the key under their own name,
# so accept the common variants instead of requiring a specific one.
OPENROUTER_API_KEY = _first_env(
    "OPENROUTER_API_KEY",
    "openrouter_key",
    "OPENROUTER_KEY",
)

# Council members - list of OpenRouter model identifiers
COUNCIL_MODELS = [
    "openai/gpt-5.1",
    "google/gemini-3.1-pro-preview",
    "anthropic/claude-sonnet-4.5",
    "x-ai/grok-4.6",
]

# Chairman model - synthesizes final response
CHAIRMAN_MODEL = "google/gemini-3.1-pro-preview"

# OpenRouter API endpoint
OPENROUTER_API_URL = "https://openrouter.ai/api/v1/chat/completions"

# Server binding. Defaults to all interfaces so the app is reachable when it
# runs inside a container or a remote sandbox, not just on loopback.
BACKEND_HOST = os.getenv("BACKEND_HOST", "0.0.0.0")
BACKEND_PORT = int(os.getenv("BACKEND_PORT", "8001"))

# Extra allowed CORS origins, comma separated. Only needed when the frontend is
# served from a host the defaults don't cover (see main.py).
CORS_ORIGINS = [
    origin.strip()
    for origin in os.getenv("CORS_ORIGINS", "").split(",")
    if origin.strip()
]

# Data directory for conversation storage
DATA_DIR = os.getenv("DATA_DIR", str(PROJECT_ROOT / "data" / "conversations"))
