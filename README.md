# QanotSharq AI Assistant

AI-powered customer service agent for QanotSharq Airlines ("Wings of the East"), built with FastAPI and Google Gemini.

## Tech Stack

- **FastAPI** — async web framework
- **SQLAlchemy** — async ORM
- **PostgreSQL + pgvector** — relational storage and vector search
- **Google Gemini** (through the OpenAI SDK) — LLM-powered conversational agent and tool calling
- **Alembic** — database migrations

## Run it

You need [Docker](https://docs.docker.com/get-started/get-docker/) and a Gemini API key, free at [aistudio.google.com](https://aistudio.google.com).

```bash
git clone https://github.com/amurkhon/Airline-Agent.git
cd Airline-Agent
cp .env.example .env        # then put your key into GEMINI_API_KEY
docker compose up --build
```

This starts PostgreSQL, creates the tables, the demo flights and the policy search, and then the API at `http://localhost:8000` (documentation: `/docs`). Ask it something in another terminal:

```bash
curl -X POST http://localhost:8000/api/chat -H 'Content-Type: application/json' \
  -d '{"message": "Which flights go from Tashkent to Seoul tomorrow?"}'
```

The chat page is a separate project and needs Node.js 20.9 or newer:

```bash
git clone https://github.com/amurkhon/Airline-AgentTemp.git
cd Airline-AgentTemp
npm ci
npm run dev                 # then open http://localhost:3000/chat
```

To try the booking functions, use the demo booking: PNR `QSDEMO`, last name `Nazarov`. You can cancel it.

- **It doesn't start:** `docker compose logs setup` shows why. Usually the Gemini key is missing or wrong.
- **Port 8000 is taken:** `API_PORT=8001 docker compose up`, and `NEXT_PUBLIC_API_URL=http://localhost:8001 npm run dev` for the page.
- **Flights exist for 30 days.** Every start adds the missing ones and renews the demo booking. While it is running, `docker compose run --rm setup` does the same.
- **Stop:** `docker compose down`. With `-v` it also deletes the data.
- With a free key Google allows few questions a minute and may use what you type to improve its products.

### Without Docker

You need Python 3.13 and PostgreSQL with [pgvector](https://github.com/pgvector/pgvector#installation).

```bash
createdb qanotsharq
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # your key, and your user and password in DATABASE_URL
./prepare.sh                # tables, demo data, policy search
uvicorn app.main:app --reload
```

### Tests

They need no Gemini key: the model is mocked. The database tests wipe their own database, `qanotsharq_test`.

```bash
pip install -r requirements-dev.txt
ruff check .
python -m unittest tests/test_*.py
createdb qanotsharq_test    # once
python -m unittest tests/db/test_*.py
```

## Roadmap

- **Phase 1 — Tool Calling**: Core agent loop with function/tool calling for flight search, flight status, and booking lookup/cancellation.
- **Phase 2 — RAG**: Retrieval-augmented generation over airline policies, FAQs, and documentation using pgvector.
- **Phase 3 — Memory**: Persistent conversation memory and passenger context across sessions.
- **Phase 4 — Multi-model**: Support for multiple LLM providers/models with routing and fallback.
- **Phase 5 — Production**: Observability, rate limiting, auth, and deployment hardening.

## Routes

All routes are served under the `/api` prefix.

| Method | Path            | Description                          |
|--------|-----------------|---------------------------------------|
| GET    | `/`             | Health check                          |
| POST   | `/api/chat`     | Converse with the AI assistant        |
| GET    | `/api/flights`  | Search / list flights                 |
| GET    | `/api/bookings` | Look up bookings                      |
