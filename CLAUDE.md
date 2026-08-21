# CLAUDE.md - Technical Notes for LLM Council

This file contains technical details, architectural decisions, and important implementation notes for future development sessions.

## Project Overview

LLM Council is a 3-stage deliberation system where multiple LLMs collaboratively answer user questions. The key innovation is anonymized peer review in Stage 2, preventing models from playing favorites.

## Architecture

### Backend Structure (`backend/`)

**`config.py`**
- Every setting is overridable from `.env` — see `.env.example`. Defaults live here.
- `COUNCIL_MODELS` (comma-separated in env), `CHAIRMAN_MODEL`, `TITLE_MODEL`
- `REASONING_EFFORT` (optional low/medium/high/max, unset = provider default)
- `USE_STRUCTURED_RANKINGS` (default true; Stage 2 asks for JSON, falls back to text parsing)
- `OPENROUTER_API_URL` (override to point at a mock server for offline testing)
- `HOST`/`PORT` — defaults to **127.0.0.1:8001** (loopback, not 0.0.0.0; port 8000 was taken)
- `validate()` raises `ConfigError` with setup instructions when the API key is missing;
  called at app startup and by `__main__` before uvicorn boots
- API key is read from the first of `OPENROUTER_API_KEY`, `openrouter_key`, or
  `OPENROUTER_KEY` that is set, so a hosted environment can inject it under its
  own name without the key being copied into `.env`

**`openrouter.py`**
- `query_model()`: Single async model query
- `query_models_parallel()`: Parallel queries using `asyncio.gather()`
- Returns dict with 'content', optional 'reasoning_details', and 'usage' (tokens + cost)
- Shared pooled `httpx.AsyncClient` (module-level, closed via FastAPI lifespan) — do not create per-request clients
- Retries transient failures (408/429/5xx, timeouts) up to 2 times with exponential backoff
- Read timeout is 300s to accommodate reasoning models; title generation passes a 30s override
- `stream_model()`: async generator yielding `{'type':'delta','text':...}` chunks then one
  `{'type':'done','result':...}`; skips OpenRouter's `: OPENROUTER PROCESSING` keep-alives,
  and only retries while nothing has been emitted downstream
- `_build_payload()` centralizes usage accounting, reasoning effort, and response_format
- Graceful degradation: returns None on failure, continues with successful responses

**`council.py`** - The Core Logic
- `stage1_collect_responses()`: Parallel queries to all council models
- `stage2_collect_rankings()`:
  - Only polls models that answered Stage 1 — re-querying a model that just burned its
    retries stalls the stage for no ballots in return
  - Requests a `json_schema` response (`RANKING_RESPONSE_FORMAT`) when structured rankings
    are on; `parse_structured_ranking()` handles it, regex parsing is the fallback
  - Anonymizes responses as "Response A, B, C, etc."
  - Creates `label_to_model` mapping for de-anonymization
  - Prompts models to evaluate and rank (with strict format requirements)
  - Returns tuple: (rankings_list, label_to_model_dict)
  - Each ranking includes both raw text and `parsed_ranking` list
- `stage3_synthesize_final()`: Chairman synthesizes from all responses + rankings
- `parse_ranking_from_text()`: Extracts "FINAL RANKING:" section, handles numbered lists,
  bold labels, and plain format; normalizes bare letters and drops duplicate labels
- `stream_stage3_synthesis()`: streaming twin of `stage3_synthesize_final()`, sharing one
  prompt builder (`_build_chairman_prompt`)
- `calculate_aggregate_rankings()`: Computes average rank position across all peer evaluations

**`storage.py`**
- JSON-based conversation storage in `data/conversations/`
- Each conversation: `{id, created_at, title, messages[]}`
- Assistant messages contain: `{role, stage1, stage2, stage3, metadata}`
- Metadata (label_to_model, aggregate_rankings) IS persisted with each assistant message
  (conversations saved before Aug 2026 lack it and degrade gracefully in the UI)
- Writes are atomic (temp file + `os.replace`); corrupt files are skipped when listing

