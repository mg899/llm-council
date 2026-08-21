"""Configuration for the LLM Council.

Every setting below can be overridden in `.env` (see `.env.example`), so
swapping models or ports never requires editing this file.
"""

import os

from dotenv import load_dotenv

load_dotenv()


def _env_str(name: str, default: str) -> str:
    """Read a string setting, treating blank/whitespace as unset."""
    value = os.getenv(name)
    return value.strip() if value and value.strip() else default


def _env_list(name: str, default: list[str]) -> list[str]:
    """Read a comma-separated list setting (e.g. COUNCIL_MODELS)."""
    raw = os.getenv(name)
    if not raw or not raw.strip():
        return default
    return [item.strip() for item in raw.split(",") if item.strip()]


# OpenRouter API key - required to talk to any model
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY")

# Council members - list of OpenRouter model identifiers.
# Browse https://openrouter.ai/models for the full catalog.
# Alternates worth trying: "openai/gpt-5.6-terra" (cheaper OpenAI tier),
# "google/gemini-3.1-pro-preview", "anthropic/claude-sonnet-5" (cheaper than
# Opus), "deepseek/deepseek-v4-pro" or "moonshotai/kimi-k2.6" (open-weight).
COUNCIL_MODELS = _env_list("COUNCIL_MODELS", [
    "openai/gpt-5.6-sol",
    "google/gemini-3.7-flash",
    "anthropic/claude-opus-5",
    "x-ai/grok-4.6",
])

# Chairman model - synthesizes the final response from the council's work
CHAIRMAN_MODEL = _env_str("CHAIRMAN_MODEL", "anthropic/claude-opus-5")

# Fast, cheap model used only for conversation title generation
TITLE_MODEL = _env_str("TITLE_MODEL", "google/gemini-3.5-flash-lite")

# Optional reasoning effort for council + chairman calls: low | medium | high |
# max (model-dependent). Unset means each provider's own default. Raising this
# improves deliberation quality and raises cost.
REASONING_EFFORT = os.getenv("REASONING_EFFORT", "").strip() or None

# Request a JSON-schema ranking alongside the prose evaluation in Stage 2.
# Falls back to text parsing automatically for models that ignore it.
USE_STRUCTURED_RANKINGS = _env_str("USE_STRUCTURED_RANKINGS", "true").lower() not in (
    "0", "false", "no", "off"
)

# OpenRouter API endpoint (override to point at a mock/proxy for testing)
OPENROUTER_API_URL = _env_str(
    "OPENROUTER_API_URL", "https://openrouter.ai/api/v1/chat/completions"
)

# Data directory for conversation storage
DATA_DIR = _env_str("DATA_DIR", "data/conversations")

# Server bind address. Defaults to loopback so the app isn't exposed to the
# local network; set HOST=0.0.0.0 deliberately if you want that.
HOST = _env_str("HOST", "127.0.0.1")
PORT = int(_env_str("PORT", "8001"))


class ConfigError(RuntimeError):
    """Raised when the app is missing configuration it cannot run without."""


def validate() -> None:
    """Fail fast, with actionable instructions, on an unusable config."""
    if not OPENROUTER_API_KEY:
        raise ConfigError(
            "OPENROUTER_API_KEY is not set.\n"
            "  1. Copy the template:  cp .env.example .env\n"
            "  2. Add your key from https://openrouter.ai/settings/keys\n"
            "  3. Restart the backend."
        )
    if not COUNCIL_MODELS:
        raise ConfigError("COUNCIL_MODELS is empty - the council needs at least one model.")
