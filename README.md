# Budget Ledger

A local-first personal and small-studio ledger for tracking receipts, invoices, budgets, and recurring subscriptions.

Upload a PDF, Word invoice, receipt photo, or text bill and the model extracts a draft for you to check. Nothing hits your ledger until you approve it, and the LLM never does math. PostgreSQL (`numeric`) and Python `Decimal` compute totals, cash flow, budgets, and breakdowns, and where the browser converts or rounds money (`frontend/lib/money.ts`), it reproduces the API's `Decimal` rounding and ISO 4217 minor units. Copilot answers quote SQL totals and cite the exact source file.

Built with Next.js, FastAPI, PostgreSQL 17 (`pgvector`), Floci (local S3), LangGraph, and Ollama. Cloud LLM providers (Cerebras, OpenAI, Anthropic) are optional if you want to plug in your own API key. Fonts are self-hosted via `next/font`, so the browser makes no requests to Google at runtime.

If you want to read through the codebase one workflow at a time, start with [LEARN.md](LEARN.md).

## Running it locally

You only need Docker with Compose. No API keys required for the default setup.

```sh
# Pulls qwen3.5:4b and embeddinggemma into a local Ollama volume on first run.
# Pass --seed-demo to load 100 sample multi-currency entries into the Guest Demo workspace.
./scripts/start.sh --seed-demo
```