**`main.py`**
- FastAPI app with CORS enabled for localhost:5173 and localhost:3000
- POST `/api/conversations/{id}/message` runs all stages and returns them in one response
- POST `/api/conversations/{id}/message/stream` is what the frontend uses: Server-Sent Events
  emitting stageN_start/stageN_complete/title_complete/complete/error events as stages finish
- Stage 3 additionally emits `stage3_delta` events (token-level streaming); `stage3_start`
  carries the chairman model so the UI can label the answer before text arrives
- GET `/api/config` exposes the active council so the UI can display it
- Emits an `error` event when every council model fails, instead of a silent empty run
- Metadata includes: label_to_model mapping and aggregate_rankings

### Frontend Structure (`frontend/src/`)

**`App.jsx`**
- Main orchestration: manages conversations list and current conversation
- Consumes the SSE stream via `api.sendMessageStream()` and progressively fills in the
  in-flight assistant message as stage events arrive (immutable updates via `updateLastMessage`)
- Accumulates `stage3_delta` text so the chairman's answer types out live
- Fetches `/api/config` on mount to show the active council on the empty state
- Metadata arrives with the stage2_complete event and is also persisted by the backend

**`components/ChatInterface.jsx`**
- Multiline textarea (3 rows, resizable)
- Enter to send, Shift+Enter for new line
- User messages wrapped in markdown-content class for padding

**`components/Stage1.jsx`**
- Tab view of individual model responses
- ReactMarkdown rendering with markdown-content wrapper

**`components/Stage2.jsx`**
- **Critical Feature**: Tab view showing RAW evaluation text from each model
- De-anonymization happens CLIENT-SIDE for display (models receive anonymous labels)
- Shows "Extracted Ranking" below each evaluation so users can validate parsing
- Aggregate rankings shown with average position and vote count
- Explanatory text clarifies that boldface model names are for readability only

**`components/TurnCost.jsx`**
- Sums `usage` across every stage of a turn into a `$cost / tokens / calls` badge
- Expands into a per-stage, per-model table

