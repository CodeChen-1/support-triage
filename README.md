# AI Support & Operations Triage System

A crash-safe FastAPI backend that ingests raw customer support emails, extracts structured ticket metadata with Gemini, investigates customer orders and store policies through a Model Context Protocol (MCP v2) server backed by PostgreSQL + `pgvector`, and drafts policy-grounded replies.

## Architecture & Request Flow

1. **Crash-Safe Ingestion (`POST /tickets/ingest`)**
   - Persists the raw email in PostgreSQL (`status = "pending"`) before any LLM call.
   - Extracts `category`, `urgency`, `sentiment`, `order_id`, and a 1-sentence `summary` into a strict Pydantic schema (`status = "triaged"`).
   - Preserves the raw ticket as `status = "failed"` and returns `503` if the LLM call fails.
2. **MCP Investigation & Policy RAG (`POST /tickets/{ticket_id}/investigate`)**
   - Short-circuits `spam` tickets before calling the LLM or spawning MCP (`tools_used = []`, `suggested_reply = null`).
   - Connects to a standalone MCP v2 `stdio` server (`mcp_server/server.py`) exposing three read-only tools:
     - `get_order_by_id(order_id)` — normalized uppercase lookup against `orders`.
     - `get_customer_orders(email)` — normalized lowercase fallback lookup when `order_id` is omitted.
     - `search_policies(query, top_k=3)` — cosine similarity search over `pgvector` (`768`-dim L2-normalized `gemini-embedding-001` vectors) with a calibrated `0.65` similarity threshold to reject out-of-policy queries.
   - Runs a bounded tool-calling loop (`MAX_TOOL_TURNS = 4`), saves `suggested_reply` and the `tools_used` audit trail, and returns the updated ticket.

See [`DESIGN.md`](DESIGN.md) for full database schemas, failure modes, and architectural decisions.

## Tech Stack

- **API & Validation:** FastAPI, Pydantic v2, Uvicorn
- **Database & Vector Search:** PostgreSQL 16 + `pgvector` (`pgvector/pgvector:pg16`), SQLAlchemy
- **AI & Tooling:** `google-genai` (structured extraction, tool-calling agent, `gemini-embedding-001`), MCP v2 (`stdio`)
- **Testing & CI:** `pytest`, FastAPI `TestClient` (offline SQLite + mocked LLM), GitHub Actions

## Quick Start

### Prerequisites
- Python 3.11+ and [`uv`](https://docs.astral.sh/uv/)
- Docker Desktop (for PostgreSQL + `pgvector`)
- A Gemini API key (`GEMINI_API_KEY`)

### 1. Configure Environment & Dependencies
```bash
cp .env.example .env
# Add your GEMINI_API_KEY and DATABASE_URL in .env
uv sync
```

### 2. Start PostgreSQL (`pgvector`), Seed Orders & Index Policies
```bash
docker compose up -d
docker compose exec db psql -U postgres -d support_triage -c "CREATE EXTENSION IF NOT EXISTS vector;"
uv run python scripts/seed_orders.py
uv run python scripts/index_policies.py
```

### 3. Run the API Server
```bash
uv run uvicorn app.main:app
```

## API Endpoints

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/health` | Verifies API and PostgreSQL connectivity (`200` / `503`) |
| `GET` | `/tickets` | Lists all tickets ordered newest-first |
| `POST` | `/tickets/ingest` | Persists raw email and runs structured extraction (`201` / `422` / `503`) |
| `POST` | `/tickets/{ticket_id}/investigate` | Runs MCP order + policy investigation and saves grounded draft (`200` / `404` / `503`) |

### Example Workflow
```bash
# 1. Ingest a ticket missing its order ID
curl -X POST [http://127.0.0.1:8000/tickets/ingest](http://127.0.0.1:8000/tickets/ingest) \
  -H "Content-Type: application/json" \
  -d '{
    "sender": "maya.lin@example.com",
    "subject": "Return headphones",
    "body": "Hi, I opened my wireless headphones and they do not fit comfortably. Can I return them for a refund? I forgot my order number."
  }'

# 2. Investigate ticket #1 (chains get_customer_orders -> search_policies)
curl -X POST [http://127.0.0.1:8000/tickets/1/investigate](http://127.0.0.1:8000/tickets/1/investigate)
```

## Tests & Evaluations

### Automated Offline Test Suite (CI)
Runs on every push and pull request to `main` via `.github/workflows/ci.yml` with zero external database or API dependencies:
```bash
uv run pytest -v
```
- **Result:** `11/11` passing (`GET /health`, `GET /tickets`, `POST /tickets/ingest` happy path / `422` / crash-safe `503` rollback, `POST /tickets/{id}/investigate` happy path / `404` / `503` / `spam` short-circuit, and MCP order tool normalization).

### Live AI Evaluations (Manual)
Requires a running `pgvector` container with seeded policies and a valid `GEMINI_API_KEY`:
```bash
# Phase 1: Structured extraction eval (12 labeled emails across 6 categories + edge cases)
uv run python evals/run_eval.py

# Phase 4: Policy retrieval eval (9 in-policy + 3 out-of-scope queries)
uv run python evals/run_rag_eval.py
```
- **Policy RAG Eval (`MIN_POLICY_SIMILARITY = 0.65`):**
  - Recall@3 (in-policy): `9/9 (100.0%)`
  - Out-of-scope rejection: `3/3 (100.0%)`

## Project Structure

```text
support-triage/
├── .github/workflows/ci.yml # Automated offline pytest workflow
├── app/
│   ├── agent.py             # Async MCP tool-calling triage agent
│   ├── database.py          # SQLAlchemy models (Ticket, Order, PolicyChunk)
│   ├── embeddings.py        # Gemini 768-dim normalized embeddings helper
│   ├── extractor.py         # Standalone structured extraction
│   ├── main.py              # FastAPI endpoints and lifespan DB init
│   └── schemas.py           # Pydantic request/response/extraction models
├── evals/
│   ├── dataset.json         # 12 labeled extraction test cases
│   ├── rag_dataset.json     # 12 policy retrieval test cases
│   ├── run_eval.py          # Extraction accuracy & schema eval
│   └── run_rag_eval.py      # Retrieval Recall@3 & rejection eval
├── mcp_server/
│   └── server.py            # Read-only MCP v2 stdio server
├── policies/                # Store policy Markdown docs (returns, cancellations, shipping)
├── scripts/
│   ├── index_policies.py    # Idempotent section chunking & pgvector indexing
│   ├── seed_orders.py       # Idempotent mock order seeder
│   └── test_mcp_client.py   # MCP stdio handshake verification
├── tests/
│   ├── conftest.py          # In-memory SQLite + FastAPI dependency override fixtures
│   ├── test_api.py          # API contract & failure-mode tests
│   └── test_mcp_tools.py    # MCP order lookup unit tests
├── DESIGN.md
├── docker-compose.yml
└── pyproject.toml
```

## Roadmap
- **v1.0.0 (Current):** Crash-safe ingestion, structured extraction, read-only MCP order lookup, `pgvector` policy RAG, offline `pytest` + GitHub Actions CI.
- **v1.1.0 (Planned — Phase 5):** Human-in-the-Loop (HITL) approval workflow (`pending_actions` table plus `/approve` and `/reject` endpoints) for order mutations such as cancellations and return authorizations.