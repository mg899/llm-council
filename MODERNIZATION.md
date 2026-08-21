# Modernization Review — August 2026

A full pass over the project, in two rounds. The 3-stage council design and the anonymized
peer review are untouched — they're the point of the app and they work.

## Round 2: current council + runtime configuration

### Models

| Role | Model | Why |
|---|---|---|
| Council | `openai/gpt-5.6-sol` | OpenAI's flagship tier (Jul 2026) |
| Council | `google/gemini-3.7-flash` | Aug 13 release; Flash now beats 3.1 Pro on intelligence (56 vs 48), coding (76 vs 69) and agentic (45 vs 23), at $0.375/$1.875 per M tokens |
| Council | `anthropic/claude-opus-5` | Top of the Artificial Analysis intelligence index (63) |
| Council | `x-ai/grok-4.6` | Aug 12 release, $2/$6 per M tokens |
| Chairman | `anthropic/claude-opus-5` | Synthesis is the quality-critical step |
| Titles | `google/gemini-3.5-flash-lite` | Trivial 5-word task, so the cheapest sane option |

Alternates are listed in `backend/config.py`; swap them in `.env` without touching code.

### Everything is configurable from `.env`

`COUNCIL_MODELS`, `CHAIRMAN_MODEL`, `TITLE_MODEL`, `REASONING_EFFORT`,
`USE_STRUCTURED_RANKINGS`, `OPENROUTER_API_URL`, `DATA_DIR`, `HOST`, `PORT` — all overridable,
all documented in `.env.example`. Notable side effects:

- **Fail-fast setup.** A missing `OPENROUTER_API_KEY` now aborts startup with copy-pasteable
  instructions instead of failing on the first model call.
- **Loopback by default.** The backend binds `127.0.0.1` rather than `0.0.0.0`, so it isn't
  exposed to your local network unless you ask for it.
- **Reasoning effort knob.** `REASONING_EFFORT=high` passes through to every council and
  chairman call (unset = provider default). Better deliberation, higher cost.
- **Testable without the network.** Pointing `OPENROUTER_API_URL` at a mock server makes the
  entire flow exercisable offline — see the recipe in `CLAUDE.md`.

### Structured Stage 2 rankings

The most fragile part of the pipeline was regex-scraping `FINAL RANKING:` out of prose. Stage 2
now requests a `json_schema` response (`{"evaluation": ..., "ranking": [...]}`), which every
current council member supports. Text parsing remains as automatic fallback, and both paths
normalize bare letters (`"A"` → `"Response A"`) and drop duplicate labels, so a sloppy ballot
degrades to a partial one instead of corrupting the aggregate. The UI shows the prose
evaluation, never the raw JSON.

### Stage 3 streams

The chairman's answer is what you're actually waiting for and it arrived last, after a long
blank pause. It now streams token by token over the existing SSE channel (`stage3_delta`
events) with a blinking caret while it writes. Stages 1–2 stay batch — they're read via tabs,
not live.

### Cost is visible

Every turn shows a `$0.0421 · 12.3k in / 3.1k out · 9 calls` badge that expands into a
per-stage, per-model table. A council of four frontier models is ~9 API calls per question;
that shouldn't be invisible.

### Efficiency fix found by testing

Stage 2 used to poll all of `COUNCIL_MODELS`, including a model that had just failed Stage 1
and burned its three attempts. Measured against a mock where 1 of 3 models is down, a full
council run took **12.2s**; polling only the models that answered Stage 1 brings it to
**6.2s** (retry attempts halved from 4 to 2) with identical output. Ballots from a model whose
own answer failed were never worth the stall.

### Dev environment plumbing

- Vite dev server proxies `/api` to the backend, so the frontend uses relative URLs — no
  hardcoded `localhost:8001`, no dependence on CORS. `VITE_API_BASE` bypasses the proxy;
  `start.sh` wires `VITE_BACKEND_URL` from your `PORT`.
- `start.sh` checks for `uv`/`npm`, verifies `.env` has a real key, syncs backend deps,
  installs frontend deps on first run, and shuts both servers down cleanly on Ctrl+C.
- `GET /api/config` reports the live council; the UI shows it on the empty state so you can
  confirm your `.env` took effect without reading logs.
- Stream failures now surface in the conversation instead of only the browser console, and a
  total council failure emits a proper `error` event rather than an empty run.

## Round 1: dependency and correctness pass

- **Models refreshed** from the Nov 2025 set (GPT-5.1, Gemini 3 Pro, Sonnet 4.5, Grok 4).
- **Shared pooled HTTP client.** Every model call used to open a fresh `httpx.AsyncClient` — a
  new TCP+TLS handshake per request, ~10 per council turn. Now one pooled client with
  keep-alive, closed via FastAPI lifespan.
- **Retries with backoff** on 408/429/5xx, timeouts, and transport errors (2 retries), instead
  of dropping a model from the council on one blip.
- **Timeouts sized for reasoning models**: 300s read, 10s connect.
- **Stage-2 metadata persisted.** `label_to_model` and aggregate rankings were ephemeral, so
  reloading lost model attribution in Stage 2. Now saved with each assistant message.
- **Atomic conversation writes** (temp file + `os.replace`); corrupt files are skipped when
  listing instead of breaking the whole sidebar.
- **Fixed a real SSE bug.** The frontend parsed each network chunk independently, so any event
  split across chunks — large Stage 1 payloads almost always are — failed to parse and was
  silently dropped, leaving stages stuck on a spinner.
- **React state fixes.** Stream handlers mutated objects held in state; now immutable updates.
- Logging instead of prints, timezone-aware timestamps, dead root `main.py` removed.
- **Tooling:** pytest suite + ruff, dependencies upgraded (FastAPI 0.141, uvicorn 0.52,
  Starlette 1.6, Vite 8, ESLint 10, React 19.2.8).

## Still open, roughly in priority order

1. **Self-ranking bias.** Each model still ranks its own anonymized answer, and models can
   recognize their own style. Cheapest fix: drop each ranker's own response from its ballot —
   the aggregate math already handles unequal vote counts. Shuffling label order per request
   would also stop "Response A" from always being the same model.
2. **Decide on multi-turn.** The input hides after one exchange and the council prompts ignore
   history, so conversations are single-shot by design. Either lean in (rename "New
   Conversation" to "New Question") or feed prior turns into Stage 1 and re-enable the input.
3. **Configurable council from the UI.** `/api/config` is the read half; a settings panel plus
   a `POST` would end the edit-`.env`-and-restart loop. OpenRouter's public `/models` catalog
   could populate a picker.
4. **CI.** ~20 lines of GitHub Actions: `uv sync && ruff check && pytest`, then
   `npm ci && npm run lint && npm run build`.
5. **Prompt caching.** Stage 2 sends the same long response block to every ranker, and Stage 3
   resends everything again. Cache-control breakpoints on the shared prefix would cut input
   cost meaningfully at current volumes.
6. **TypeScript on the frontend** — small enough codebase that migration is cheap, and the
   stage/message shapes deserve types.
7. **SQLite instead of JSON files** if conversation count ever grows (stdlib, no new deps).
8. **Export conversations** to markdown/PDF.

## Deliberately unchanged

- **JSON file storage** — right-sized for a local, single-user tool.
- **The 3-stage flow and anonymization scheme** — the core idea; works as designed.
- **The non-streaming `POST /message` endpoint** — kept for programmatic use even though the
  UI uses the SSE endpoint.
