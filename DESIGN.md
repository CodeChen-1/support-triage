# AI Support & Operations Triage System — System Design

## 1. Goal & Roadmap
- **Goal:** Build a reliable, crash-safe AI support triage backend that ingests raw customer emails, extracts structured metadata, investigates order and policy context via MCP tools, and drafts grounded responses.
- **Phase Status:**
  - **Phase 1 (Done):** Crash-safe ingestion (`POST /tickets/ingest`), Pydantic structured extraction (`gemini-3.5-flash-lite`), PostgreSQL persistence, and automated 12-case extraction evals.
  - **Phase 2 (Done):** `orders` table, idempotent seed script (`scripts/seed_orders.py`), standalone read-only MCP v2 server (`mcp_server/server.py`), and `stdio` handshake verification.
  - **Phase 3 (Done):** Async MCP triage agent (`app/agent.py`), `POST /tickets/{ticket_id}/investigate`, and edge-case verification (missing `order_id` fallback, spam zero-tool routing, `404` handling).
  - **Phase 4 (Next — Policy RAG):** `pgvector` embeddings over store policy docs (`policy_chunks`), `search_policies` MCP tool, and automated retrieval evaluation (`evals/run_rag_eval.py`).
- **Out of Scope (Current):**
  - User authentication, API keys, or role-based access control.
  - Frontend UI or admin dashboard.
  - Automated email sending or write/mutation actions (cancellations, refunds, approval workflows).
  - Background job queues (e.g., Celery/Redis).

## 2. API Contract

### `GET /health`
Verifies API availability and PostgreSQL connectivity (`SELECT 1`). Returns `200 OK` or `503 Service Unavailable`.

### `POST /tickets/ingest`
Accepts a raw email, persists it before calling the LLM, extracts structured metadata, and returns `201 Created`.

**Request Body (`application/json`):**
- `sender`: string (valid email format, max 254 chars)
- `subject`: string (`min_length=3`, `max_length=200`)
- `body`: string (`min_length=10`, `max_length=5000`)

**Response Body (`201 Created`):**
- `id`: integer
- `status`: `"pending" | "triaged" | "failed"`
- `category`: `"enquiry" | "refund" | "shipping" | "complaint" | "spam" | "unknown"`
- `urgency`: `"low" | "medium" | "high"`
- `sentiment`: `"positive" | "neutral" | "negative"`
- `order_id`: string or `null` (verbatim if present, never invented)
- `summary`: string (1 sentence, max 200 chars)
- `suggested_reply`: string or `null` (`null` on ingest)
- `tools_used`: list of strings or `null` (`null` on ingest)
- `created_at`: ISO-8601 UTC timestamp

### `POST /tickets/{ticket_id}/investigate`
Loads a saved ticket, runs the MCP triage agent (`app/agent.py`), persists `suggested_reply` and `tools_used`, and returns the updated `TicketResponse` (`200 OK`, or `404 Not Found` if `ticket_id` does not exist).

## 3. Database Schema (PostgreSQL + `pgvector`)

### `tickets` (Implemented)
| Column | Type | Nullable | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `SERIAL PRIMARY KEY` | No | Unique ticket identifier |
| `status` | `VARCHAR(20)` | No | `pending`, `triaged`, or `failed` |
| `sender` | `VARCHAR(254)` | No | Raw customer email address |
| `subject` | `VARCHAR(200)` | No | Raw email subject |
| `body` | `TEXT` | No | Raw email body (never modified) |
| `category` | `VARCHAR(20)` | Yes | Populated after LLM extraction |
| `urgency` | `VARCHAR(10)` | Yes | Populated after LLM extraction |
| `sentiment` | `VARCHAR(10)` | Yes | Populated after LLM extraction |
| `order_id` | `VARCHAR(50)` | Yes | Extracted order reference or `NULL` |
| `summary` | `VARCHAR(250)` | Yes | 1-sentence LLM summary |
| `suggested_reply` | `TEXT` | Yes | Grounded draft reply from MCP agent |
| `tools_used` | `JSON` | Yes | Audit trace of MCP tool calls made |
| `created_at` | `TIMESTAMPTZ` | No | Defaults to `NOW()` |

**Crash-Safe Write Flow (`ingest`):**
1. Insert raw email into `tickets` with `status = 'pending'` and commit.
2. Call `extractor.py` and validate output against `TicketExtraction`.
3. On success, update extracted fields and set `status = 'triaged'`.
4. On failure, set `status = 'failed'` (raw email preserved for retry) and return `503`.

### `orders` (Implemented)
| Column | Type | Nullable | Notes |
| :--- | :--- | :--- | :--- |
| `order_id` | `VARCHAR(50) PRIMARY KEY` | No | Exact order reference (e.g., `ORD-8841`) |
| `customer_email` | `VARCHAR(254)` (indexed) | No | Used for fallback lookup when `order_id` is absent |
| `item_name` | `VARCHAR(200)` | No | Product name |
| `status` | `VARCHAR(30)` | No | `processing`, `shipped`, `delivered`, etc. |
| `amount_cents` | `INTEGER` | No | Stored in cents to avoid float rounding errors |
| `tracking_number` | `VARCHAR(100)` | Yes | Carrier tracking code or `NULL` |
| `created_at` | `TIMESTAMPTZ` | No | Defaults to `NOW()` |

