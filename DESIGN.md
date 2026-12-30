# AI Support & Operations Triage System — Phase 1 Design

## 1. Goal & Scope
- **Goal:** Build the ingestion entry point of a support triage backend that accepts raw customer support emails, extracts structured metadata using an LLM with strict schema validation, and persists both raw and extracted data in PostgreSQL.
- **In Scope:**
  - `POST /tickets/ingest` REST endpoint with input length and format validation.
  - LLM structured extraction using Pydantic schemas.
  - PostgreSQL persistence (`tickets` table) with lifecycle status tracking.
  - Standalone evaluation script (`evals/run_eval.py`) to measure extraction accuracy on a 25-email test set.
- **Out of Scope (Phase 1):**
  - User authentication, API keys, or role-based access control.
  - Frontend UI or admin dashboard.
  - Automatic email replies, order lookups, or RAG policy search (handled in Phases 2–4).
  - Background job queues (e.g., Celery/Redis); extraction runs synchronously in Phase 1.

## 2. API Contract

### Endpoint
`POST /tickets/ingest`

### Request Body (`application/json`)
- `sender`: string (valid email format, max 254 chars)
- `subject`: string (`min_length=3`, `max_length=200`)
- `body`: string (`min_length=10`, `max_length=5000`)

**Example Request:**
```json
{
  "sender": "alex99@gmail.com",
  "subject": "WHERE IS MY STUFF??",
  "body": "Hi, I ordered a keyboard last Tuesday (order #ORD-8841) and it still says processing. I need this for work by Friday. If it is not shipping today, just cancel it and give me my money back."
}
```

### Response Body (`201 Created`)
- `id`: integer (auto-generated ticket ID)
- `status`: `"triaged"`
- `category`: `"enquiry" | "refund" | "shipping" | "complaint" | "spam" | "unknown"`
- `urgency`: `"low" | "medium" | "high"`
- `sentiment`: `"positive" | "neutral" | "negative"`
- `order_id`: string or `null` (must be `null` if not present in the email)
- `summary`: string (1-sentence summary, max 200 chars)
- `created_at`: ISO-8601 UTC timestamp

**Example Response:**
```json
{
  "id": 1,
  "status": "triaged",
  "category": "shipping",
  "urgency": "high",
  "sentiment": "negative",
  "order_id": "ORD-8841",
  "summary": "Customer is requesting immediate shipping confirmation or cancellation and refund for delayed keyboard order ORD-8841.",
  "created_at": "2026-12-28T10:30:00Z"
}
```

## 3. Database Schema (`tickets` table)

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
| `created_at` | `TIMESTAMPTZ` | No | Defaults to `NOW()` |

**Write Flow (Crash-Safe):**
1. Insert raw email into `tickets` with `status = 'pending'`.
2. Call `extractor.py` to run LLM extraction and validate against Pydantic.
3. If extraction succeeds, update row with extracted fields and `status = 'triaged'`.
4. If extraction fails, update row to `status = 'failed'` (raw email is preserved for retry).

## 4. Failure Modes & Guardrails

| Failure Case | Expected Behavior | HTTP Status |
| :--- | :--- | :--- |
| Missing fields, invalid email, or `body` outside 10–5000 chars | Reject at FastAPI/Pydantic boundary before DB or LLM runs | `422` |
| LLM API timeout (>15s), rate limit (`429`), or invalid JSON | Keep raw ticket in DB, set `status = 'failed'`, log error | `503` |
| PostgreSQL connection failure | Log error, return clean JSON error message | `503` |

## 5. Folder Structure

```text
support-triage/
├── app/
│   ├── __init__.py
│   ├── schemas.py      # Pydantic input validation + LLM output schema
│   ├── database.py     # PostgreSQL engine, session, and tickets table model
│   ├── extractor.py    # Standalone LLM extraction function (no FastAPI imports)
│   └── main.py         # FastAPI app, /health, and POST /tickets/ingest
├── evals/
│   ├── dataset.json    # 25 labeled sample emails (all 6 categories + edge cases)
│   └── run_eval.py     # Runs extractor.py against dataset.json and prints metrics
├── .env.example        # Template for DATABASE_URL and LLM_API_KEY
├── .gitignore
├── DESIGN.md
├── pyproject.toml
└── docker-compose.yml  # Local PostgreSQL service
```

## 6. Evaluation Criteria (Phase 1)
- **Dataset:** 25 realistic sample emails covering all 6 categories, including edge cases (missing `order_id`, angry tone, spam, ambiguous requests).
- **Pass Thresholds:**
  - **Schema validity rate:** 100% (0 Pydantic validation crashes)
  - **Category accuracy:** >= 85%
  - **`order_id` exact match (including `null`):** >= 95%
  - **Average latency:** < 3.0 seconds per email