**`components/Stage3.jsx`**
- Final synthesized answer from chairman
- Renders a blinking caret while `finalResponse.streaming` is true
- Green-tinted background (#f0fff0) to highlight conclusion

**Styling (`*.css`)**
- Light mode theme (not dark mode)
- Primary color: #4a90e2 (blue)
- Global markdown styling in `index.css` with `.markdown-content` class
- 12px padding on all markdown content to prevent cluttered appearance

## Key Design Decisions

### Stage 2 Output Format
Two paths, both ending in a `parsed_ranking` list:

1. **Structured (default).** The request carries a `json_schema` response format and the model
   returns `{"evaluation": "...", "ranking": ["Response C", ...]}`. The UI shows the
   `evaluation` prose, never the raw JSON envelope.
2. **Text fallback.** With `USE_STRUCTURED_RANKINGS=false`, or when a model ignores the schema,
   the prompt asks for a `FINAL RANKING:` section as a numbered list and the regex parser
   handles it.

Parsing normalizes bare letters (`"A"` → `"Response A"`) and drops duplicate labels, so a
sloppy ballot degrades to a partial one rather than corrupting the aggregate.

### De-anonymization Strategy
- Models receive: "Response A", "Response B", etc.
- Backend creates mapping: `{"Response A": "openai/gpt-5.6-sol", ...}`
- Frontend displays model names in **bold** for readability
- Users see explanation that original evaluation used anonymous labels
- This prevents bias while maintaining transparency

### Error Handling Philosophy
- Continue with successful responses if some models fail (graceful degradation)
- Never fail the entire request due to single model failure
- Log errors but don't expose to user unless all models fail

### UI/UX Transparency
- All raw outputs are inspectable via tabs
- Parsed rankings shown below raw text for validation
- Users can verify system's interpretation of model outputs
- This builds trust and allows debugging of edge cases

## Important Implementation Details

### Relative Imports
All backend modules use relative imports (e.g., `from .config import ...`) not absolute imports. This is critical for Python's module system to work correctly when running as `python -m backend.main`.

### Port Configuration
- Backend: 8001 (changed from 8000 to avoid conflict) — set `PORT` in `.env` to change
- Frontend: 5173 (Vite default)
- The Vite dev server proxies `/api` to the backend, so the frontend uses relative URLs.
  `start.sh` passes `VITE_BACKEND_URL` through automatically; `VITE_API_BASE` bypasses the
  proxy if you want the browser to hit the backend directly.

### Markdown Rendering
All ReactMarkdown components must be wrapped in `<div className="markdown-content">` for proper spacing. This class is defined globally in `index.css`.

### Model Configuration
Defaults live in `backend/config.py` and are overridable via `.env` (no code edit needed to
swap the council). Chairman can be the same as, or different from, council members. Current
default: Claude Opus 5 as chairman and on the council, Gemini 3.7 Flash for the Google seat
(Flash overtook 3.1 Pro on intelligence/coding/agentic benchmarks), `gemini-3.5-flash-lite`
for titles.

## Common Gotchas

1. **Module Import Errors**: Always run backend as `python -m backend.main` from project root, not from backend directory
2. **CORS Issues**: Frontend must match allowed origins in `main.py` CORS middleware
3. **Ranking Parse Failures**: If models don't follow format, fallback regex extracts any "Response X" patterns in order
4. **Old Conversations**: Assistant messages saved before metadata persistence (Aug 2026) have no `metadata` field; the UI falls back to anonymous labels for them

## Future Enhancement Ideas

See `MODERNIZATION.md` for the full prioritized list. Still open:

- Exclude each ranker's own response from its ballot (self-ranking bias)
- Decide on multi-turn: the input hides after one exchange and council prompts ignore history,
  so conversations are single-shot by design
- Configurable council/chairman from the UI (the `/api/config` endpoint is the read half)
- Export conversations to markdown/PDF
- CI workflow; TypeScript on the frontend

Done in Aug 2026: structured Stage 2 outputs, Stage 3 token streaming, per-turn cost display,
env-driven configuration.

## Testing Notes

- `uv run pytest` — unit tests for ranking parsing, aggregation, and storage (offline, no API key needed)
- `uv run ruff check backend tests` — linting
- `cd frontend && npm run lint && npm run build` — frontend checks
- To try a new model identifier before adding it to the council, check its page on openrouter.ai (e.g. openrouter.ai/anthropic/claude-opus-5)

### Offline end-to-end testing

`OPENROUTER_API_URL` makes the whole flow testable with no API key and no network. Point it at
a small FastAPI mock that returns canned completions (branch on the prompt text to serve Stage
1 / Stage 2 / chairman / title content, honor `stream: true` with SSE chunks, and return a
`usage` block), then:

```bash
OPENROUTER_API_KEY=test OPENROUTER_API_URL=http://127.0.0.1:8899/v1/chat/completions \
  DATA_DIR=/tmp/council-test PORT=8011 uv run python -m backend.main
```

Driving `POST /api/conversations/{id}/message/stream` with curl then exercises streaming,
structured rankings, cost accounting, and persistence in one shot. Add a model that always
returns 500 to the council to verify graceful degradation.

## Data Flow Summary

```
User Query
    ↓
Stage 1: Parallel queries → [individual responses]
    ↓
Stage 2: Anonymize → Parallel ranking queries → [evaluations + parsed rankings]
    ↓
Aggregate Rankings Calculation → [sorted by avg position]
    ↓
Stage 3: Chairman synthesis with full context
    ↓
Return: {stage1, stage2, stage3, metadata}
    ↓
Frontend: Display with tabs + validation UI
```

The entire flow is async/parallel where possible to minimize latency. The frontend consumes
the SSE endpoint, so each stage renders as soon as it completes rather than waiting for the
whole flow.

## Running Outside a Local Dev Machine

The backend binds `127.0.0.1` by default on purpose. In a container that is
still the right default: expose only the Vite port (`host: true`,
`allowedHosts: true` in `frontend/vite.config.js`, `FRONTEND_PORT` to move it)
and let it proxy `/api` to the backend over loopback. Nothing needs the backend
port to be externally reachable.

`start.sh` accepts the key from the environment as well as from `.env`, and only
insists on a `.env` file when the environment has no key at all.
