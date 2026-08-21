"""OpenRouter API client for making LLM requests."""

import asyncio
import json
import logging
from collections.abc import AsyncIterator
from typing import Any

import httpx

from .config import OPENROUTER_API_KEY, OPENROUTER_API_URL, REASONING_EFFORT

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


def _headers() -> dict[str, str]:
    return {
        "Authorization": f"Bearer {OPENROUTER_API_KEY}",
        "Content-Type": "application/json",
        "X-Title": "LLM Council",
    }


def _build_payload(
    model: str,
    messages: list[dict[str, str]],
    response_format: dict[str, Any] | None = None,
    stream: bool = False,
) -> dict[str, Any]:
    """Assemble a chat-completions payload with the shared council options."""
    payload: dict[str, Any] = {
        "model": model,
        "messages": messages,
        # Ask OpenRouter to report token usage and cost with the response
        "usage": {"include": True},
    }
    if REASONING_EFFORT:
        payload["reasoning"] = {"effort": REASONING_EFFORT}
    if response_format:
        payload["response_format"] = response_format
    if stream:
        payload["stream"] = True
    return payload


def _resolve_timeout(timeout: float | None) -> httpx.Timeout:
    if timeout is None:
        return DEFAULT_TIMEOUT
    return httpx.Timeout(timeout, connect=10.0)


def _log_usage(model: str, usage: dict[str, Any] | None):
    if usage:
        logger.info(
            "%s: %s prompt + %s completion tokens, cost $%s",
            model,
            usage.get('prompt_tokens'),
            usage.get('completion_tokens'),
            usage.get('cost'),
        )


async def query_model(
    model: str,
    messages: list[dict[str, str]],
    timeout: float | None = None,
    response_format: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    """
    Query a single model via OpenRouter API.

    Args:
        model: OpenRouter model identifier (e.g., "anthropic/claude-opus-5")
        messages: List of message dicts with 'role' and 'content'
        timeout: Optional read-timeout override in seconds
        response_format: Optional structured-output spec (e.g. a json_schema)

    Returns:
        Response dict with 'content', optional 'reasoning_details' and 'usage'
        (token counts + cost, as reported by OpenRouter), or None if failed
    """
    payload = _build_payload(model, messages, response_format=response_format)
    request_timeout = _resolve_timeout(timeout)

    for attempt in range(1, MAX_RETRIES + 2):
        try:
            response = await get_client().post(
                OPENROUTER_API_URL,
                headers=_headers(),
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
            _log_usage(model, usage)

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


async def stream_model(
    model: str,
    messages: list[dict[str, str]],
    timeout: float | None = None,
) -> AsyncIterator[dict[str, Any]]:
    """
    Stream a model completion token by token.

    Yields:
        {'type': 'delta', 'text': str} for each content chunk, then exactly one
        {'type': 'done', 'result': {...} | None} with the assembled response.
        `result` is None only if the request failed before any content arrived.
    """
    payload = _build_payload(model, messages, stream=True)
    request_timeout = _resolve_timeout(timeout)

    for attempt in range(1, MAX_RETRIES + 2):
        parts: list[str] = []
        usage: dict[str, Any] | None = None

        try:
            async with get_client().stream(
                "POST",
                OPENROUTER_API_URL,
                headers=_headers(),
                json=payload,
                timeout=request_timeout,
            ) as response:
                if response.status_code in RETRYABLE_STATUS_CODES and attempt <= MAX_RETRIES:
                    await response.aread()
                    logger.warning(
                        "Model %s returned HTTP %d while streaming (attempt %d/%d), retrying...",
                        model, response.status_code, attempt, MAX_RETRIES + 1,
                    )
                    await asyncio.sleep(2 ** attempt)
                    continue

                response.raise_for_status()

                async for line in response.aiter_lines():
                    # OpenRouter sends ": OPENROUTER PROCESSING" keep-alive comments
                    if not line or not line.startswith("data: "):
                        continue
                    data = line[6:].strip()
                    if data == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data)
                    except json.JSONDecodeError:
                        logger.warning("Skipping unparseable stream chunk from %s", model)
                        continue

                    if chunk.get('usage'):
                        usage = chunk['usage']

                    for choice in chunk.get('choices') or []:
                        text = (choice.get('delta') or {}).get('content')
                        if text:
                            parts.append(text)
                            yield {'type': 'delta', 'text': text}

            _log_usage(model, usage)
            yield {
                'type': 'done',
                'result': {
                    'content': ''.join(parts),
                    'reasoning_details': None,
                    'usage': usage,
                },
            }
            return

        except (httpx.TimeoutException, httpx.TransportError) as e:
            # Only safe to retry while nothing has been emitted to the client
            if not parts and attempt <= MAX_RETRIES:
                logger.warning(
                    "Transient error streaming %s (attempt %d/%d): %r, retrying...",
                    model, attempt, MAX_RETRIES + 1, e,
                )
                await asyncio.sleep(2 ** attempt)
                continue
            logger.error("Streaming %s failed: %r", model, e)
            yield {
                'type': 'done',
                'result': (
                    {'content': ''.join(parts), 'reasoning_details': None, 'usage': usage}
                    if parts else None
                ),
            }
            return

        except Exception as e:
            logger.error("Error streaming model %s: %r", model, e)
            yield {
                'type': 'done',
                'result': (
                    {'content': ''.join(parts), 'reasoning_details': None, 'usage': usage}
                    if parts else None
                ),
            }
            return


async def query_models_parallel(
    models: list[str],
    messages: list[dict[str, str]],
    response_format: dict[str, Any] | None = None,
) -> dict[str, dict[str, Any] | None]:
    """
    Query multiple models in parallel.

    Args:
        models: List of OpenRouter model identifiers
        messages: List of message dicts to send to each model
        response_format: Optional structured-output spec applied to every call

    Returns:
        Dict mapping model identifier to response dict (or None if failed)
    """
    tasks = [
        query_model(model, messages, response_format=response_format) for model in models
    ]
    responses = await asyncio.gather(*tasks)
    return {model: response for model, response in zip(models, responses)}
