# System Design: AI Support & Operations Triage System

## 1. Overview & Phase Status

A crash-safe FastAPI service that ingests raw customer support emails, extracts structured triage metadata with Gemini, investigates customer orders and store policies via a read-only Model Context Protocol (MCP v2) server backed by PostgreSQL + `pgvector`, and drafts policy-grounded replies.

### Delivery Status
- **Phase 1 (Done — Ingestion & Structured Extraction):** Crash-safe email persistence (`pending` -> `triaged` / `failed`), strict Pydantic extraction via Gemini (`app/extractor.py`), and 12-case labeled extraction eval (`evals/run_eval.py`).
- **Phase 2 (Done — Persistence & Order Data):** PostgreSQL database setup, `orders` table, idempotent order seeding (`scripts/seed_orders.py`), and database-backed `GET /health`.
- **Phase 3 (Done — MCP Order Tools & Investigation Agent):** Standalone read-only MCP v2 `stdio` server (`mcp_server/server.py`) exposing `get_order_by_id` and `get_customer_orders`, wired into an async multi-turn agent (`app/agent.py`) via `POST /tickets/{ticket_id}/investigate`.
- **Phase 4 (Done — Policy RAG):** `pgvector` embeddings over store policy docs (`policy_chunks`), `search_policies` MCP tool (`MIN_POLICY_SIMILARITY = 0.65`), and automated retrieval evaluation (`evals/run_rag_eval.py`).
- **v1.0 QA & Release Hardening (Done):** Offline `pytest` suite (`11/11` passing), FastAPI `lifespan` DB initialization, GitHub Actions CI (`.github/workflows/ci.yml`), `spam` short-circuit on `/investigate`, `GET /tickets`, and clean cold-start verification.
- **Phase 5 (Planned — v1.1.0 HITL Approvals):** Human-in-the-Loop approval workflow (`pending_actions` table plus `/approve` and `/reject` endpoints) for state-mutating actions such as order cancellations and return authorizations.

---

## 2. API Contract

### `GET /health`
Verifies API liveness and PostgreSQL connectivity. Returns `200 OK` when the database responds, or `503 Service Unavailable` if unreachable.

### `GET /tickets`
Returns all stored tickets ordered newest-first (`created_at DESC, id DESC`) as `list[TicketResponse]` (`200 OK`).

### `POST /tickets/ingest`
Accepts a raw support email (`sender`, `subject`, `body`):
1. Validates payload with Pydantic (`422 Unprocessable Entity` on invalid input).
2. Saves the raw ticket immediately with `status = "pending"`.
3. Runs structured LLM extraction (`extract_ticket`) for `category`, `urgency`, `sentiment`, `order_id`, and `summary`.
4. Updates the row to `status = "triaged"` and returns `TicketResponse` (`201 Created`).
5. On LLM failure, marks the saved row `status = "failed"` and returns `503 Service Unavailable` so no customer email is lost.

### `POST /tickets/{ticket_id}/investigate`
Loads a saved ticket (`404 Not Found` if `ticket_id` does not exist):
- If `ticket.category == "spam"`, short-circuits before calling Gemini or spawning MCP, persists `suggested_reply = null` and `tools_used = []`, and returns `TicketResponse` (`200 OK`).
- Otherwise runs the async MCP triage agent (`investigate_ticket`), persists `suggested_reply` and the `tools_used` audit list, and returns the updated `TicketResponse` (`200 OK`, or `503 Service Unavailable` on agent/LLM failure).

### `TicketResponse` Shape
```json
{
  "id": 1,
  "status": "triaged",
  "category": "refund",
  "urgency": "medium",
  "sentiment": "neutral",
  "order_id": null,
  "summary": "Customer wants to return opened wireless headphones.",
  "suggested_reply": "...",
  "tools_used": [
    "get_customer_orders({'email': 'maya.lin@example.com'})",
    "search_policies({'query': 'return headphones refund return window restocking fee'})"
  ],
  "created_at": "2027-01-02T08:39:58Z"
}
```

