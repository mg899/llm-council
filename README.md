# LLM Council

![llmcouncil](header.jpg)

The idea of this repo is that instead of asking a question to your favorite LLM provider (e.g. OpenAI GPT 5.6, Google Gemini 3.7 Flash, Anthropic Claude Opus 5, xAI Grok 4.6, etc.), you can group them into your "LLM Council". This repo is a simple, local web app that essentially looks like ChatGPT except it uses OpenRouter to send your query to multiple LLMs, it then asks them to review and rank each other's work, and finally a Chairman LLM produces the final response.

In a bit more detail, here is what happens when you submit a query:

1. **Stage 1: First opinions**. The user query is given to all LLMs individually, and the responses are collected. The individual responses are shown in a "tab view", so that the user can inspect them all one by one.
2. **Stage 2: Review**. Each individual LLM is given the responses of the other LLMs. Under the hood, the LLM identities are anonymized so that the LLM can't play favorites when judging their outputs. The LLM is asked to rank them in accuracy and insight.
3. **Stage 3: Final response**. The designated Chairman of the LLM Council takes all of the model's responses and compiles them into a single final answer that is presented to the user.

## Vibe Code Alert

This project was 99% vibe coded as a fun Saturday hack because I wanted to explore and evaluate a number of LLMs side by side in the process of [reading books together with LLMs](https://x.com/karpathy/status/1990577951671509438). It's nice and useful to see multiple responses side by side, and also the cross-opinions of all LLMs on each other's outputs. I'm not going to support it in any way, it's provided here as is for other people's inspiration and I don't intend to improve it. Code is ephemeral now and libraries are over, ask your LLM to change it in whatever way you like.

## Setup

### 1. Install Dependencies

The project uses [uv](https://docs.astral.sh/uv/) for project management.

**Backend:**
```bash
uv sync
```

**Frontend:**
```bash
cd frontend
npm install
cd ..
```

### 2. Configure API Key

Create a `.env` file in the project root:

```bash
OPENROUTER_API_KEY=sk-or-v1-...
```

If the key is already in your environment there is nothing to create — the
backend also reads `openrouter_key` and `OPENROUTER_KEY`, which is what hosted
environments tend to inject.

Get your API key at [openrouter.ai](https://openrouter.ai/). Make sure to purchase the credits you need, or sign up for automatic top up.

### 3. Configure Models (Optional)

The defaults (in `backend/config.py`) are:

| Role | Model |
|---|---|
| Council | `openai/gpt-5.6-sol` |
| Council | `google/gemini-3.7-flash` |
| Council | `anthropic/claude-opus-5` |
| Council | `x-ai/grok-4.6` |
| Chairman | `anthropic/claude-opus-5` |
| Titles | `google/gemini-3.5-flash-lite` |

To change them, edit `.env` rather than the code:

```bash
COUNCIL_MODELS=openai/gpt-5.6-sol,google/gemini-3.7-flash,anthropic/claude-opus-5,x-ai/grok-4.6
CHAIRMAN_MODEL=anthropic/claude-opus-5
REASONING_EFFORT=high     # optional: low | medium | high | max
```

See `.env.example` for every available setting (ports, data directory,
structured-output toggle). Browse [openrouter.ai/models](https://openrouter.ai/models)
for model IDs.

**A note on cost:** a council of four frontier models runs ~9 API calls per
question (4 answers + 4 rankings + 1 synthesis). The UI shows the exact token
count and dollar cost of every turn.

## Running the Application

**Option 1: Use the start script** (verifies your setup, installs deps, runs both servers)
```bash
./start.sh
```

**Option 2: Run manually**

Terminal 1 (Backend):
```bash
uv run python -m backend.main
```

Terminal 2 (Frontend):
```bash
cd frontend
npm run dev
```

Then open http://localhost:5173 in your browser.

### In a container or remote sandbox

Forward port 5173 and open it. Only that one port needs to be reachable: the
dev server binds all interfaces and accepts any `Host` header, and it proxies
`/api` to the backend from inside, so the backend keeps its loopback-only
default. Outbound access to `openrouter.ai` is the only other requirement.

## Development

```bash
uv run pytest                       # unit tests (offline, no API key needed)
uv run ruff check backend tests     # lint
cd frontend && npm run lint         # frontend lint
```

See `MODERNIZATION.md` for the state of the codebase and the improvement roadmap.

## Tech Stack

- **Backend:** FastAPI (Python 3.10+), async httpx, OpenRouter API
- **Frontend:** React + Vite (dev server proxies `/api` to the backend), react-markdown for rendering
- **Storage:** JSON files in `data/conversations/`
- **Package Management:** uv for Python, npm for JavaScript
