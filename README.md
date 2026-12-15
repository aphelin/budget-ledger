# Budget Ledger

A local-first personal and small-studio ledger for tracking receipts, invoices, budgets, and recurring subscriptions.

Upload a PDF, Word invoice, receipt photo, or text bill and the model extracts a draft for you to check. Nothing hits your ledger until you approve it, and the LLM never does math. PostgreSQL (`numeric`) and Python `Decimal` calculate every total, budget, and cash-flow figure, and answers in chat cite the exact source file.

Built with Next.js, FastAPI, PostgreSQL 17 (`pgvector`), Floci (local S3), LangGraph, and Ollama. Cloud LLM providers (Cerebras, OpenAI, Anthropic) are optional if you want to plug in your own API key.

If you want to read through the codebase one workflow at a time, start with [LEARN.md](LEARN.md).

## Running it locally

You only need Docker with Compose. No API keys required for the default setup.

```sh
# Pulls qwen3.5:4b and embeddinggemma into a local Ollama volume on first run.
# Pass --seed-demo to load 100 sample multi-currency entries into the Guest Demo workspace.
./scripts/start.sh --seed-demo
```

Open [http://127.0.0.1:3030](http://127.0.0.1:3030):

- Click **Try live demo** to poke around the preloaded ledger, category budgets, recurring subscriptions, and Copilot Q&A. (If you skipped `--seed-demo`, you can run `docker compose exec -T api /app/.venv/bin/python - < scripts/seed_demo_data.py` anytime.)
- Click **Create workspace** to make a fresh personal account with its own isolated database rows, S3 prefix, budgets, and subscriptions.
- Stop everything without wiping your data or downloaded models via `docker compose --profile models down`.
- Already running Ollama on your host machine? Pull `qwen3.5:4b` and `embeddinggemma`, then run `OLLAMA_URL=http://host.docker.internal:11434 ./scripts/start.sh`.

## What it does

- **Document intake & human review**: Handles PDF, DOCX, UTF-8 TXT, JPEG, and PNG (using Tesseract OCR locally for scans and photos). Raw files go to S3-compatible storage (Floci locally). Extracted drafts pause inside a PostgreSQL-backed LangGraph checkpoint until you edit and approve or reject them.
- **Multi-currency totals (`USD` base by default)**: Entries keep their original amount and ISO-4217 code while KPIs, charts, budgets, and subscriptions convert into your base currency (`CURRENCY`) using a built-in 34-currency reference table.
- **Budgets & recurring subscriptions**: Set monthly limits per category, track daily pace, and define recurring schedules (daily, weekly, monthly, quarterly, yearly, or custom intervals). Due cycles materialize automatically without duplicates, and Copilot can pause, cancel, or change billing cadence with a confirmation card.
- **Cited ledger Q&A**: Hybrid search combines PostgreSQL full-text search, `pgvector` cosine similarity, and exact invoice-reference matching via Reciprocal Rank Fusion. Every number comes from SQL and links back to the original document.
- **Multi-user workspaces**: Salted `scrypt` password hashing, `HttpOnly` + `SameSite=Lax` session cookies stored SHA-256 hashed in PostgreSQL, and `user_id` scoping on every query.

## Architecture

```text
Browser (Next.js App Router, 127.0.0.1:3030)
  ├── frontend/app/         routes, API proxy, layouts, ordered stylesheets (styles/)
  ├── frontend/components/  dashboard/, analytics/, landing/, subscriptions/, shared UI
  └── frontend/lib/         API client, domain types, formatters, category taxonomy
       │ Same-origin requests, HttpOnly bl_session cookie, CSP + Origin checks
       ▼
Next.js API Proxy (/api/[...path]/route.ts)
  │ Explicit route/method allowlist, CSRF origin checks, sandboxed file headers
  ▼
FastAPI Backend (backend/ledger/, 127.0.0.1:8765)
  ├── routers/              system, auth, documents, ledger_routes, subscriptions, ask
  ├── documents.py          pypdf, python-docx, Pillow + Tesseract OCR
  ├── approval.py           LangGraph PostgresSaver + interrupt() review checkpoint
  ├── subscriptions/        cadence math, advisory-locked materializer, CRUD
  ├── ask.py + actions/     read-only tool planner, hybrid RAG, action proposals
  ├── providers/            Ollama, Cerebras, OpenAI, Anthropic, and fixture adapters
  └── circuit_breaker.py    thread-safe CLOSED -> OPEN -> HALF_OPEN upstream guard
       │
       ├──► PostgreSQL 17 + pgvector   (ledger tables, embeddings, LangGraph checkpoints)
       ├──► Floci S3 (127.0.0.1:4566)  (originals/<user_id>/<sha256>)
       └──► Ollama (local default)     (embeddinggemma always local; qwen3.5:4b default)
```

I used LangGraph directly without LangChain wrappers because all I wanted was durable PostgreSQL checkpoints (`interrupt()` / `Command(resume=...)`) that survive container restarts and reject duplicate review submits.

### Rate limiting & circuit breaker

- **Rate limiting** (`backend/ledger/routers/deps.py`): An in-memory `SlidingWindowRateLimiter` caps requests per IP and per user on auth, guest login, document uploads, mutations, and `/api/ask` (`429` with `Retry-After`). A semaphore also bounds concurrent OCR and LLM calls so one burst cannot starve the worker pool.
- **Circuit breaker** (`backend/ledger/circuit_breaker.py`): All network model adapters (`Ollama`, `OpenAI`, `Anthropic`, `Cerebras`) run behind a thread-safe `CLOSED -> OPEN -> HALF_OPEN` circuit breaker. After 4 consecutive transient failures (timeouts, connection errors, HTTP `408`/`429`/`5xx`; `4xx` validation errors never trip it), the breaker opens for 45 seconds and fast-fails with HTTP `503` + `Retry-After` before probing recovery.

## Prompt injection & security model

Uploaded receipts and invoices are treated as untrusted input:

1. **Human review before any write**: Extracting a receipt only creates a `pending` draft. Nothing enters `entries` or `subscriptions` until you inspect the highlighted source excerpt and click **Save to ledger**.
2. **Read-only Copilot tools**: The chat graph (`ask.py`) has no write tools. Mutations only produce a preview card in the UI; destructive actions (`delete`, `cancel`), multi-item batches, and document approvals always require an explicit button click rather than plain chat text.
3. **Approved-only retrieval & tag isolation**: RAG search only queries `approved` documents. Document text, retrieved excerpts, and chat history are wrapped in XML delimiters with closing-tag neutralization so embedded receipt text cannot break out into instructions.
4. **No LLM math**: Cash in, cash out, unpaid totals, budgets, and subscription burn are computed strictly in SQL and `Decimal`.
5. **No XSS or markdown exfiltration**: Chat answers render through a custom React text parser (plain text, lists, and bold only, no `dangerouslySetInnerHTML`, no external markdown images). Inline document previews carry a sandboxed `Content-Security-Policy`.
6. **Zero-PII telemetry**: Optional Langfuse tracing (`LANGFUSE_*`) sends an allowlist of scalar operational fields (provider, model, latency, token counts) and never exports raw receipts, prompts, or answers.
7. **HTTP and export hygiene**: Loopback-only ports by default, non-root containers (`cap_drop: [ALL]`, `no-new-privileges:true`), strict `401` auth enforcement, CSRF origin/`Sec-Fetch-Site` checks, and CSV formula-injection escaping (`=`, `+`, `-`, `@`).

## Local Ollama vs. cloud LLMs

Copy `.env.example` to `.env` if you want to switch providers. Embeddings (`embeddinggemma`) always stay local on Ollama. Cloud providers are opt-in:

| Provider | Config | What leaves your machine |
| --- | --- | --- |
| **Ollama (default)** | `LLM_PROVIDER=ollama` (`qwen3.5:4b`) | Nothing. Everything runs locally. |
| **Cerebras** | `LLM_PROVIDER=cerebras` + `CEREBRAS_API_KEY` | Extracted receipt text and period summaries (capped by `CEREBRAS_MAX_TOKENS`) |
| **OpenAI** | `LLM_PROVIDER=openai` + `OPENAI_API_KEY` | Extracted receipt text and period summaries (`store=False`) |
| **Anthropic** | `LLM_PROVIDER=anthropic` + `ANTHROPIC_API_KEY` | Extracted receipt text and period summaries |

Set `LLM_MODEL` to override any provider's default model.

## Known limitations & tradeoffs

- **Static reference FX rates**: Currency conversion uses a 34-currency reference table (`2026-12-01` snapshot in `backend/ledger/fx.py`) rather than fetching live or historical transaction-date spot rates. Currencies outside those 34 codes are rejected with `422` instead of silently converting 1:1.
- **Single-node local defaults**: Compose binds to `127.0.0.1`, and rate-limit / circuit-breaker state lives in FastAPI process memory. If you scale to multiple API workers, swap those for Redis or PostgreSQL-backed state.
- **No Alembic migrations yet**: Tables are created with idempotent SQL in `backend/ledger/schema.sql`. Simple for local setups, though a long-lived hosted deployment would want versioned Alembic migrations.
- **Basic account lifecycle**: Auth handles signup, login, session logout, and Guest Demo switching. Password-reset emails, email verification, and MFA are intentionally left out for localhost use.
- **Not tax or statutory accounting software**: This is a cash-flow and receipt-audit workspace, not double-entry CPA bookkeeping.

## Self-hosting checklist (VPS / private network)

If you put this behind Caddy, nginx, or a Cloudflare Tunnel:

1. Set a strong `POSTGRES_PASSWORD` (and real S3 credentials if pointing at AWS S3 / R2) in `.env`.
2. Keep `REQUIRE_AUTH=true` and `EXPOSE_OPENAPI=false`.
3. Set `ALLOW_SIGNUP=false` once your accounts exist.
4. Set `COOKIE_SECURE=true` and `PUBLIC_ORIGIN=https://your-domain.example` so session cookies carry `Secure` and write origin checks lock to your domain.
5. Expose only the Next.js `web` container behind TLS and keep `api`, `postgres`, `s3`, and `ollama` on internal Docker networks.

## Useful local tools

### Inspect Floci S3 uploads

```sh
AWS_ACCESS_KEY_ID=test AWS_SECRET_ACCESS_KEY=test AWS_DEFAULT_REGION=us-east-1 \
  aws --endpoint-url http://127.0.0.1:4566 s3 ls s3://budget-ledger/ --recursive
```

### Read-only MCP server

With the stack running, start the stdio MCP server (`summarize_ledger`) using Python 3.12 and `uv`. Pass a valid `bl_session` cookie token in `LEDGER_SESSION_COOKIE` (or set `REQUIRE_AUTH=false` for local single-user dev):

```sh
cd backend
LEDGER_SESSION_COOKIE="<your-bl_session-token>" \
  uv run --frozen python -m ledger.mcp_server
```

Set `BUDGET_LEDGER_API_URL` if the API runs on a different port.

## Running tests & checks

```sh
(cd backend && uv sync --frozen && uv run ruff check . && uv run pytest -m 'not integration')
(cd frontend && npm ci && npm run typecheck && npm run build)
node scripts/audit-cohesion.mjs all
./scripts/verify.sh fixture
./scripts/verify.sh models
./scripts/verify.sh web
```

GitHub Actions runs the backend unit/AI suite (`314` tests), frontend TypeScript and Next.js build checks, fixture OCR/S3/MCP integration tests, and a Playwright browser check.

## License

[MIT](LICENSE)
