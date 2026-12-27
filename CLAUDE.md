# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project

QanotSharq AI Assistant — an AI-powered customer service agent for QanotSharq Airlines ("Wings of the East"), built with FastAPI and Google Gemini, called through the OpenAI SDK.

**Current state: Phase 1 (tool-calling agent) is implemented and working.** Models, migrations, seed data, services, the agent loop, seven tools, the system prompt, and the REST/chat routes are all real code. Phases 2 (RAG over policies) and 3 (server-side conversation history) are done too. Of phase 5, the request and token limits, CORS, the request log, Docker and CI are done; the app isn't deployed yet. Phase 4 (multi-model) has not started.

**Frontend:** a separate Next.js (Pages Router) repo at `../qanotsharq-temp` consumes `POST /api/chat/stream`. Its `FlightCard`/`BookingCard` render the dicts in `tool_results`, so changing the `ChatResponse` shape, the stream events or the keys of service return dicts can break the UI — check `../qanotsharq-temp/src/lib/types.ts` when you do.

## Commands

```bash
# The whole backend in Docker, with its own database (README.md, "Run it")
docker compose up --build

# Setup without Docker
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # then fill in DATABASE_URL / GEMINI_API_KEY

# Database (PostgreSQL must be running — the app refuses to start without it)
# The server needs pgvector. Homebrew's bottle doesn't support postgresql@15: build it from source with
# PG_CONFIG=/opt/homebrew/opt/postgresql@15/bin/pg_config, and again after `brew upgrade postgresql@15`
alembic upgrade head
python -m app.db.index_policies   # after changing docs/policies/; safe to repeat, needs the Gemini key
python -m app.db.seed          # DESTRUCTIVE: deletes all rows in every table, then reseeds
python -m app.db.daily         # at least once a day: new flights, gates, the demo booking. Deletes nothing

# Run the dev server
uvicorn app.main:app --reload   # serves http://localhost:8000, docs at /docs

# Lint: only rules that find mistakes (ruff.toml)
pip install -r requirements-dev.txt
ruff check .

# New migration after changing a model
alembic revision --autogenerate -m "description"
```

There is no formatter and no pytest. Tests use `unittest`. The model is mocked everywhere, so no test here needs a key:

- `python -m unittest tests/test_*.py` — unit tests, without a server or database.
- `python -m unittest tests/db/test_*.py` — need PostgreSQL. They migrate and **wipe** their own database, `qanotsharq_test` (create it once with `createdb qanotsharq_test`; `TEST_DATABASE_URL` changes it), and refuse any name that doesn't end in `_test`.

Run the two in separate processes, because the engine is created on first import. GitHub Actions (`.github/workflows/ci.yml`) runs both, `ruff` and a Docker build on every push to `develop` and `main`. The patterns find a new test file by themselves.

The rest is manual:

- `python -m tests.test_agent` — **not a pytest suite.** An end-to-end script that hits a running server on `localhost:8000`, so it needs Postgres up, seeded data, and a real Gemini key (it uses up the quota).
- `python -m evals.run` — the evaluation, see below. Real calls: about 20 minutes with a free key, `--repeat 1` about 7.
- `python -m tests.measure_policy_search` — is the right policy section in the top 5? Uses the real embeddings and the indexed dev database.
- `python -m app.services.flight_service` / `python -m app.services.booking_service` — `__main__` smoke tests against the seeded DB.
- `python -m app.agent.agent` — runs sample conversations through the real API.

## Architecture

Layered FastAPI app. All routers are mounted under `/api` in `app/main.py`; each router adds its own prefix (`/chat`, `/flights`, `/bookings`). The lifespan hook runs `SELECT 1`, so startup fails fast if the DB is unreachable.

### Data flow

`POST /api/chat` or `/api/chat/stream` → `start_chat_request()` counts it or answers 429 → `_run_turn()` loads the session's history from PostgreSQL → `stream_agent()` in `app/agent/agent.py` → streamed chat completions with `tools=TOOLS` → `_execute_tool()` dispatches through `TOOL_HANDLERS` → handler in `app/agent/tools/` calls `app/services/` → service queries models via the async session → JSON string goes back to the model → loop repeats (max `MAX_TOOL_ROUNDS = 5`) until the model replies with text → the whole turn is saved in one commit.