---

## 3. Database Schema (PostgreSQL 16 + `pgvector`)

### `tickets`
| Column | Type | Notes |
| :--- | :--- | :--- |
| `id` | `Integer` (PK) | Auto-increment ticket ID |
| `status` | `String` | `pending`, `triaged`, or `failed` |
| `sender` | `String` | Customer email address |
| `subject` | `String` | Raw email subject |
| `body` | `Text` | Raw email body |
| `category` | `String` (nullable) | Extracted category (e.g., `shipping`, `refund`, `spam`, etc.) |
| `urgency` | `String` (nullable) | `low`, `medium`, `high` |
| `sentiment` | `String` (nullable) | `positive`, `neutral`, `negative` |
| `order_id` | `String` (nullable) | Extracted order reference if mentioned |
| `summary` | `Text` (nullable) | 1-sentence triage summary |
| `suggested_reply` | `Text` (nullable) | Grounded draft reply from `/investigate` |
| `tools_used` | `JSON` (nullable) | Audit log of MCP tool calls (`null` = not investigated, `[]` = short-circuited/no tools) |
| `created_at` | `DateTime` | UTC timestamp |

### `orders`
| Column | Type | Notes |
| :--- | :--- | :--- |
| `order_id` | `String` (PK) | Normalized uppercase ID (e.g., `ORD-8841`) |
| `customer_email` | `String` | Normalized lowercase email |
| `item_name` | `String` | Purchased product name |
| `status` | `String` | e.g., `processing`, `shipped`, `delivered` |
| `amount_cents` | `Integer` | Price in integer cents to avoid float rounding errors |
| `tracking_number` | `String` (nullable) | Carrier tracking ID once shipped |
| `created_at` | `DateTime` | UTC timestamp |

### `policy_chunks` (Implemented)
| Column | Type | Notes |
| :--- | :--- | :--- |
| `id` | `Integer` (PK) | Auto-increment chunk ID |
| `source_file` | `String` | Policy filename (e.g., `returns.md`, `cancellations.md`, `shipping.md`) |
| `section_title` | `String` | Markdown `##` heading title |
| `content` | `Text` | Section text indexed for RAG |
| `embedding` | `Vector(768)` | L2-normalized `gemini-embedding-001` vector (`RETRIEVAL_DOCUMENT`) |

---

## 4. MCP Tools & Agent Architecture

### Read-Only MCP Server (`mcp_server/server.py`)
Runs over `stdio` transport and exposes three read-only tools:

1. **`get_order_by_id(order_id: str)`**
   - Strips whitespace and uppercases `order_id` before primary-key lookup.
   - Returns `{"found": true, "order": {...}}` or `{"found": false, ...}`.
2. **`get_customer_orders(email: str)`**
   - Strips whitespace and lowercases `email`, returning orders newest-first as `{"customer_email": ..., "count": n, "orders": [...]}`.
   - Used as a fallback when a customer omits their order ID.
3. **`search_policies(query: str, top_k: int = 3)` (Implemented)**
   - Clamps `top_k` to `1..5`, embeds `query` via `gemini-embedding-001` (`RETRIEVAL_QUERY`, 768-dim L2-normalized), and executes PostgreSQL `pgvector` cosine distance search (`<=>`).
   - Converts `similarity = 1.0 - distance` and filters out any chunk below **`MIN_POLICY_SIMILARITY = 0.65`**.
   - Returns `{"found": false, "matches": [], "message": "No relevant store policy found."}` when no chunk clears the cutoff.

### Triage Investigation Loop (`app/agent.py`)
- Launches `mcp_server/server.py` per investigation over MCP `stdio`, discovers tool schemas dynamically, and binds them to Gemini.
- Runs a bounded tool-calling loop capped at **`MAX_TOOL_TURNS = 4`** to prevent infinite loops or runaway token spend.
- Records every tool invocation and its arguments into `tools_used` for auditability before returning the final grounded draft.

---

## 5. Failure Modes & Guardrails

