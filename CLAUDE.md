# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

QanotSharq AI Assistant — an AI-powered customer service agent for QanotSharq Airlines ("Wings of the East"), built with FastAPI and the OpenAI SDK.

**Current state: Phase 1 (tool-calling agent) is implemented and working.** Models, migration, seed data, services, the agent loop, five tools, the system prompt, and the REST/chat routes are all real code. Phases 2–5 (RAG, memory, multi-model, production hardening) have not started. The `Conversation` model/table exists as Phase 3 groundwork but nothing reads or writes it yet.

**Frontend:** a separate Next.js (Pages Router) repo at `../qanotsharq-temp` consumes `POST /api/chat`. Its `FlightCard`/`BookingCard` render the dicts in `tool_results`, so changing the `ChatResponse` shape or the keys of service return dicts can break the UI — check `../qanotsharq-temp/src/lib/types.ts` when you do.

## Commands

```bash
# Setup
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # then fill in DATABASE_URL / OPENAI_API_KEY

# Database (PostgreSQL must be running — the app refuses to start without it)
alembic upgrade head
python -m app.db.seed          # DESTRUCTIVE: deletes all rows in every table, then reseeds

# Run the dev server
uvicorn app.main:app --reload   # serves http://localhost:8000, docs at /docs

# New migration after changing a model
alembic revision --autogenerate -m "description"
```

There is no lint, format, or pytest setup. Unit tests use `unittest` and need no server, database, or OpenAI key:

- `python -m unittest tests.test_cancel_guard tests.test_fewer_tokens`

The rest is manual:

- `python -m tests.test_agent` — **not a pytest suite.** An end-to-end script that hits a running server on `localhost:8000`, so it needs Postgres up, seeded data, and a real OpenAI key (it spends tokens). Some checks are brittle on wording, e.g. the invalid-PNR test requires the literal words "not found" in the reply.
- `python -m app.services.flight_service` / `python -m app.services.booking_service` — `__main__` smoke tests against the seeded DB.
- `python -m app.agent.agent` — runs sample conversations through the real OpenAI API.

## Architecture

Layered FastAPI app. All routers are mounted under `/api` in `app/main.py`; each router adds its own prefix (`/chat`, `/flights`, `/bookings`). The lifespan hook runs `SELECT 1`, so startup fails fast if the DB is unreachable.

### Data flow

`POST /api/chat` → `run_agent()` in `app/agent/agent.py` → OpenAI chat completions with `tools=TOOLS` → `_execute_tool()` dispatches through `TOOL_HANDLERS` → handler in `app/agent/tools/` calls `app/services/` → service queries models via the async session → JSON string goes back to the model → loop repeats (max `MAX_TOOL_ROUNDS = 5`) until the model replies with text.

### Agent (`app/agent/`)