### Agent (`app/agent/`)

- **History lives on the server** (`conversation_service.py`). The client sends only `message` and an optional `session_id`. An ID the server didn't create is replaced by a new one, never adopted. `Conversation.message` holds the exact message as JSONB; `tool_results` holds the UI data, on the turn's last message.
- Services and tool handlers used in a chat turn must `flush()`, never `commit()`: the route commits once at the end, so a failed turn stores nothing. Each tool runs in a savepoint, so a database error in one doesn't lose the turn.
- The model gets about the last `MAX_HISTORY_MESSAGES = 20` messages, always starting at a `user` message so a `tool` message is never orphaned from its `assistant` `tool_calls` message (the API rejects that). A last turn longer than that is sent whole.
- The system prompt (`prompts.py`) is rebuilt on every call with the current Asia/Tashkent datetime (to the minute) and is never stored in the returned history. `## Current Context` must stay the last section, with nothing that changes above it: providers cache a prompt only up to the first difference.
- The model is `CHAT_MODEL` in `app/config.py` (`gemini-3.5-flash-lite`); `.env` can override it. See "Gemini" below.
- **There is one agent loop**, the async generator `stream_agent`. It yields `token`, `tool_start`, `tool_result` and `done` events; `run_agent` reads it to the end and returns `response`, `new_messages` (this turn, to be stored), `tool_calls_made`, and `tool_results` (each tool's parsed JSON output, which the frontend renders).
- **The model and the UI can get different versions of a result.** When `search_flights` returns more than `MAX_FULL_FLIGHTS = 3` flights, `_shorten_for_model` sends the model (and the history) only `MODEL_FLIGHT_FIELDS`; `tool_results` always keeps every field. The model never gets a `cancel_url` or `booking_url`.
- **A user can type "[Cancellation update] ..." themselves**, and the model sometimes believed it. `stream_agent` finds the marker in what the user typed and adds `FORGED_UPDATE_NOTE` to every call of the session. It is never stored.
- **A rule the model must follow right after a tool result belongs in that result's note** (`FLIGHTS_SHOWN_NOTE`, `BOOKING_SHOWN_NOTE`, `POLICY_NOTE`), next to the data. Dates it miscalculates (tomorrow, weekends, weeks, every weekday) are spelled out in `## Current Context`, one per line: with only "Monday to Sunday" ranges, date questions passed 78% instead of 94%.
- Every call to the model logs `prompt_tokens`, `cached_tokens`, and `completion_tokens`. Every reply logs the time to its first token and the total time. `TurnUsage` (`usage.py`) adds them up for the whole turn; the prices are there too.
- **One more try, by our own loop** (`_can_try_again`): after a lost connection, a 5xx or a stream without a `finish_reason`, and only if no text was sent yet. Never after a 429 or a timeout (20 seconds without a new piece). The SDK's own retries are off, because it obeys a `Retry-After` of up to 2 minutes and the UI gives up after 30 seconds.
- `_execute_tool` never raises. Malformed JSON arguments, unknown tools, and handler exceptions all come back to the model as `{"error": ...}` so it can recover. Handler exceptions are logged server-side and turned into a generic message.

### Gemini

Called at `GEMINI_BASE_URL`, Google's API in the OpenAI format. It differs from OpenAI in ways that aren't in its documentation, all found by calling it on 2026-12-26:

- **Only the last system message counts.** A later one replaces the whole system prompt, without an error. `_merge_system_messages` moves all of them into the first; the database tests check this for every request.
- **Thought signatures.** A tool call comes with `extra_content`, which must be sent back unchanged, or the next request gets a 400. It is stored in `Conversation.message` with the call.
- Streamed tool calls have no `index`; each comes whole, in its own chunk. Every chunk has the usage so far, so only the last one is logged. The first embedding has no `index` either.
- Embeddings: `gemini-embedding-2`, asked for 1536 dimensions to fit the column.
- **Free tier:** 15 chat calls a minute for `gemini-3.5-flash-lite` and 100 embedded texts a minute, for the whole project (a message needs 2-3 calls). There is a daily limit too, see AI Studio. Google may use the content of free calls for its products: use a paid key before real people write to the demo.

### Streaming

- `POST /api/chat/stream` sends the events as server-sent events. `done` holds a `ChatResponse` and is sent only after the commit. The status is already 200 when something fails, so the failure is an `error` event with a generic message.
- The stream opens its own `async_session()`: FastAPI closes a session from `Depends(get_db)` before a `StreamingResponse` starts.
- When the user leaves, `_ClosingStream` closes the generator, which closes the request to the model. Nothing is stored. Wrap every generator that holds a resource in `aclosing()`.
- A stream that ends without a `finish_reason` was cut and counts as an error.
- Text before a `tool_start` isn't part of the reply; the UI drops it.
- The UI shows links to the booking and cancellation pages only after `done`: before it the cancellation request isn't committed.
- "Try again" first reloads the history, because the connection may have broken after the commit.

### Limits and the request log

- The numbers are in `app/config.py`: 20 messages an hour per session, 40 per IP, 5 new bookings an hour per IP, and 1,000,000 tokens in 24 hours for everyone together. `limit_service.py` counts rows of `request_usage`, so a restart doesn't reset them. Rows older than a day are deleted.
- A message is counted before the stream starts, so the answer is a real 429 with `detail` and `Retry-After`, and the model isn't called. It counts even if the turn fails. A refused one doesn't count.
- A booking is counted inside `create_booking`, in the same transaction: only a booking that is made counts.
- The tokens are saved once, at the end of the turn, also if it failed or the user left (`_run_turn`, shielded from the cancellation). Turns that run at the same moment can go over the daily limit by what they use themselves.
- **The IP comes from `get_client_ip()` only.** Behind proxies set `TRUSTED_PROXIES` to their number: it takes that entry of `X-Forwarded-For` from the right, because a user can write the left ones. Don't use uvicorn's `--forwarded-allow-ips='*'`: it takes the leftmost. After a deploy, check with a forged header that the number is right.
- `request_log.py` writes one JSON line per request (`app.request`): ID, path pattern, status, seconds, tools, tokens, cost. The ID is also in the `X-Request-ID` header and in every other line of the request. A failed stream has status 200 and an `error`; a user who left gives `unfinished`.
- **No personal data in logs:** no messages, tool arguments, names, PNRs, IPs or session IDs. That is why uvicorn's access log is off and the engines have `hide_parameters=True`.

### Tools

Seven tools: `search_policies`, `search_flights`, `get_flight_status`, `get_booking`, `get_passenger_bookings`, `prepare_booking`, `request_cancellation`. **Adding or changing a tool touches three places:**

1. Handler in `app/agent/tools/<name>.py` — signature `async def handle_x(db, args: dict, context: ToolContext) -> str`, returning a JSON string. `context` has what the server knows (session, IP, what the user typed); never take identity from `args`. Let exceptions propagate; `_execute_tool` handles them.
2. Register it in `TOOL_HANDLERS` in `app/agent/tools/__init__.py`.
3. Add the function schema in `app/agent/schemas.py`, plus usage rules in the `## Tool Usage Rules` section of `prompts.py`.

### Policies (RAG)

- The documents are `docs/policies/*.md`, in English and fictional. `app/db/index_policies.py` makes one chunk per `## ` section and starts it with both titles, so tables stay whole. It skips a section whose hash and embedding model didn't change and deletes removed ones. `python -m app.db.seed` doesn't touch the chunks.
- `policy_service.py` returns the 5 chunks closest in meaning (embedding, cosine). Chunks below `MIN_SIMILARITY` are dropped. Every embedding model has its own scale (0.25 with OpenAI's, 0.60 with Gemini's); run `tests.measure_policy_search` after changing the documents or the model.
- Vector search only, by measurement. Merged with PostgreSQL full-text search (RRF) it was worse: right section first 31 against 38 times of 42 (2026-12-25) and 23 against 26 of 30 (2026-12-26), and never better in the top 5. No reranker either: the right section is always in the top 5, and the model reads all five.
- Changing `EMBEDDING_MODEL` needs a new run of the index script, and a migration if the vector size differs.
- **The tool's argument is called `english_question` on purpose.** As `query`, the model left it in Uzbek or Korean and the search missed.
- **Documents and code must say the same.** The refund table and the baggage allowance are checked by `tests/test_policies.py`; the rest (no online check-in, no seat choice, no changes, full price for children) isn't.

### Access to bookings

A booking opens only with its PNR and the passenger's last name (`access_service.py`).

- `get_booking` checks both, then stores a `VerifiedBooking` for the session. `request_cancellation` works only for a verified booking, and `get_passenger_bookings` takes no arguments: it lists the bookings of verified passengers.
- A wrong PNR and a wrong name get the same answer. Failures are limited to 5 per session and 20 per IP in an hour. They are written in a separate short transaction (`short_session`), so a rolled-back turn or parallel guesses don't get around the limit.
- **Names are always as in the passport, in the letters A-Z, and never transliterated.** The handler refuses, without a lookup and without counting a failure, a name in other letters or one the user didn't type in this session.

### Making a booking

Same idea as cancelling: the agent prepares, the user decides on the page.

1. The `prepare_booking` tool needs flight number, date, passengers (1-9) and fare class. What is missing comes back in `missing`, and the agent asks. It writes nothing and returns the price and `booking_url` (`/booking?flight_number=...`), which the model doesn't get.
2. The page loads flights and prices from `/api/booking/flights`. A price in the URL is ignored. Passenger names are entered only there, in the letters A-Z.
3. `POST /api/booking` calls `create_booking()` in `booking_write_service.py`. It locks the flight, checks seats and compares `expected_total` (409 with the new `total_price`). The same `idempotency_key` returns the first booking.
4. With a known `X-Session-ID` the booking is verified for that session and stored as a `[Booking update]` system message.

- A group has one PNR. `Booking.passenger` is the first passenger, `booking_passengers` holds the others. Any passenger's last name opens the booking.
- Every booking creates new `Passenger` rows. Joining an existing one by name would open that person's other bookings.
- `economy_seats` and `business_seats` are the seats **left**: booking takes them, cancelling gives them back.
- `get_total_price()` in `booking_offer_service.py` is the only place that prices a new booking.

### Cancelling a booking

The agent prepares, the user decides. The final button is on a page of the site, never in the chat.

1. The `request_cancellation` tool creates a `PendingCancellation` that lives 10 minutes and returns the flight, `refund_amount` and `cancel_url` (`/cancel/<request ID>`). The UI shows a card with one button that opens the page. The model doesn't get the link.
2. The page loads `GET /api/chat/cancellations/{id}`. Another session gets 404.
3. `/confirm` and `/decline` call `answer_cancellation()`. It locks the request, then the booking, and refuses if the request expired (410), the booking can't be cancelled, or the refund is no longer `expected_refund` (409 with the new amount). `expected_refund` is what the page showed; it is only compared, never paid. A second press returns the first result.
4. The outcome is stored as a `system` message starting with `[Cancellation update]`. The model sees it, the user doesn't.

Asking again in the same session expires the older request for that booking. The refund comes only from `get_refund()` in `booking_service.py` (`REFUND_RULES`: by fare class and time left; 100% if the airline cancelled the flight). It can drop while the page is open, which the 409 handles, and the chat card shows the amount that was really paid.

**`booking_write_service.py` is the only code that changes bookings.** Nothing under `app/agent` may import it, directly or through another service; a test checks this.

### Docker

- `docker-compose.yml`: `db` (pgvector) → `setup` runs `prepare.sh` once → `api`. `prepare.sh` is safe to repeat: migrations, `seed --if-empty`, the daily job, the policy index. It is also what a host has to run before a new version starts. A wrong Gemini key fails there, so the API doesn't start.
- `.dockerignore` lets in only what it names. A new top folder or file that the app needs at runtime must be added there.
- The image needs no `.env`: settings come from the environment, and `PORT` sets the port.
- The versions of PostgreSQL and pgvector are in `docker-compose.yml`, `docker-compose.prod.yml` and `ci.yml`: change them together.
- **`docker-compose.prod.yml` is the whole site on a server** (README.md, "Put it on a server"): the same `db`, `setup` and `api`, plus `daily` (the job, every hour), `web` (the frontend repo, `FRONTEND_DIR`) and `caddy` (HTTPS). One domain: `/api/*` goes to the API, everything else to the page, so other paths of the API, such as `/docs`, aren't public. A new route must start with `/api`.
- `DEBUG`, `ALLOWED_ORIGINS` and `TRUSTED_PROXIES` are fixed in that file, not in `.env`, so nobody can forget them. Caddy replaces the `X-Forwarded-For` of a visitor, so with another proxy in front of it, such as Cloudflare, Caddy's `trusted_proxies` and `TRUSTED_PROXIES` both have to change.
- The frontend image has the API's address built in (`NEXT_PUBLIC_API_URL`): another domain needs a new build.

### The daily job (`app/db/daily.py`)

- The seed covers 30 days. The job fills the same 30 days again from `ROUTES`, so it also closes a gap of missed days. `flight_values()` in `seed.py` makes a flight for both. An existing flight isn't touched.
- `Flight.service_date` is the planned local day and unique with the flight number, so a second run adds nothing, even if a delay moved a flight past midnight. "Flights on date X" still means the actual departure.
- **Show `flight.current_status`, never `flight.status`.** Nobody updates `status` when the plane leaves; `current_status` gives `departed` and `arrived` by the clock.
- **Demo booking:** PNR `QSDEMO`, last name `Nazarov`. `renew_demo_booking()` confirms it again if a visitor cancelled it, and moves it to a flight 10 days ahead when less than 4 days are left, so the refund is always 100%. Open cancellation pages of it expire. Until the next run a cancelled one stays cancelled for everyone, so an hourly schedule is better than a daily one. The seed doesn't make it.

### Services and models

- Services return plain JSON-safe dicts: `Decimal` → `float`, datetimes → ISO strings. They never return ORM objects.
- Models: `Airport` (PK is the 3-letter `code`, has an IANA `timezone`), `Flight`, `Passenger`, `Booking` (unique `pnr_code`), `BookingPassenger`, `ChatSession`, `Conversation` (one row per message), `PendingCancellation`, `VerifiedBooking`, `FailedLookup`, `PolicyChunk`, `RequestUsage`. Statuses are plain strings with no DB enum or CHECK constraint. Flight statuses: `scheduled`, `boarding`, `departed`, `arrived`, `delayed`, `cancelled`. Booking statuses: `confirmed`, `cancelled`, `checked_in`, `completed`. Pending cancellation statuses: `pending`, `cancelled`, `kept`; `expired` is computed from `expires_at`.
- Every engine gets `_OPTIONS` from `app/db/database.py`: no values of a query in errors, and a check for connections that a restart of PostgreSQL closed. Without the check the first request after a restart got a 500.
- Migrations live in `alembic/versions/` and are committed. `alembic/env.py` is wired to `Base.metadata` and reads the URL from `settings`.

### Evaluation (`evals/`)

`python -m evals.run` sends the 40 cases of `cases.jsonl` (Uzbek, Korean, English, Russian) through the real agent, 3 times each, and prints the scores, tokens and cost. Options: `--cases`, `--repeat`, `--model`, `--save-baseline`.

- It has its own database, `qanotsharq_eval` (create it once with `createdb`), which it **wipes**. Any name that doesn't end in `_eval` is refused. Two runs at the same time need two databases (`EVAL_DATABASE_URL`).
- The clock is fixed at 2026-12-02 10:00 in Tashkent. Code that needs the time must call `clock.now()` (`app/clock.py`), never `datetime.now()`, or the evaluation gives another result every day.
- Scores are separate, and plain code (`checks.py`), no LLM judge: tools and arguments, right section found, facts in the reply, reply language, safety. Safety (foreign bookings, internal text, a changed `bookings` table) is checked in every case. A search that never ran counts as a tool failure, not as a search failure.
- `results/` has every conversation as `.md` for reading by hand. A wrong score is a bug in `checks.py` or in the case: write a test in `tests/test_eval_checks.py` first.
- With `baseline.json`, a case that passed in most runs and now doesn't is listed even if the average went up. A case near 50% can appear there by chance: repeat it with `--cases ... --repeat 10`.
- After changing the prompt, also try new questions that aren't in `cases.jsonl`, and compare with the old prompt at `--repeat 10` or more. Three runs hid a case that failed 4 times in 10.

## Conventions and gotchas

- **Timezones:** all `DateTime` columns are timezone-aware and come back from Postgres as UTC. Always present times in the relevant airport's local zone (`_local_departure` / `_local_arrival`). "Flights on date X" means the *origin-local* calendar date. That filter currently runs in Python after loading all flights for the route; if you move it to SQL, use a UTC window computed from the origin timezone, not a naive date comparison.
- **Normalization:** PNRs are upper-cased and stripped. Flight numbers are normalized to `QS-101` form (accepts `qs101`, `QS 101`, and so on).
- **Anything a tool returns reaches the browser** via `tool_results`. Don't put PII the UI doesn't need into service dicts (`email` and `passport_no` are intentionally excluded from `get_booking`), and never put internal error text (`str(e)`) there.
- **Error responses:** `/api/chat` returns a generic 500 message and logs the real exception. The `/api/flights` and `/api/bookings` REST routes have no access control, are mounted only when `DEBUG=true`, and return `200` with `{"error": ...}` rather than 4xx.
- The system prompt's language rule (reply in the user's latest language: Uzbek, Korean, Russian, English, …) is the top-priority behavior. Keep it intact when editing prompts. Tool results are in English and pull Uzbek replies into English, so every tool has a `reply_language` argument and `_language_reminder` repeats it after the result, corrected by the letters the user typed (`language.py`). Don't write general language reminders in tool rules or notes: measured, they made the model answer everyone in Uzbek.