- **Crash-Safe Ingestion:** Emails are committed as `pending` before calling Gemini; LLM errors transition the row to `failed` and return `503` without dropping the raw payload.
- **Read-Only Tool Boundary:** In v1.0, MCP tools perform strictly read-only queries (`SELECT`). The agent cannot modify orders, cancel shipments, or issue refunds directly.
- **Spam Cost Guardrail:** `/investigate` exits early in Python when `category == "spam"`, skipping MCP subprocess startup and LLM calls.
- **Hallucination & Scope Guardrail:** Policy queries must clear `MIN_POLICY_SIMILARITY = 0.65` in `pgvector` to suppress the ~0.57–0.59 e-commerce domain noise floor; out-of-policy queries return `found: false` instead of irrelevant chunks.
- **Offline Testability:** Database table initialization (`init_db()`) runs inside FastAPI's `lifespan` rather than at module import time, allowing offline `pytest` runs with SQLite dependency overrides and no running Postgres instance.

---

## 6. Folder Structure

```text
support-triage/
├── .github/
│   └── workflows/
│       └── ci.yml           # Automated offline pytest workflow
├── app/
│   ├── agent.py             # Async MCP tool-calling triage agent
│   ├── database.py          # SQLAlchemy models (Ticket, Order, PolicyChunk)
│   ├── embeddings.py        # Gemini 768-dim L2-normalized embedding helper
│   ├── extractor.py         # Standalone structured extraction
│   ├── main.py              # FastAPI endpoints and lifespan DB init
│   └── schemas.py           # Pydantic request/response/extraction models
├── evals/
│   ├── dataset.json         # 12 labeled extraction test cases
│   ├── rag_dataset.json     # 12 policy retrieval test cases (9 in-policy, 3 out-of-scope)
│   ├── run_eval.py          # Extraction accuracy & schema eval
│   └── run_rag_eval.py      # Retrieval Recall@3 & out-of-scope rejection eval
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
│   └── test_mcp_tools.py    # MCP order lookup normalization & edge-case tests
├── DESIGN.md
├── README.md
├── docker-compose.yml
└── pyproject.toml
```

---

## 7. Testing & Evaluation Criteria

### Automated Regression Suite (`pytest` + GitHub Actions CI)
- Runs offline in under 1 second via `uv run pytest -v` (and automatically on pushes/PRs to `main` via `.github/workflows/ci.yml`).
- Uses in-memory SQLite (`tickets`, `orders`) with `StaticPool` and monkeypatched Gemini calls.
- **Verified Result:** `11/11` passing (`GET /health`, `GET /tickets`, `POST /tickets/ingest` `201`/`422`/`503` rollback, `POST /tickets/{id}/investigate` `200`/`404`/`503`/`spam` short-circuit, and MCP order normalization).

### Phase 1: Structured Extraction Eval (`evals/run_eval.py`)
- 12 labeled customer emails spanning all categories, missing order IDs, multi-issue phrasing, and spam edge cases.
- Measures schema validity, category/urgency/sentiment alignment, and exact `order_id` extraction.

### Phase 4: Policy Retrieval Eval (`evals/run_rag_eval.py`)
- 9 in-policy queries covering all 7 Markdown policy sections plus 3 out-of-scope queries (student discounts, physical store, gift cards).
- **Verified Results (`MIN_POLICY_SIMILARITY = 0.65`):**
  - Recall@3 (in-policy): `9/9` (`100.0%`)
  - Out-of-scope rejection: `3/3` (`100.0%`)

---

## 8. Roadmap (v1.1.0 — Phase 5: HITL Approvals)

Planned on a dedicated feature branch (`feat/hitl-approvals`) following tests-first SDLC:
- Add a `pending_actions` table (`pending` -> `approved` / `rejected` -> `executed`) so the agent can propose write actions (order cancellations, return authorizations) without directly mutating `orders`.
- Expose `POST /actions/{action_id}/approve` and `POST /actions/{action_id}/reject` with strict guardrails preventing double-approval, unapproved execution, or state changes on rejected actions.