### `policy_chunks` (Planned — Phase 4)
| Column | Type | Nullable | Notes |
| :--- | :--- | :--- | :--- |
| `id` | `SERIAL PRIMARY KEY` | No | Unique chunk identifier |
| `source_file` | `VARCHAR(100)` | No | Policy filename (e.g., `returns.md`) |
| `section_title` | `VARCHAR(200)` | No | Heading/section name for citations |
| `content` | `TEXT` | No | Policy chunk text |
| `embedding` | `VECTOR(768)` | No | Generated via `gemini-embedding-001` (`output_dimensionality=768`) |
| `created_at` | `TIMESTAMPTZ` | No | Defaults to `NOW()` |

## 4. MCP Server & Agent Architecture

### MCP Tools (`mcp_server/server.py`, `mcp` v2 over `stdio`)
- `get_order_by_id(order_id: str)` *(Implemented)* — Read-only lookup by normalized uppercase `order_id`; returns `{"found": false, ...}` instead of crashing on unknown IDs.
- `get_customer_orders(email: str)` *(Implemented)* — Read-only list of orders by normalized lowercase email.
- `search_policies(query: str, top_k: int = 3)` *(Planned — Phase 4)* — Embeds `query` with `task_type="RETRIEVAL_QUERY"`, runs cosine similarity search (`<=>`) against `policy_chunks`, and returns top matching sections with similarity scores.

### Agent Guardrails (`app/agent.py`)
- Dynamically discovers tools from `mcp_server/server.py` at runtime.
- Bounded tool loop (`MAX_TOOL_TURNS = 4`) to prevent infinite loops.
- Routing rules: `order_id` present -> `get_order_by_id`; missing `order_id` on order/refund/shipping tickets -> `get_customer_orders`; refund/cancellation/shipping-policy questions -> `search_policies` (Phase 4); spam/pre-purchase general enquiries -> zero order tools.
- Offloads synchronous `google-genai` calls via `asyncio.to_thread` so FastAPI's event loop stays non-blocking.

## 5. Failure Modes & Guardrails

| Failure Case | Expected Behavior | HTTP Status |
| :--- | :--- | :--- |
| Invalid email, missing fields, or `body` outside 10–5000 chars | Reject at FastAPI/Pydantic boundary before DB or LLM runs | `422` |
| Unknown `ticket_id` on `/investigate` | Return clean not-found error | `404` |
| Transient LLM errors (`429`, `503`, `504`) | Retry up to 3 attempts with exponential backoff (`2s`, `4s`) | — |
| LLM timeout (>15s), exhausted retries, or invalid JSON | Keep raw ticket (`status = 'failed'` on ingest), log stack trace | `503` |
| Agent hits `MAX_TOOL_TURNS` without final text | Raise runtime error, log trace, return clean failure | `503` |
| Low-similarity policy search (Phase 4) | Return no policy matches; agent avoids guessing rules and flags for human review | `200` |
| PostgreSQL connection failure | Log error, return clean JSON error message | `503` |

## 6. Folder Structure

```text
support-triage/
├── app/
│   ├── __init__.py
│   ├── schemas.py           # Pydantic request/response + LLM extraction schemas
│   ├── database.py          # SQLAlchemy engine, session, Ticket, Order, PolicyChunk models
│   ├── extractor.py         # Standalone structured LLM extraction (no FastAPI imports)
│   ├── agent.py             # Async MCP tool-calling triage agent
│   └── main.py              # FastAPI app (/health, /tickets/ingest, /tickets/{id}/investigate)
├── mcp_server/
│   ├── __init__.py
│   └── server.py            # MCP v2 stdio server (order lookups + planned policy search)
├── policies/                # (Phase 4) Store policy markdown files (returns, shipping, cancellations)
├── scripts/
│   ├── seed_orders.py       # Idempotent mock order seeder
│   ├── test_mcp_client.py   # End-to-end MCP stdio handshake test
│   └── index_policies.py    # (Phase 4) Chunk, embed, and upsert policies into pgvector
├── evals/
│   ├── dataset.json         # 12 labeled emails covering all 6 categories + edge cases
│   ├── run_eval.py          # Phase 1 extraction eval runner
│   ├── rag_dataset.json     # (Phase 4) Policy Q&A queries + expected source/section labels
│   └── run_rag_eval.py      # (Phase 4) Retrieval Recall@3 + grounding eval runner
├── .env.example
├── .gitignore
├── DESIGN.md
├── pyproject.toml
└── docker-compose.yml       # Local PostgreSQL service (upgraded to pgvector in Phase 4)
```

## 7. Evaluation Criteria

### Phase 1 — Extraction Eval (`evals/run_eval.py`)
- **Dataset:** 12 labeled emails covering all 6 categories + edge cases.
- **Pass Thresholds:**
  - Schema validity: 100%
  - Category accuracy: >= 85%
  - `order_id` exact match (including `null`): >= 95%
  - Latency target: < 3.0s *(baseline on Google AI Studio free tier: ~4.5s avg due to free-tier variance; 100% accuracy on completed calls)*.

### Phase 4 — Policy Retrieval Eval (`evals/run_rag_eval.py`)
- **Dataset:** 10–15 realistic customer policy questions (return windows, opened electronics, restocking fees, damaged items, cancellation cutoffs, missing parcels, plus out-of-policy questions).
- **Pass Thresholds:**
  - **Recall@3:** >= 90% (expected policy section appears in top 3 chunks).
  - **Negative / out-of-scope handling:** Out-of-policy queries stay below the similarity threshold instead of returning unrelated rules.
  - **End-to-end grounding check:** Re-running Ticket #2 (Maya's headphones) cites the real return window and condition rules from `policies/returns.md` rather than inventing terms.