"""FastAPI backend for LLM Council."""

import asyncio
import json
import logging
import uuid
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from . import config, storage
from .council import (
    calculate_aggregate_rankings,
    generate_conversation_title,
    run_full_council,
    stage1_collect_responses,
    stage2_collect_rankings,
    stream_stage3_synthesis,
)
from .openrouter import close_client

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Fail fast on unusable configuration rather than at first model call
    config.validate()
    logger.info("Council: %s", ", ".join(config.COUNCIL_MODELS))
    logger.info("Chairman: %s | Titles: %s", config.CHAIRMAN_MODEL, config.TITLE_MODEL)
    if config.REASONING_EFFORT:
        logger.info("Reasoning effort: %s", config.REASONING_EFFORT)
    yield
    # Close the pooled OpenRouter HTTP client on shutdown
    await close_client()


app = FastAPI(title="LLM Council API", lifespan=lifespan)

# Allow direct browser access from the Vite dev server. Not needed when the
# frontend uses the Vite proxy (same origin), but harmless and useful if it
# is pointed straight at this port via VITE_API_BASE.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://localhost:3000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class CreateConversationRequest(BaseModel):
    """Request to create a new conversation."""


class SendMessageRequest(BaseModel):
    """Request to send a message in a conversation."""
    content: str


class ConversationMetadata(BaseModel):
    """Conversation metadata for list view."""
    id: str
    created_at: str
    title: str
    message_count: int


class Conversation(BaseModel):
    """Full conversation with all messages."""
    id: str
    created_at: str
    title: str
    messages: list[dict[str, Any]]


@app.get("/")
async def root():
    """Health check endpoint."""
    return {"status": "ok", "service": "LLM Council API"}


@app.get("/api/config")
async def get_config():
    """Expose the active council so the UI can show who is on it."""
    return {
        "council_models": config.COUNCIL_MODELS,
        "chairman_model": config.CHAIRMAN_MODEL,
        "reasoning_effort": config.REASONING_EFFORT,
    }


@app.get("/api/conversations", response_model=list[ConversationMetadata])
async def list_conversations():
    """List all conversations (metadata only)."""
    return storage.list_conversations()


@app.post("/api/conversations", response_model=Conversation)
async def create_conversation(request: CreateConversationRequest):
    """Create a new conversation."""
    conversation_id = str(uuid.uuid4())
    conversation = storage.create_conversation(conversation_id)
    return conversation


@app.get("/api/conversations/{conversation_id}", response_model=Conversation)
async def get_conversation(conversation_id: str):
    """Get a specific conversation with all its messages."""
    conversation = storage.get_conversation(conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return conversation


@app.post("/api/conversations/{conversation_id}/message")
async def send_message(conversation_id: str, request: SendMessageRequest):
    """
    Send a message and run the 3-stage council process.
    Returns the complete response with all stages.
    """
    # Check if conversation exists
    conversation = storage.get_conversation(conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="Conversation not found")

    # Check if this is the first message
    is_first_message = len(conversation["messages"]) == 0

    # Add user message
    storage.add_user_message(conversation_id, request.content)

    # If this is the first message, generate a title
    if is_first_message:
        title = await generate_conversation_title(request.content)
        storage.update_conversation_title(conversation_id, title)

    # Run the 3-stage council process
    stage1_results, stage2_results, stage3_result, metadata = await run_full_council(
        request.content
    )

    # Add assistant message with all stages
    storage.add_assistant_message(
        conversation_id,
        stage1_results,
        stage2_results,
        stage3_result,
        metadata
    )

    # Return the complete response with metadata
    return {
        "stage1": stage1_results,
        "stage2": stage2_results,
        "stage3": stage3_result,
        "metadata": metadata
    }


def _sse(event_type: str, **fields) -> str:
    """Format one Server-Sent Event line."""
    return f"data: {json.dumps({'type': event_type, **fields})}\n\n"


@app.post("/api/conversations/{conversation_id}/message/stream")
async def send_message_stream(conversation_id: str, request: SendMessageRequest):
    """
    Send a message and stream the 3-stage council process.
    Returns Server-Sent Events as each stage completes.
    """
    # Check if conversation exists
    conversation = storage.get_conversation(conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail="Conversation not found")

    # Check if this is the first message
    is_first_message = len(conversation["messages"]) == 0

    async def event_generator():
        try:
            # Add user message
            storage.add_user_message(conversation_id, request.content)

            # Start title generation in parallel (don't await yet)
            title_task = None
            if is_first_message:
                title_task = asyncio.create_task(generate_conversation_title(request.content))

            # Stage 1: Collect responses
            yield _sse('stage1_start')
            stage1_results = await stage1_collect_responses(request.content)
            yield _sse('stage1_complete', data=stage1_results)

            if not stage1_results:
                yield _sse('error', message='All council models failed to respond.')
                return

            # Stage 2: Collect rankings
            yield _sse('stage2_start')
            stage2_results, label_to_model = await stage2_collect_rankings(
                request.content, stage1_results
            )
            aggregate_rankings = calculate_aggregate_rankings(stage2_results, label_to_model)
            yield _sse(
                'stage2_complete',
                data=stage2_results,
                metadata={
                    'label_to_model': label_to_model,
                    'aggregate_rankings': aggregate_rankings,
                },
            )

            # Stage 3: Synthesize final answer, streamed token by token
            yield _sse('stage3_start', model=config.CHAIRMAN_MODEL)
            stage3_result = None
            async for chunk in stream_stage3_synthesis(
                request.content, stage1_results, stage2_results
            ):
                if chunk['type'] == 'delta':
                    yield _sse('stage3_delta', text=chunk['text'])
                else:
                    stage3_result = chunk['result']
            yield _sse('stage3_complete', data=stage3_result)

            # Wait for title generation if it was started
            if title_task:
                title = await title_task
                storage.update_conversation_title(conversation_id, title)
                yield _sse('title_complete', data={'title': title})

            # Save complete assistant message
            storage.add_assistant_message(
                conversation_id,
                stage1_results,
                stage2_results,
                stage3_result,
                {"label_to_model": label_to_model, "aggregate_rankings": aggregate_rankings}
            )

            # Send completion event
            yield _sse('complete')

        except Exception as e:
            logger.exception("Council run failed for conversation %s", conversation_id)
            yield _sse('error', message=str(e))

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            # Disable proxy buffering so stages arrive as they finish
            "X-Accel-Buffering": "no",
        }
    )


if __name__ == "__main__":
    import sys

    import uvicorn

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    try:
        config.validate()
    except config.ConfigError as e:
        print(f"\nConfiguration error:\n{e}\n", file=sys.stderr)
        sys.exit(1)

    uvicorn.run(app, host=config.HOST, port=config.PORT)
