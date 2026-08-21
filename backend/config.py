"""Configuration for the LLM Council."""

import os

from dotenv import load_dotenv

load_dotenv()

# OpenRouter API key
OPENROUTER_API_KEY = os.getenv("OPENROUTER_API_KEY")

# Council members - list of OpenRouter model identifiers.
# Browse https://openrouter.ai/models for the full catalog.
# Other strong picks (Aug 2026): "anthropic/claude-opus-5" (max quality, pricier),
# "openai/gpt-5.6-terra" (cheaper OpenAI tier), "deepseek/deepseek-v4-pro" and
# "moonshotai/kimi-k2.6" (open-weight).
COUNCIL_MODELS = [
    "openai/gpt-5.6-sol",
    "google/gemini-3.1-pro-preview",
    "anthropic/claude-sonnet-5",
    "x-ai/grok-4.6",
]

# Chairman model - synthesizes final response
CHAIRMAN_MODEL = "google/gemini-3.1-pro-preview"

# Fast, cheap model used for conversation title generation
TITLE_MODEL = "google/gemini-3.5-flash"

# OpenRouter API endpoint
OPENROUTER_API_URL = "https://openrouter.ai/api/v1/chat/completions"

# Data directory for conversation storage
DATA_DIR = "data/conversations"