Open [http://127.0.0.1:3030](http://127.0.0.1:3030) (first visit follows your system light/dark preference and remembers manual toggles):

- Click **Try live demo** to poke around the preloaded ledger, category budgets, recurring subscriptions, and Copilot Q&A. (If you skipped `--seed-demo`, you can run `docker compose exec -T api /app/.venv/bin/python - < scripts/seed_demo_data.py` anytime.)
- Click **Create workspace** to make a fresh personal account with its own isolated database rows, S3 prefix, budgets, and subscriptions.
- Stop everything without wiping your data or downloaded models via `docker compose --profile models down`.
- Already running Ollama on your host machine? Pull `qwen3.5:4b` and `embeddinggemma`, then run `OLLAMA_URL=http://host.docker.internal:11434 ./scripts/start.sh`.

`./scripts/start.sh` layers `compose.local.yaml` on top of `compose.yaml` to publish the API (`127.0.0.1:8765`) and Floci S3 (`127.0.0.1:4566`) on loopback for local tools. A plain `docker compose up` uses only `compose.yaml`, keeping `api`, `postgres`, `s3`, and `ollama` on internal Docker networks with no published ports. On a local machine, uncomment `COMPOSE_FILE=compose.yaml:compose.local.yaml` in `.env` (see `.env.example`) if you want plain `docker compose` commands to publish those loopback ports too.

## What it does

- **Document intake & human review**: Handles PDF, DOCX, UTF-8 TXT, JPEG, and PNG (using Tesseract OCR locally for scans and photos). Raw files go to S3-compatible storage (Floci locally). Extracted drafts pause inside a PostgreSQL-backed LangGraph checkpoint until you edit and approve or reject them.
- **Multi-currency totals (`USD` base by default)**: Entries keep their original amount and ISO 4217 code while KPIs, charts, budgets, and subscriptions convert into your base currency (`CURRENCY`) using a built-in 34-currency reference table. Amounts round half-up to each currency's ISO 4217 minor unit (whole JPY and KRW, with 0 decimals) across stored amounts, conversions (one exact division, half-up), totals, budgets, and subscription run-rates; amounts that would round to zero or exceed `999,999,999.99` are refused. Every editor rounds amounts half-up to the currency's minor unit before sending, and blank categories fall back to the API default (`income` or `other` for entries; `income` or `software` for subscriptions). Extraction overrides the model's currency only on explicit evidence—a currency next to the total (including prefixed signs such as `R$`, `MX$`, `NT$`, `C$`, `A$`, `HK$`, `S$`, `CN¥`), a currency label (`Currency: EUR`), or a unique sign such as `€`—keeping the model's choice on a bare `$` and ignoring ISO-looking words elsewhere.
- **Budgets & recurring subscriptions**: Set monthly limits per category, track daily pace, and define recurring schedules (daily, weekly, monthly, quarterly, yearly, or custom intervals). Due subscription cycles are billed by the API at startup and every 15 minutes for every workspace, and when the dashboard loads (`POST /api/subscriptions/materialize`). Reading the overview or the subscription list never writes, and each cycle is billed once. Approving a receipt for a subscription settles the billing cycle within about half a cycle of its date (replacing any auto-billed placeholder); earlier unbilled cycles remain due for the materializer, approval never backfills past cycles, and a second real receipt for the same cycle is refused with `409`. Copilot can pause, cancel, or change billing cadence with a confirmation card.
- **Cited ledger Q&A**: Hybrid search combines GIN-indexed PostgreSQL full-text search, `pgvector` HNSW approximate nearest-neighbour cosine similarity with iterative scans (requires `pgvector` ≥ 0.8; `pgvector/pgvector:pg17` ships 0.8.7), and exact invoice-reference matching via Reciprocal Rank Fusion. Every number comes from SQL: period, vendor, and category totals (including several categories at once), with their per-category and per-month breakdowns, are computed by PostgreSQL, and the model is instructed to quote them, never to add them up. A vendor filter applies only to one of your real counterparties named by the model or spelled out in the question; an unknown vendor is answered with "There are no entries from X in your ledger" rather than a zero total.
- **Multi-user workspaces**: Salted `scrypt` password hashing (`N=2^17`, `r=8`, `p=1`—the OWASP minimum, with parameters stored in each hash and older hashes verified and transparently rehashed on next login), `HttpOnly` + `SameSite=Lax` session cookies stored SHA-256 hashed in PostgreSQL, and every tenant-facing query scoped by `user_id`. Since migration `0002`, no `user_id` column carries a default, so a write missing its owner fails instead of landing in the demo workspace.

## Architecture

```text
Browser (Next.js App Router, 127.0.0.1:3030)
  ├── frontend/proxy.ts     per-request nonce CSP, stale-session cookie cleanup
  ├── frontend/app/         URL-routed views (/, /budgets, /subscriptions, /transactions,
  │                         /documents, /copilot, /settings), API proxy, layouts, OG image, styles/
  ├── frontend/components/  dashboard/ (with state/ domain providers), analytics/, landing/,
  │                         subscriptions/, draft-fields.tsx, review-form.tsx, shared UI
  └── frontend/lib/         API client (api-client.ts), types, formatters & ledger clock
                            (formatters.ts), Decimal-matching money/FX (money.ts),
                            category taxonomy, shared transaction draft form (draft-form.ts)
       │ Same-origin requests, HttpOnly bl_session cookie, nonce CSP + Origin checks
       ▼
Next.js API Proxy (/api/[...path]/route.ts)
  │ Explicit route/method allowlist, CSRF origin checks, X-Forwarded-For, sandboxed file headers
  ▼
FastAPI Backend (backend/ledger/, 127.0.0.1:8765 via compose.local.yaml)
  ├── routers/              deps.py, system, auth, documents, ledger_routes, subscriptions, ask
  ├── services/             documents.py, entries.py, recurring.py (transactions, S3, model calls)
  ├── migrations/           numbered SQL migrations (0001_initial.sql, 0002_require_user_id.sql,
  │                         legacy_baseline.sql) tracked in schema_migrations
  ├── documents.py          pypdf, python-docx, Pillow + Tesseract OCR
  ├── approval.py           LangGraph PostgresSaver + interrupt() review checkpoint
  ├── cadence.py + subscriptions/  cadence math, advisory-locked materializer, CRUD
  ├── ask.py + actions/     compiled LangGraph Q&A/command router, hybrid RAG, action proposals
  ├── providers/            Ollama, Cerebras, OpenAI, Anthropic, fixture adapters, usage metering
  └── circuit_breaker.py    thread-safe CLOSED -> OPEN -> HALF_OPEN upstream guard
       │
       ├──► PostgreSQL 17 + pgvector 0.8.7   (ledger tables, HNSW embeddings, LangGraph checkpoints)
       ├──► Floci S3 (127.0.0.1:4566 local)  (originals/<user_id>/<sha256>)
       └──► Ollama (local default)           (embeddinggemma always local; qwen3.5:4b default)

Evaluation & tooling
  ├── evals/                41-document / 58-question labelled dataset, generator, runner, scorer tests
  └── scripts/              start.sh, verify.sh, run-evals.sh, seed_demo_data.py, dev/
```

Every dashboard view has its own URL (`/`, `/budgets`, `/subscriptions`, `/transactions`, `/documents`, `/copilot`, `/settings`) with period (`month`, `from`/`to`, `start`/`end`) and filter (`category`, `show`, `q`, `status`) query parameters so bookmarks, Back, and refresh preserve state. Dashboard dates ("today", default month, renewal countdowns) follow `GET /api/meta` (`today`, `timezone`) in `LEDGER_TIMEZONE` rather than the browser clock.

### Review checkpoints & Copilot graph

- **Durable review checkpoints (`approval.py`)**: I used LangGraph directly without LangChain wrappers because all I wanted was durable PostgreSQL checkpoints (`interrupt()` / `Command(resume=...)`). Each uploaded document gets a review thread paused at `interrupt()`, so a pending draft survives container restarts. A row lock on the document serialises review submits. The LangGraph checkpoint, written in the same database transaction as the ledger change, answers a repeated submit with the stored result and refuses a different decision with `409`. Any change that puts a reviewed document back to pending—such as deleting its entry or replacing a billed cycle it was merged into—restarts its review thread in that same transaction.
- **Copilot graph (`ask.py`)**: `ask.py` is a single LangGraph compiled once at import. Its nodes (`classify`, `plan`, `act`, `retrieve`, `compose`) receive the request's database pool, settings, provider, and user through LangGraph runtime context, and conditional edges carry the casual, action, and retrieval routes. Commands on existing records or budgets (mark paid, set budget, pause a subscription, …) are resolved by a deterministic parser without the model; new entries and subscriptions are drafted by the model first. A valid model tool choice is never overridden—the parser fallback and question-based heuristics only answer when the model calls no valid tool. Every reply records its `route` (`casual`, `parser_action`, `model_action`, `model_tools`, `parser_fallback`, `heuristic_tools`) in the response and trace. Answering never bills subscriptions.

### Rate limiting, body caps & circuit breaker

- **Rate limiting (`backend/ledger/routers/deps.py`)**: An in-memory `SlidingWindowRateLimiter` caps every state-changing request per user (per session for guests) and per client IP, with tighter limits on auth, guest login, uploads, manual entries, materialization, and `/api/ask`, plus a per-email limit on login and signup (`429` with `Retry-After`). Guests share one demo user, so they share the per-user caps on uploads and `/api/ask` while the general write cap applies per guest session. Per-IP limits require `TRUSTED_PROXY_IPS` (Compose defaults to `web`; accepts IPs, CIDRs, and hostnames resolved with a 60 s cache) and an edge proxy forwarding `X-Forwarded-For`. A semaphore bounds concurrent OCR, LLM, and embedding calls, and embeddings and S3 writes happen before the database transaction opens.
- **Request body caps (`backend/ledger/api.py`)**: Request bodies are capped at 64 KiB by default, with 8 MiB for uploads (`POST /api/documents`), 256 KiB for `/api/ask`, and 1 MiB for `PUT /api/categories`, all returning `413`.
- **Circuit breaker (`backend/ledger/circuit_breaker.py`)**: All network model adapters (`Ollama`, `OpenAI`, `Anthropic`, `Cerebras`) run behind a thread-safe `CLOSED -> OPEN -> HALF_OPEN` circuit breaker. After 4 consecutive transient failures (timeouts, connection errors, HTTP `408`/`429`/`5xx`; `4xx` validation errors never trip it), the breaker opens for 45 seconds and fast-fails with HTTP `503` + `Retry-After` before probing recovery.

## Prompt injection & security model

Uploaded receipts and invoices are treated as untrusted input:

1. **Human review before any write**: Extracting a receipt only creates a `pending` draft. Nothing enters `entries` or `subscriptions` until you inspect the highlighted source excerpt and click **Save to ledger**.
2. **Read-only Copilot tools**: The chat graph (`ask.py`) has no write tools. Mutations only produce a preview card in the UI; plain `"yes"` confirms only a single non-destructive proposal, while destructive actions (`delete`, `cancel`), multi-item batches, and document approvals always require an explicit button click. Pending proposals stay open until answered or replaced by a newer proposal.
3. **Approved-only retrieval & tag isolation (defence in depth)**: RAG search only queries `approved` documents. Document text, retrieved excerpts, and chat history are wrapped in XML delimiters. Look-alike closing tags (Unicode compatibility forms, Cyrillic/Greek/Armenian homoglyphs, Latin small capitals, invisible characters, HTML entities) are neutralised, untrusted JSON escapes `<`, and user category IDs reach prompts only as slugs. This raises the bar but cannot guarantee a model ignores embedded instructions. The hard guarantees are items 1 and 2: models have no write tools, and nothing reaches the ledger without your explicit confirmation.
4. **No LLM math**: Cash in, cash out, unpaid totals, vendor and category totals with their breakdowns, budgets, and subscription burn are computed in SQL and `Decimal`; where the browser converts or rounds money (FX previews, Copilot budget limits, draft editors), `frontend/lib/money.ts` reproduces the API's `Decimal` rounding and ISO minor units (verified against `fx.py` across 6,007 cases; budget spend in the Budgets panel sums integer hundredths in TypeScript). The model only quotes these figures and says so when no exact total exists for what was asked.
5. **No XSS or markdown exfiltration**: Chat answers render through a custom React text parser (plain text, lists, and bold only—no `dangerouslySetInnerHTML`, no external markdown images). Pages receive a per-request nonce `Content-Security-Policy` from `frontend/proxy.ts` (`script-src` has no `'unsafe-inline'` and no `'unsafe-eval'` in production; `style-src` keeps `'unsafe-inline'` for React style attributes). All inline document previews—including PDFs—carry a sandboxed `Content-Security-Policy`.
6. **Zero-PII telemetry**: Optional Langfuse tracing (`LANGFUSE_*`) sends an allowlist of scalar operational fields (provider, model, latency, token counts, estimated USD cost, plus `<provider>.structured.outcome`, `ask.route`, and `ask.command_parser` events) and never exports raw receipts, prompts, or answers.
7. **HTTP, container & export hygiene**: Loopback-only ports in local Compose (and internal-only backend networks in `compose.yaml`); all containers drop every Linux capability (`cap_drop: [ALL]`) and set `no-new-privileges:true`, and all except `ollama` run as a non-root user (`postgres`, `s3`, and `model-setup` also use read-only root filesystems); strict `401` auth enforcement; CSRF origin/`Sec-Fetch-Site` checks; self-hosted `next/font` fonts (no runtime requests to Google); and CSV formula-injection escaping (`=`, `+`, `-`, `@`).

## Local Ollama vs. cloud LLMs & configuration

Copy `.env.example` to `.env` if you want to switch providers or adjust workspace settings. Embeddings (`embeddinggemma`) always stay local on Ollama. Cloud providers are opt-in:

| Provider | Config | What leaves your machine |
| --- | --- | --- |
| **Ollama (default)** | `LLM_PROVIDER=ollama` (`qwen3.5:4b`) | Nothing. Everything runs locally. |
| **Cerebras** | `LLM_PROVIDER=cerebras` + `CEREBRAS_API_KEY` | Extracted receipt text and period summaries (capped by `CEREBRAS_MAX_TOKENS`; usage persists across restarts in `token_usage`) |
| **OpenAI** | `LLM_PROVIDER=openai` + `OPENAI_API_KEY` | Extracted receipt text and period summaries (`store=False`; optionally capped by `LLM_MAX_TOKENS`) |
| **Anthropic** | `LLM_PROVIDER=anthropic` + `ANTHROPIC_API_KEY` | Extracted receipt text and period summaries (optionally capped by `LLM_MAX_TOKENS`) |

Key environment variables (see `.env.example` for the full list):

- `LLM_MODEL`: Override any provider's default model.
- `LLM_MAX_TOKENS` (optional): Cumulative token ceiling for OpenAI and Anthropic, counted across restarts in `token_usage`; leave it unset to meter usage and estimated USD cost without a cap.
- `LEDGER_TIMEZONE` (default `UTC`): IANA time zone (for example `Europe/Berlin`) whose calendar date the ledger treats as today. Subscription billing, the default overview month, `GET /api/meta` (`today`, `timezone`), dashboard date controls, and MCP summaries without a month roll over at midnight in this zone.

Note on offline builds: the frontend downloads its two fonts (`Schibsted Grotesk` and `Chivo Mono`) once during `npm run build` / `docker build` so they can be self-hosted with zero Google requests at runtime.

## Evaluation

`evals/` holds **41 labelled documents** (`TXT`, `PDF`, scanned `PDF`, `PNG`, and `DOCX` in 12 currencies, with open invoices, refunds, recurring subscriptions, and prompt-injection attempts) and **58 questions** with gold totals, gold citations, and expected routes.

```sh
# Measure a real model provider through the live API (Ollama by default, or LLM_PROVIDER + API key)
# Writes evals/results/<provider>-<model>-<date>.json and .md
./scripts/run-evals.sh models

# Smoke-test the harness end to end with the deterministic fixture provider
./scripts/run-evals.sh fixture
```

`./scripts/run-evals.sh fixture` only verifies that the harness runs and that the API still answers in the expected shapes; its scores say nothing about model quality and should never be quoted as model performance. See [evals/README.md](evals/README.md) for dataset details, metrics, and scoring rules.

## Known limitations & tradeoffs

- **Static reference FX rates**: Currency conversion uses a 34-currency reference table (`2026-12-01` snapshot in `backend/ledger/fx.py`) rather than fetching live or historical transaction-date spot rates. Conversions divide once at full precision and round half-up to each currency's ISO 4217 minor unit (the 6-decimal rate is display-only). Currencies outside those 34 codes are rejected with `422` instead of silently converting 1:1.
- **Single-node local defaults**: Rate-limit, circuit-breaker, and in-flight token-budget reservation state lives in FastAPI process memory (cumulative token usage is persisted in PostgreSQL `token_usage`). If you scale to multiple API workers, swap in-memory limiters for Redis or PostgreSQL-backed state.
- **Plain SQL migrations (no Alembic)**: The schema is versioned with plain SQL rather than Alembic. Numbered files in `backend/ledger/migrations/` run once each, in order, under a PostgreSQL advisory lock at API startup (`db.setup`) and are recorded in `schema_migrations`. Pre-migration databases are recognised automatically: `legacy_baseline.sql` adds what is missing without dropping data, and `0001` is recorded as applied. To change the schema, add `NNNN_description.sql`.
- **Basic account lifecycle**: Auth handles signup, login, session logout, and Guest Demo switching. Password-reset emails, email verification, and MFA are intentionally left out for self-hosted/local use. Without email verification, signup status (`201` vs. neutral `409`) can still indicate whether an email is registered (mitigated by per-IP and per-email rate limits), and accounts with pre-upgrade `scrypt` hashes are distinguishable by login timing until they next sign in.
- **Not tax or statutory accounting software**: This is a cash-flow and receipt-audit workspace, not double-entry CPA bookkeeping.

## Self-hosting checklist (VPS / private network)

If you put this behind Caddy, nginx, or a Cloudflare Tunnel:

1. Set a strong `POSTGRES_PASSWORD` (and real S3 credentials if pointing at AWS S3 / R2) in `.env`.
2. Keep `REQUIRE_AUTH=true` and `EXPOSE_OPENAPI=false`.
3. Set `ALLOW_SIGNUP=false` once your accounts exist, and set `ALLOW_GUEST=false` on any server reachable by people you do not trust.
4. Set `COOKIE_SECURE=true`, `PUBLIC_ORIGIN=https://your-domain.example` (locks CSRF origin checks and makes Open Graph / link-preview URLs absolute), and `LEDGER_TIMEZONE` to your IANA time zone (default `UTC`) so billing cycles and default periods roll over at your midnight. Optionally set `LLM_MAX_TOKENS` (or `CEREBRAS_MAX_TOKENS`) if using a hosted provider.
5. Run without `compose.local.yaml` (e.g. `docker compose --profile models up -d --build` or `COMPOSE_FILE=compose.yaml ./scripts/start.sh`) so only the Next.js `web` container is published behind TLS and `api`, `postgres`, `s3`, and `ollama` stay on internal Docker networks.
6. Make the edge proxy append the client address to `X-Forwarded-For` (nginx: `proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;`) or overwrite that header, and let clients reach the `web` port only through it: the API keys its per-IP rate limits on the rightmost `X-Forwarded-For` entry that `web` forwards (Compose sets `TRUSTED_PROXY_IPS=web`), so those limits are only as good as that proxy, and a proxy that sets only `X-Real-IP` puts every client in one bucket.

## Useful local tools

### Inspect Floci S3 uploads

With `compose.local.yaml` active (default under `./scripts/start.sh`):

```sh
AWS_ACCESS_KEY_ID=test AWS_SECRET_ACCESS_KEY=test AWS_DEFAULT_REGION=us-east-1 \
  aws --endpoint-url http://127.0.0.1:4566 s3 ls s3://budget-ledger/ --recursive
```

### Read-only MCP server

With the stack running (and `compose.local.yaml` active so the API listens on `127.0.0.1:8765`, or set `BUDGET_LEDGER_API_URL`), mint a read-only token inside the `api` container (it needs `DATABASE_URL`; add `--days N`, 1–365, default 30):

```sh
docker compose exec -T api /app/.venv/bin/python -m ledger.mcp_server \
  mint-token --email you@example.com
```

Then start the stdio MCP server (`summarize_ledger`) using Python 3.12 and `uv`, passing the minted token in `LEDGER_SESSION_COOKIE` (or set `REQUIRE_AUTH=false` for local single-user dev):

```sh
cd backend
LEDGER_SESSION_COOKIE="<your-read-only-token>" \
  uv run --frozen python -m ledger.mcp_server
```

The token can only read—any non-GET request with it receives `403`, and logging out with it revokes it. Without `month`, `summarize_ledger` returns the current month in `LEDGER_TIMEZONE`.

## Running tests & checks

```sh
(cd backend && uv sync --frozen && uv run ruff check . && uv run pytest -m 'not integration')
(cd backend && uv run ruff check ../evals && uv run pytest -q ../evals)
(cd frontend && npm ci && npm run typecheck && npm test && npm run build)
node scripts/audit-cohesion.mjs all
./scripts/verify.sh fixture
./scripts/verify.sh models
./scripts/verify.sh web
```

- **Backend & evals**: The non-integration backend suite has **687** tests (**629** run without a database; **58** PostgreSQL/`pgvector` tests in `test_money_pg.py`, `test_migrations_pg.py`, `test_api_pg.py`, `test_ask_pg.py`, and `test_usage_store_pg.py` run when `LEDGER_TEST_DATABASE_URL` points at a disposable `pgvector` database—every table in it is truncated—and skip otherwise), plus **26** eval scorer unit tests in `evals/test_scoring.py`.
- **Frontend**: `npm test` runs **271** Vitest tests across **22** files (`frontend/vitest.config.mts`).
- **Compose verification**: `./scripts/verify.sh` sets `REQUIRE_AUTH=false` in an isolated Compose project (overridable via `CHECK_COMPOSE_PROJECT`) and covers the fixture integration flow, local models, and Playwright browser checks. One-off local UI and stress-test helpers that CI does not run are documented in [scripts/dev/README.md](scripts/dev/README.md).
- **CI (`.github/workflows/ci.yml`)**: Runs two jobs with commit-SHA-pinned actions (and weekly Dependabot updates):
  - `tests-and-evals`: all **687** backend unit/AI and PostgreSQL/`pgvector` tests against a pinned `pgvector/pgvector:0.8.7-pg17` service, frontend typecheck + **271** Vitest tests + Next.js build, fixture OCR/S3/MCP integration flow, the eval harness smoke test (**26** scorer tests + `./scripts/run-evals.sh fixture`), and a Playwright browser check.
  - `supply-chain`: `npm audit --omit=dev`, `pip-audit`, and a `gitleaks` secret scan.

## License

[MIT](LICENSE)
