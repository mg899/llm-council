# Modernization Review — August 2026

A full pass over the project: what was updated now, and a prioritized list of what's worth
doing next. The 3-stage council design and the anonymized peer review are untouched — they're
the point of the app and they work.

## 1. What changed in this pass

### Council models (verified against the live OpenRouter catalog, Aug 2026)

| Role | Before (Nov 2025) | After | Notes |
|---|---|---|---|
| Council | `openai/gpt-5.1` | `openai/gpt-5.6-sol` | OpenAI flagship tier, released Jul 2026 |
| Council | `google/gemini-3-pro-preview` | `google/gemini-3.1-pro-preview` | Feb 2026, $2/$12 per M tokens |
| Council | `anthropic/claude-sonnet-4.5` | `anthropic/claude-sonnet-5` | Jun 2026, $2/$10 per M tokens |
| Council | `x-ai/grok-4` | `x-ai/grok-4.6` | Aug 2026, $2/$6 per M tokens |
| Chairman | `google/gemini-3-pro-preview` | `google/gemini-3.1-pro-preview` | kept Gemini per existing preference |
| Titles | `google/gemini-2.5-flash` (hardcoded) | `google/gemini-3.5-flash` via `TITLE_MODEL` | now configurable in `config.py` |

Swaps worth considering, listed in `config.py`: `anthropic/claude-opus-5` for maximum quality
($5/$25), `openai/gpt-5.6-terra` to save money, `deepseek/deepseek-v4-pro` or
`moonshotai/kimi-k2.6` for open-weight diversity on the council.

### Efficiency and robustness fixes (implemented)

- **Shared pooled HTTP client.** Previously every model call created a fresh
  `httpx.AsyncClient` — a new TCP+TLS handshake for each of the ~10 requests per council turn.
  Now one client with keep-alive connections serves all requests, closed cleanly via FastAPI
  lifespan.
- **Retries with backoff.** Transient failures (408/429/5xx, timeouts, transport errors) retry
  up to 2 times with exponential backoff instead of instantly knocking a model off the council.
- **Timeouts fit reasoning models.** Read timeout raised 120s → 300s (frontier models can think
  for minutes on hard prompts); connect timeout separated at 10s so a dead network still fails
  fast.
- **Cost/usage tracking groundwork.** Every OpenRouter call now requests usage accounting
  (`usage: {include: true}`); token counts and dollar cost are logged per call and stored with
  each stage result in the conversation JSON.
- **Stage-2 metadata persisted.** `label_to_model` and aggregate rankings used to be ephemeral —
  reload the app and old conversations lost model attribution in Stage 2. They're now saved with
  each assistant message (conversations saved before this change will still lack them).
- **Atomic conversation writes.** Saves go to a temp file then `os.replace`, so a crash mid-write
  can't corrupt a conversation. Corrupt/foreign files are skipped (with a warning) instead of
  breaking the whole conversation list.
- **Fixed a real SSE parsing bug.** The frontend parsed each network chunk independently; an
  event split across chunks (large Stage 1 payloads almost always are) failed to parse and was
  silently dropped, leaving stages stuck loading. The stream reader now buffers partial lines and
  decodes multi-byte characters safely.
- **React state fixed.** Stream event handlers mutated message objects held in state (breaks
  under StrictMode); now immutable updates. Selecting/creating conversations fetches in event
  handlers instead of effects; creating no longer triggers a redundant refetch.
- **Logging instead of prints**, timezone-aware timestamps instead of the deprecated
  `datetime.utcnow()`, dead `main.py` scaffolding removed, `.env.example` added.

### Toolchain (implemented)

- **Tests:** `pytest` suite (12 tests) covering the ranking parser, aggregate scoring, and
  storage round-trips/atomicity — the fragile logic. Run: `uv run pytest`.
- **Lint:** `ruff` wired in with typing modernized to 3.10+ built-in generics. Run:
  `uv run ruff check backend tests`.
- **Dependencies refreshed:** backend lockfile upgraded (FastAPI 0.121→0.141, Starlette →1.6,
  uvicorn 0.38→0.52, pydantic 2.13); frontend to Vite 8, ESLint 10, React 19.2.8. Backend boots
  and serves; frontend lints and builds clean.

## 2. Recommended next steps, prioritized

### High value

1. **Structured outputs for Stage 2 rankings.** The regex parse of `FINAL RANKING:` is the most
   fragile part of the system. All four council members advertise structured-output support on
   OpenRouter now; request the ranking as JSON alongside the prose evaluation:

   ```python
   payload["response_format"] = {
       "type": "json_schema",
       "json_schema": {
           "name": "ranking",
           "strict": True,
           "schema": {
               "type": "object",
               "properties": {
                   "evaluation": {"type": "string"},
                   "ranking": {"type": "array", "items": {"type": "string"}},
               },
               "required": ["evaluation", "ranking"],
               "additionalProperties": False,
           },
       },
   }
   ```

   Keep `parse_ranking_from_text` as the fallback for models that ignore/lack the feature. This
   eliminates parse failures instead of patching around them.

2. **Token-level streaming for Stage 3.** The chairman's answer is what the user is actually
   waiting for, and it arrives last. Pass `stream: true` for the chairman call and forward
   deltas over the existing SSE channel (`stage3_delta` events). Stages 1–2 can stay batch —
   they're consumed via tabs, not read live.

3. **Show per-turn cost in the UI.** Usage is now captured and persisted per stage result; sum
   `usage.cost` across a turn and render a small badge on each assistant message. A council of
   four flagships isn't cheap — surfacing the spend per question is both honest and useful.

### Design improvements

4. **Reduce self-ranking bias.** Each model currently ranks its own (anonymized) answer, and
   models can recognize their own style. Cheapest fix: exclude each ranker's own response from
   its ballot — the aggregate math already tolerates unequal vote counts. Also consider
   shuffling label order per request so "Response A" isn't always the same model.

5. **Decide on multi-turn.** The UI hides the input after one exchange, and the council prompts
   ignore history, so conversations are single-shot by design. Either lean in (rename "New
   Conversation" to "New Question") or support follow-ups by feeding prior turns into Stage 1
   and re-enabling the input.

6. **Configurable council from the UI.** A `GET /api/models` endpoint exposing
   `COUNCIL_MODELS`/`CHAIRMAN_MODEL` plus a settings panel would end the edit-config-and-restart
   loop; OpenRouter's public `/models` catalog could feed a picker.

### Nice to have

7. **SQLite instead of JSON files** (stdlib, no new deps) if conversation count grows — JSON is
   fine at current single-user scale.
8. **CI.** A ~20-line GitHub Actions workflow: `uv sync && ruff check && pytest` plus
   `npm ci && npm run lint && npm run build`.
9. **TypeScript on the frontend** — the codebase is small enough that migration is cheap, and
   the stage/message shapes deserve types.
10. **Surface stream errors in the UI** — they currently go to the console only; a failed stage
    should show a visible error state and ideally a retry.
11. **OpenRouter niceties:** provider routing preferences (e.g. sort by throughput), per-model
    `reasoning` effort controls, and prompt caching where supported.

## 3. Deliberately unchanged

- **JSON file storage** — right-sized for a local, single-user tool.
- **The 3-stage flow and anonymization scheme** — the core idea; works as designed.
- **The non-streaming `POST /message` endpoint** — kept for programmatic use even though the UI
  uses the SSE endpoint.
