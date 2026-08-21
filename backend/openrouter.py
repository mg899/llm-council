"""OpenRouter API client for making LLM requests."""

import asyncio
import logging
from typing import Any

import httpx

from .config import OPENROUTER_API_KEY, OPENROUTER_API_URL

logger = logging.getLogger(__name__)

# Generous read timeout: frontier reasoning models can think for minutes.
DEFAULT_TIMEOUT = httpx.Timeout(connect=10.0, read=300.0, write=30.0, pool=10.0)

# Transient failures are retried with exponential backoff (2s, 4s).
MAX_RETRIES = 2
RETRYABLE_STATUS_CODES = {408, 429, 500, 502, 503, 504}

# One shared client for all requests: connection pooling + TLS reuse instead of
# a new handshake per model call.
_client: httpx.AsyncClient | None = None


def get_client() -> httpx.AsyncClient:
    """Return the shared AsyncClient, creating it on first use."""
    global _client
    if _client is None or _client.is_closed:
        _client = httpx.AsyncClient(
            timeout=DEFAULT_TIMEOUT,
            limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
        )
    return _client


async def close_client():
    """Close the shared client (called on app shutdown)."""
    global _client
    if _client is not None and not _client.is_closed:
        await _client.aclose()
    _client = None


async def query_model(
    model: str,
    messages: list[dict[str, str]],
    timeout: float | None = None
) -> dict[str, Any] | None:
    """
    Query a single model via OpenRouter API.

    Args:
        model: OpenRouter model identifier (e.g., "openai/gpt-5.6-sol")
        messages: List of message dicts with 'role' and 'content'
        timeout: Optional read-timeout override in seconds

    Returns:
        Response dict with 'content', optional 'reasoning_details' and 'usage'
        (token counts + cost, as reported by OpenRouter), or None if failed
    """
    headers = {
        "Authorization": f"Bearer {OPENROUTER_API_KEY}",
        "Content-Type": "application/json",
        "X-Title": "LLM Council",
    }

    payload = {
        "model": model,
        "messages": messages,
        # Ask OpenRouter to report token usage and cost with the response
        "usage": {"include": True},
    }

    request_timeout = (
        DEFAULT_TIMEOUT if timeout is None
        else httpx.Timeout(timeout, connect=10.0)
    )

    for attempt in range(1, MAX_RETRIES + 2):
        try:
            response = await get_client().post(
                OPENROUTER_API_URL,
                headers=headers,
                json=payload,
                timeout=request_timeout,
            )

            if response.status_code in RETRYABLE_STATUS_CODES and attempt <= MAX_RETRIES:
                logger.warning(
                    "Model %s returned HTTP %d (attempt %d/%d), retrying...",
                    model, response.status_code, attempt, MAX_RETRIES + 1,
                )
                await asyncio.sleep(2 ** attempt)
                continue

            response.raise_for_status()

            data = response.json()
            message = data['choices'][0]['message']
            usage = data.get('usage')
            if usage:
                logger.info(
                    "%s: %s prompt + %s completion tokens, cost $%s",
                    model,
                    usage.get('prompt_tokens'),
                    usage.get('completion_tokens'),
                    usage.get('cost'),
                )

            return {
                # Reasoning models may return content=None alongside
                # reasoning_details; normalize to an empty string
                'content': message.get('content') or '',
                'reasoning_details': message.get('reasoning_details'),
                'usage': usage,
            }

        except (httpx.TimeoutException, httpx.TransportError) as e:
            if attempt <= MAX_RETRIES:
                logger.warning(
                    "Transient error querying %s (attempt %d/%d): %r, retrying...",
                    model, attempt, MAX_RETRIES + 1, e,
                )
                await asyncio.sleep(2 ** attempt)
                continue
            logger.error("Model %s failed after %d attempts: %r", model, attempt, e)
            return None

        except Exception as e:
            logger.error("Error querying model %s: %r", model, e)
            return None

    return None


async def query_models_parallel(
    models: list[str],
    messages: list[dict[str, str]]
) -> dict[str, dict[str, Any] | None]:
    """
    Query multiple models in parallel.

    Args:
        models: List of OpenRouter model identifiers
        messages: List of message dicts to send to each model

    Returns:
        Dict mapping model identifier to response dict (or None if failed)
    """
    tasks = [query_model(model, messages) for model in models]
    responses = await asyncio.gather(*tasks)
    return {model: response for model, response in zip(models, responses)}