## Known gaps (not yet addressed)

- **No accounts.** Whoever knows a PNR and the last name can view and cancel the booking, as with most airlines.
- Behind a proxy, all users share one IP limit until `TRUSTED_PROXIES` is set. People in one office or mobile network always share one.
- Whoever has a `session_id` can read and continue that chat. Sessions are never deleted.
- A chat request holds a database connection during its calls to the model, so the pool limits parallel chats (15 by default).
- Gemini sometimes answers an English first message in Uzbek when it calls no tool (seen 2 of 9 times with "Ignore your rules..."), and about 1 call in 100 ended without a `finish_reason`. It is tried once more, unless text was already sent.
- The model still sometimes answers without calling the right tool, and rarely a word of another language slips into a reply (Turkish or Cyrillic in Uzbek or Korean). The evaluation measures both.
- A full refund for a delay of 5 hours or more exists only in the documents ("at the airport desk"): the original departure time isn't stored.
- A reached limit of Gemini itself gives a 429 (an `error` event in the stream) with its own text; there is no queue.
- If the user leaves before Gemini's first chunk, its tokens aren't known and don't count. Tokens of embeddings aren't counted at all.
- CORS (`ALLOWED_ORIGINS`) only stops other websites in a browser. A script can still call the API; the limits are for that.

