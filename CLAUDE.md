# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

QanotSharq AI Assistant — an AI-powered customer service agent for QanotSharq Airlines ("Wings of the East"), built with FastAPI and the OpenAI SDK.

**Current state: early scaffold.** Nearly every file under `app/` beyond `main.py` and `config.py` is a one-line placeholder stub (e.g. `# Placeholder: SQLAlchemy model for a Booking (reference, passenger, flight, status).`) with no real implementation yet. There are no tests, no lint config, and no CI. When asked to build out a feature, check whether the target file is still a placeholder before assuming any existing behavior to preserve.

## Commands

```bash
# Setup
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # then fill in DATABASE_URL / OPENAI_API_KEY

# Run the dev server
uvicorn app.main:app --reload   # serves http://localhost:8000

# Database migrations (Alembic)
alembic revision --autogenerate -m "description"
alembic upgrade head
```

There is no configured lint, format, or test command yet — do not assume `pytest`, `ruff`, etc. are available unless you add and wire them up yourself.

## Architecture

Layout follows a standard layered FastAPI structure:

- `app/main.py` — FastAPI app instance, CORS middleware, lifespan hook, router registration. All routers are mounted under the `/api` prefix.
- `app/config.py` — `Settings` (pydantic-settings), loaded from `.env`. Required env vars: `DATABASE_URL`, `OPENAI_API_KEY`.
- `app/api/routes/` — one router module per resource (`chat.py`, `flights.py`, `bookings.py`), each declaring its own `APIRouter` with a resource-specific prefix (e.g. `/bookings`) that combines with the global `/api` prefix from `main.py`.
- `app/api/dependencies.py` — shared FastAPI `Depends()` providers (e.g. async DB session).
- `app/services/` — business logic layer (`flight_service.py`, `booking_service.py`), called by routes and by agent tools; keeps DB/query logic out of route handlers.
- `app/models/` — SQLAlchemy ORM models: `Airport`, `Flight`, `Booking`, `Passenger`.
- `app/db/database.py` — async SQLAlchemy engine, session factory, declarative base.
- `app/db/seed.py` — sample data seeding script.
- `app/agent/` — the OpenAI tool-calling agent:
  - `agent.py` — core orchestration loop (drives OpenAI tool calling, dispatches to `tools/`, produces the assistant's response).
  - `prompts.py` — system prompts / templates.
  - `schemas.py` — OpenAI tool/function-calling schema definitions.
  - `tools/` — one module per callable tool: `flight_search.py`, `flight_status.py`, `booking_lookup.py`, `booking_cancel.py`. Tools call into `app/services/` for actual data access rather than querying the DB directly.
- `alembic/` — DB migrations; `alembic/env.py` currently has `target_metadata = None` and needs to be wired to the SQLAlchemy models' metadata once models are implemented.

### Data flow

`POST /api/chat` → chat route → agent orchestration loop (`agent.py`) → OpenAI tool-calling → dispatch to a tool in `agent/tools/` → tool calls the corresponding service in `app/services/` → service queries `app/models/` via the async DB session → response bubbles back up through the agent loop to the client.

### Roadmap context (from README)

The project is being built in phases: (1) tool-calling agent for flight search/status and booking lookup/cancel — in progress, (2) RAG over airline policies/FAQs via pgvector, (3) persistent conversation memory, (4) multi-model routing/fallback, (5) production hardening (observability, rate limiting, auth). Stack includes PostgreSQL + pgvector for future RAG/vector search, though pgvector isn't wired up yet.

## Routes

All routes are served under the `/api` prefix.

| Method | Path            | Description                    |
|--------|-----------------|---------------------------------|
| GET    | `/`             | Health check                    |
| POST   | `/api/chat`     | Converse with the AI assistant  |
| GET    | `/api/flights`  | Search / list flights           |
| GET    | `/api/bookings` | Look up bookings                |