- **The API is stateless.** The client sends the full `conversation_history` (OpenAI message format) on every request and gets the updated history back. History is capped at `MAX_HISTORY_MESSAGES = 20`, cut on a user-turn boundary so a `tool` message is never orphaned from its `assistant` `tool_calls` message (OpenAI rejects that).
- The system prompt (`prompts.py`) is rebuilt on every call with the current Asia/Tashkent datetime (to the minute) and is never stored in the returned history. `## Current Context` must stay the last section, with nothing that changes above it: OpenAI caches a prompt only up to the first difference.
- Model is hardcoded: `MODEL = "gpt-4o-mini"`.
- `run_agent` returns `response`, `conversation_history`, `tool_calls_made`, and `tool_results` (each tool's parsed JSON output, which the frontend renders).
- **The model and the UI can get different versions of a result.** When `search_flights` returns more than `MAX_FULL_FLIGHTS = 3` flights, `_shorten_for_model` sends the model (and the history) only `MODEL_FLIGHT_FIELDS`; `tool_results` always keeps every field.
- Every OpenAI call logs `prompt_tokens`, `cached_tokens`, and `completion_tokens`.
- `_execute_tool` never raises. Malformed JSON arguments, unknown tools, and handler exceptions all come back to the model as `{"error": ...}` so it can recover. Handler exceptions are logged server-side and turned into a generic message.

### Tools

Five tools: `search_flights`, `get_flight_status`, `get_booking`, `get_passenger_bookings`, `cancel_booking`. **Adding or changing a tool touches three places:**

1. Handler in `app/agent/tools/<name>.py` — signature `async def handle_x(db, args: dict) -> str`, returning a JSON string. Let exceptions propagate; `_execute_tool` handles them.
2. Register it in `TOOL_HANDLERS` in `app/agent/tools/__init__.py`.
3. Add the OpenAI function schema in `app/agent/schemas.py`, plus usage rules in the `## Tool Usage Rules` section of `prompts.py`.

`cancel_booking` is special-cased in `_execute_tool`: it also receives `messages`, and refuses unless `get_booking` was called for the same PNR before the latest `user` message. A lookup in the same turn doesn't count, because the user hasn't seen the details or replied yet. That guards against the model skipping confirmation. It is **not** a security control, because `messages` includes client-supplied history.

### Services and models

- Services return plain JSON-safe dicts: `Decimal` → `float`, datetimes → ISO strings. They never return ORM objects.
- Models: `Airport` (PK is the 3-letter `code`, has an IANA `timezone`), `Flight`, `Passenger`, `Booking` (unique `pnr_code`), `Conversation` (unused). Statuses are plain strings with no DB enum or CHECK constraint. Flight statuses: `scheduled`, `boarding`, `departed`, `arrived`, `delayed`, `cancelled`. Booking statuses: `confirmed`, `cancelled`, `checked_in`, `completed`.
- Migrations live in `alembic/versions/` and are committed. `alembic/env.py` is wired to `Base.metadata` and reads the URL from `settings`.

## Conventions and gotchas

- **Timezones:** all `DateTime` columns are timezone-aware and come back from Postgres as UTC. Always present times in the relevant airport's local zone (`_local_departure` / `_local_arrival`). "Flights on date X" means the *origin-local* calendar date. That filter currently runs in Python after loading all flights for the route; if you move it to SQL, use a UTC window computed from the origin timezone, not a naive date comparison.
- **Normalization:** PNRs are upper-cased and stripped. Flight numbers are normalized to `QS-101` form (accepts `qs101`, `QS 101`, and so on).
- **Anything a tool returns reaches the browser** via `tool_results`. Don't put PII the UI doesn't need into service dicts (`passport_no` is intentionally excluded from `get_booking`), and never put internal error text (`str(e)`) there.
- **Error responses:** `/api/chat` returns a generic 500 message and logs the real exception. The `/api/flights` and `/api/bookings` REST routes are debug-only and return `200` with `{"error": ...}` rather than 4xx.
- The system prompt's language rule (reply in the user's latest language: Uzbek, Korean, Russian, English, …) is the top-priority behavior. Keep it intact when editing prompts.

## Known gaps (not yet addressed)

- **No authentication.** A PNR alone is enough to view or cancel a booking, and an email alone lists all of that passenger's bookings.
- The client fully controls `conversation_history`. It can forge tool calls (bypassing the cancel guard) or inject `role: "system"` messages. Moving history server-side (Phase 3, `Conversation` table) is the intended fix.
- Cancellation refunds the full `total_price` with no fare rules, and there is no row lock against concurrent cancels.
- No handling for OpenAI rate limits or timeouts beyond the generic 500. CORS is `allow_origins=["*"]` with credentials.

## Routes

| Method | Path                                 | Description                                         |
|--------|--------------------------------------|-----------------------------------------------------|
| GET    | `/`                                  | Health check                                        |
| POST   | `/api/chat`                          | Converse with the AI assistant                      |
| GET    | `/api/flights?origin=&destination=&date=` | Search flights (debug)                         |
| GET    | `/api/flights/status/{flight_number}?date=` | Flight status (debug)                        |
| GET    | `/api/flights/airports`              | List airports (debug)                               |
| GET    | `/api/bookings?email=` or `?passport_no=` | A passenger's bookings (debug)                 |
| GET    | `/api/bookings/{pnr_code}`           | Booking by PNR (debug)                              |

## Roadmap

1. Tool-calling agent: flight search/status, booking lookup/cancel. **Done.**
2. RAG over airline policies/FAQs via pgvector. Not started; pgvector isn't installed or in `requirements.txt`.
3. Persistent conversation memory. Only the `Conversation` model exists.
4. Multi-model routing/fallback.
5. Production hardening: observability, rate limiting, auth.