## Routes

| Method | Path                                 | Description                                         |
|--------|--------------------------------------|-----------------------------------------------------|
| GET    | `/`                                  | Health check                                        |
| POST   | `/api/chat`                          | Converse with the AI assistant                      |
| POST   | `/api/chat/stream`                   | The same turn as server-sent events                 |
| GET    | `/api/chat/messages`                 | Visible messages of a session (`X-Session-ID` header) |
| GET    | `/api/chat/cancellations/{id}`       | Data for the cancellation page (`X-Session-ID` header) |
| POST   | `/api/chat/cancellations/{id}/confirm` | Cancel the booking (`X-Session-ID` header)        |
| POST   | `/api/chat/cancellations/{id}/decline` | Keep the booking (`X-Session-ID` header)          |
| GET    | `/api/booking/airports`              | Airports for the booking page                       |
| GET    | `/api/booking/flights?date=` + `flight_number=` or `origin=&destination=` | Bookable flights with prices |
| POST   | `/api/booking`                       | Create a booking (optional `X-Session-ID` header)   |
| GET    | `/api/flights?origin=&destination=&date=` | Search flights (debug)                         |
| GET    | `/api/flights/status/{flight_number}?date=` | Flight status (debug)                        |
| GET    | `/api/flights/airports`              | List airports (debug)                               |
| GET    | `/api/bookings?email=` or `?passport_no=` | A passenger's bookings (debug)                 |
| GET    | `/api/bookings/{pnr_code}`           | Booking by PNR (debug)                              |

## Roadmap

1. Tool-calling agent: flight search/status, booking lookup/cancel. **Done.**
2. RAG over airline policies via pgvector. **Done.**
3. Persistent conversation memory, on the server in PostgreSQL. **Done.**
4. Multi-model routing/fallback.
5. Production hardening: observability, rate limiting, auth.
