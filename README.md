# QanotSharq AI Assistant

AI-powered customer service agent for QanotSharq Airlines ("Wings of the East"), built with FastAPI and Google Gemini.

## Tech Stack

- **FastAPI** — async web framework
- **SQLAlchemy** — async ORM
- **PostgreSQL + pgvector** — relational storage and vector search
- **Google Gemini** (through the OpenAI SDK) — LLM-powered conversational agent and tool calling
- **Alembic** — database migrations

## Setup

1. Clone the repository:
   ```bash
   git clone <repo-url>
   cd qanotsharq-api
   ```

2. Create and activate a virtual environment:
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   ```

3. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```

4. Copy the example environment file and fill in your values:
   ```bash
   cp .env.example .env
   ```

5. Run the development server:
   ```bash
   uvicorn app.main:app --reload
   ```

The API will be available at `http://localhost:8000`.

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
