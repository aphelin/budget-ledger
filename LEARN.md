# Learn AI engineering with Budget Ledger

Start with **one receipt and one question**. Follow each through the app before opening the next set of files. Each lesson gives you a reading order, something to try, and a question you should be able to answer from the code.

## 1. Use the app before reading it

Open [Budget Ledger](http://127.0.0.1:3030/). If it’s stopped, follow the [startup instructions](README.md#running-it-locally). Keep the default local models for these exercises.

1. Sign up for a fresh empty personal workspace (or start with `REQUIRE_AUTH=false` for local study). Select **May 2026**. Upload [the design tool receipt](examples/design-tool-receipt.txt). Before approving it, check the proposed amount and date against the source and look at the monthly total.
2. Approve it. The receipt preserves its original **€120 EUR** amount and converts into your base currency (`USD` by default via built-in Reference FX; set `CURRENCY=EUR` if you want 1:1 EUR totals). Then approve [the hosting invoice](examples/hosting-invoice.txt) (`€30` open expense) and [the studio payment](examples/studio-income.txt) (`€450` cash in). Reuse the sample rows if you already imported them.
3. Ask **“How much did I spend in May 2026, and what was the €120 design tool charge?”** Look for the total and open the cited receipt.

Keep these two paths in mind.

```mermaid
flowchart LR
    U[Invoice upload] --> P[Parse or OCR]
    P --> D[Extract a draft]
    D --> R[Pause for human review]
    R -->|Approve| L[Ledger entry]
    P --> C[Searchable chunks]
    Q[Question] --> T[Choose tools]
    T -->|Totals| L
    T -->|Evidence| C
    L --> A[Answer with totals and sources]
    C --> A
```

## 2. Learn the FastAPI entry point and layering

1. [api.py](backend/ledger/api.py) → Read `create_app`, `lifespan` (database pools, versioned migrations via `db.setup`, model clients, approval flow, and the 15-minute subscription billing loop), body-size middleware, and the domain error handlers mapping [errors.py](backend/ledger/errors.py) (`NotFound`, `Conflict`) to `404` and `409`.
2. [routers/deps.py](backend/ledger/routers/deps.py) and `backend/ledger/routers/` → Skim [routers/documents.py](backend/ledger/routers/documents.py), [routers/ledger_routes.py](backend/ledger/routers/ledger_routes.py), [routers/subscriptions.py](backend/ledger/routers/subscriptions.py), and [routers/ask.py](backend/ledger/routers/ask.py). Routers validate HTTP requests and declare dependencies (`State`, `Pool`, `CurrentUser`), then delegate workflow orchestration—transactions, S3, and model calls—to `backend/ledger/services/` (`documents.py`, `entries.py`, `recurring.py`), which in turn call data-access modules (`db.py`, `subscriptions/`, `search.py`).
3. [schemas.py](backend/ledger/schemas.py) → Read `DraftValues`, `ReviewRequest`, `Overview`, and `Answer`. Compare a draft with missing fields to the stricter rules in `DraftValues.confirmed()`.
4. [config.py](backend/ledger/config.py) → Follow `Settings` to see where the database, currency, timezone (`LEDGER_TIMEZONE`), and model provider come from.

Think of a FastAPI route as a typed HTTP controller method and a Pydantic model as a request/response schema with built-in validation. Notice how each route stays thin and hands real work to a service function.

**Try it.** With `EXPOSE_OPENAPI=true`, `compose.local.yaml` active (default under `./scripts/start.sh`), and either a `bl_session` cookie from signing in or `REQUIRE_AUTH=false` in local dev, open [FastAPI’s interactive docs](http://127.0.0.1:8765/docs) and call `GET /api/overview` with `month=2026-05`. Find the same numbers in the UI and in the JSON.

**Check yourself.** Which fields can the model leave empty in a draft? Which operation requires them before money appears in the ledger?

## 3. Follow an upload through OCR, extraction, and storage

1. [services/documents.py](backend/ledger/services/documents.py) (called from `upload_file` in [routers/documents.py](backend/ledger/routers/documents.py)) → Follow `upload_document` in order. It checks the size and SHA-256 digest, parses the file, extracts a draft and embeds its text inside the heavy-work semaphore, verifies its evidence, stores the original in S3, then inserts the document, its search chunks, and the approval checkpoint in one short transaction.
2. [documents.py](backend/ledger/documents.py) → Start at `read_document`. Follow `_read_pdf` to see how a text PDF yields source pages. Follow `_ocr_page` and `_ocr_image` for scans and photos. Notice the bounds on the amount of OCR work and the source labels preserved for citations.
3. [storage.py](backend/ledger/storage.py) → Follow `Originals.put` and `Originals.get`. The original bytes go to Floci through `boto3` using the user ID and file digest as part of the object key.
4. [0001_initial.sql](backend/ledger/migrations/0001_initial.sql) and [0002_require_user_id.sql](backend/ledger/migrations/0002_require_user_id.sql) → Start with the three core document/ledger tables (`documents` for uploads and drafts, `entries` for approved accounting data, and `chunks` for searchable passages and HNSW vectors), then skim the companion tables (`users`, `sessions`, `category_budgets`, `user_categories`, `subscriptions`, `token_usage`). Migrations run once in order at startup under a PostgreSQL advisory lock (`schema_migrations`, with [legacy_baseline.sql](backend/ledger/migrations/legacy_baseline.sql) upgrading pre-migration databases); migration `0002` drops `user_id` defaults so missing owners fail. Both `HYBRID_SEARCH` and cash totals consider only `approved` documents and entries.

**Try it.** Upload the exact same sample a second time. Match the duplicate message to the digest lookup and the uniqueness rule in SQL. Then read [the scanned PDF test fixture](backend/tests/integration/test_app.py#L87) and see how it creates an image-only PDF so the test exercises real OCR.

**Check yourself.** Where would you look if a PDF uploaded successfully but the quantity in its draft was wrong? Where are the original file, the extracted draft, and the text used for retrieval stored?

## 4. Trace human approval, recurring billing, and ledger numbers

1. [approval.py](backend/ledger/approval.py) → Read `ApprovalFlow.start`, `ask_for_review`, `ApprovalFlow.in_transaction`, `ApprovalFlow.resume`, and `restart`/`reopen`. `interrupt()` pauses the graph using the document ID as the thread ID. The review workflow binds the checkpointer to the open database transaction via `in_transaction` and resumes that same thread with `Command(resume=...)`.
2. [services/documents.py](backend/ledger/services/documents.py) (called from `review` in [routers/documents.py](backend/ledger/routers/documents.py)) → Read `review_document`. Follow validation, the row lock on the document, the ledger update, and the transactional graph resume. An identical retry returns the recorded result from the checkpoint, a conflicting decision raises `Conflict` (`409`), and any operation that returns a reviewed document to `pending` (such as deleting its entry in [services/entries.py](backend/ledger/services/entries.py) or replacing a billed cycle it merged into) restarts its review thread in the same transaction.
3. [db.py](backend/ledger/db.py) → Read `record_review`, `save_entry`, `_merge_invoice`, and `summarize`. Follow matching invoice references, payment dates, and `GROUPING SETS` aggregation through the SQL. Amounts use Python `Decimal` and PostgreSQL `numeric`, rounded half-up to each currency’s ISO 4217 minor unit.
4. [cadence.py](backend/ledger/cadence.py), [services/recurring.py](backend/ledger/services/recurring.py), and `backend/ledger/subscriptions/` → Follow subscription cadence math (`next_occurrence`, `cycle_match_window`, run-rates) in `cadence.py`, advisory-locked cycle billing in [subscriptions/materialize.py](backend/ledger/subscriptions/materialize.py), and CRUD / review linking in [subscriptions/repository.py](backend/ledger/subscriptions/repository.py) (where approving a receipt can replace an auto-billed cycle entry).

**Try it.** Read `test_pause_resume_same_checkpoint_and_idempotent_retry` in [test_approval.py](backend/tests/core/test_approval.py). Predict what happens after the first approval and after the retry. Then read the approval and restart portion of [the integration test](backend/tests/integration/test_app.py#L161) to see how it checks that the saved state survives an API restart.

```sh
cd backend
uv run --frozen pytest -q tests/core/test_approval.py
```

**Check yourself.** An invoice is issued in May and paid in June. Explain which date controls cash out and why May can still show that invoice as open.

## 5. Follow one model call and one embedding call

Open the `backend/ledger/providers/` package and follow these modules in order:

1. [providers/factory.py](backend/ledger/providers/factory.py) and [providers/base.py](backend/ledger/providers/base.py) → Start at `build_provider` and `ModelProvider` (the abstract base class defining `extract`, `choose_tools`, `answer`, and `converse`). `LLMProvider` implements `extract`/`answer`/`converse` over an abstract `structured()` method and is shared by Ollama, Cerebras, and `SDKProvider`. [FixtureProvider](backend/ledger/providers/fixture.py) implements the contract directly for deterministic tests.
2. [providers/base.py](backend/ledger/providers/base.py) and [providers/ollama.py](backend/ledger/providers/ollama.py) → Follow `OllamaProvider.structured`, which delegates validation to `ModelProvider._structured_from_text`: strict Pydantic validation first, one re-ask with validation errors if needed, and lenient coercion as a fallback (if the re-ask cannot be sent due to timeout, `429`, open circuit, or token budget, the first reply is coerced and logged as `coerced`). Note how Ollama chooses its context window (`4096` or `12288`, with `12288` for tool selection) from an estimate that counts tool definitions and non-Latin characters. Recurring-schedule heuristics live in [providers/recurring.py](backend/ledger/providers/recurring.py), field cleaners in [providers/fields.py](backend/ledger/providers/fields.py), and JSON repair / lenient payloads in [providers/sanitizers.py](backend/ledger/providers/sanitizers.py).
3. [providers/factory.py](backend/ledger/providers/factory.py) and [providers/ollama.py](backend/ledger/providers/ollama.py) → Follow `build_embedder` and `OllamaEmbedder.embed`. EmbeddingGemma turns text into vectors for search; Qwen 3.5 handles extraction, tool choice, and answer writing by default.
4. [providers/openai_adapter.py](backend/ledger/providers/openai_adapter.py) and [providers/anthropic_adapter.py](backend/ledger/providers/anthropic_adapter.py) → Both extend `SDKProvider` and implement only `_request_structured`, `_parsed_output`, `_request_tools`, and `_tool_uses`, while token budgets and estimated USD cost tracking live in [providers/usage.py](backend/ledger/providers/usage.py). The generation provider is configurable; embeddings stay local.

**Try it.** In [test_providers.py](backend/tests/ai/test_providers.py), find where a mocked Ollama response includes a malformed tool call. Predict which calls survive, then run the test.

```sh
cd backend
uv run --frozen pytest -q tests/ai/test_providers.py
```

**Check yourself.** Why can an invoice amount be wrong even when the output passes the JSON schema? If you switch from Ollama to Anthropic for generation, why can you keep the existing search vectors?

## 6. Learn hybrid RAG by tracing an invoice reference

1. [search.py](backend/ledger/search.py) → Read `chunks_from_pages` and `index_document`. Chunks overlap, retain their original source label, carry `user_id`, and get embedded before entering PostgreSQL.
2. In the same file, read `search_documents` and the `HYBRID_SEARCH` query. Notice how the inlined `approved` scope filters to the user’s approved documents, then combines three ranked branches—GIN-indexed full-text search, `pgvector` HNSW cosine similarity (`nearest` and `semantic` CTEs with iterative scans), and exact invoice-reference matching—via Reciprocal Rank Fusion with a boost for matching IDs.
3. [test_search.py](backend/tests/ai/test_search.py) → Follow the matching document and query prompts, vector validation, and tests for preserving invoice references.

**Try it.** Ask **“Find invoice INV-HOST-030”** and then **“Which bill was for keeping my studio website online?”** Compare the cited source with the original. For the first question, trace the exact reference branch. For the second, trace how keyword and semantic results both help rank the hosting invoice.

**Check yourself.** How does chunk overlap help when a useful phrase crosses a chunk boundary? Why is an exact invoice ID worth keeping even if the model rewrites the query?

## 7. Learn the Q&A agent, deterministic commands, and limits

1. [ask.py](backend/ledger/ask.py) → Read the module docstring (the route precedence table), `TOOLS`, and `validated_plan`. The tools are `summarize_ledger` (accepting `scope`, `month`, `category`, and `categories` [2–8]), `search_documents`, `propose_ledger_action`, and `list_subscriptions`—all read-only on the server (mutations return confirmation cards, and answering never bills subscriptions). `ask.py` passes vendor and category filters into `db.summarize*` in SQL and shows the model a `summary.filters` block alongside `category_breakdown`, while the API response’s `summary` remains the plain SQL `Overview`.
2. In the same file, follow the single LangGraph compiled once at import. Its five nodes (`classify`, `plan`, `act`, `retrieve`, `compose`) receive the request’s pool, settings, provider, and user through LangGraph runtime context, and conditional edges route casual chat, actions, and retrieval. Deterministic commands on existing records or budgets resolve without the model (`parser_action`), new entries and subscriptions are drafted by the model first, and a valid model tool choice is never overridden. Every reply records its `route` (`casual`, `parser_action`, `model_action`, `model_tools`, `parser_fallback`, `heuristic_tools`) in the trace and response.
3. `backend/ledger/actions/` → Read [actions/planner.py](backend/ledger/actions/planner.py) (fixed-order handlers: status changes and budgets, subscription commands, entry edits and new entries, then short draft corrections), [actions/parsers.py](backend/ledger/actions/parsers.py) (one parser per subscription command), and [actions/subscription_actions.py](backend/ledger/actions/subscription_actions.py) (`ExistingSubscription` plus one resolver per pause/resume/cancel/delete/update action).
4. [test_ask.py](backend/tests/ai/test_ask.py) (and [test_ask_pg.py](backend/tests/ai/test_ask_pg.py) when `LEDGER_TEST_DATABASE_URL` is set) → Read the two-tool test, invalid-tools test, and fabricated-citations test to see what Python actually guarantees.

**Try it.** Compare a totals question, an invoice lookup, and the combined question from lesson 1. Before asking each one, predict which route and tools it uses and which output fields should be populated.

**Check yourself.** Where do the displayed totals come from? What happens if the model calls an unknown tool, returns a citation number outside the source list, or suggests a tool that changes data?

## 8. Follow a browser action and a local startup

1. [app/layout.tsx](frontend/app/layout.tsx), [proxy.ts](frontend/proxy.ts), and [app/(workspace)/layout.tsx](frontend/app/%28workspace%29/layout.tsx) → See how `proxy.ts` mints a per-request nonce CSP and clears stale session cookies, `app/layout.tsx` wires self-hosted `next/font` faces and theme initialization, and `app/(workspace)/layout.tsx` checks the session on the server via [lib/session.ts](frontend/lib/session.ts) before rendering [components/workspace-gate.tsx](frontend/components/workspace-gate.tsx) (landing page or dashboard). Every dashboard view has its own URL (`/`, `/budgets`, `/subscriptions`, `/transactions`, `/documents`, `/copilot`, `/settings`), mapped by [workspace-url.ts](frontend/components/dashboard/workspace-url.ts). Dashboard state lives in domain providers under `frontend/components/dashboard/state/` (`sync`, `account`, `taxonomy`, `budgets`, `subscriptions`, `overview`, `documents`, `panels`, `copilot` with `use-chat-receipts` and `use-chat-action-batches`, `upload` with `use-draft-review`, and `entries`), rendered by [screens.tsx](frontend/components/dashboard/screens.tsx); confirmed Copilot proposals execute through [chat-actions.ts](frontend/components/dashboard/chat-actions.ts), and error/not-found/loading pages live in `frontend/app/`.
2. [lib/draft-form.ts](frontend/lib/draft-form.ts) (`useDraftForm`, `draftProblem`, `toDraftPayload`) → Shows how draft edits become an API payload. The review form ([components/review-form.tsx](frontend/components/review-form.tsx), which adds evidence and recurrence), entry drawers, Copilot confirm card, and subscription drawer all share it and render their fields with [components/draft-fields.tsx](frontend/components/draft-fields.tsx). Domain types live in [lib/types.ts](frontend/lib/types.ts) (re-exported by [lib/ledger.ts](frontend/lib/ledger.ts)), API helpers (including `authApi`) in [lib/api-client.ts](frontend/lib/api-client.ts), money formatting and the ledger clock (`syncLedgerClock`, `todayIso`, `localMonth`) in [lib/formatters.ts](frontend/lib/formatters.ts), and Decimal-matching ISO minor-unit FX math (`currencyMinorUnits`, `quantizeDecimal`, `convertDecimal`, `unitRateMillionths`) in [lib/money.ts](frontend/lib/money.ts). Compare `Draft` in `lib/types.ts` to Python’s `DraftValues`.
3. [The Next.js API proxy](frontend/app/api/%5B...path%5D/route.ts) receives same-origin browser calls, checks the allowlist and CSRF origin, forwards `X-Forwarded-For`, and attaches sandboxed CSP headers to document previews. Ordered stylesheets live under `frontend/app/styles/` and are imported from [globals.css](frontend/app/globals.css).
4. [start.sh](scripts/start.sh) → [compose.yaml](compose.yaml) + [compose.local.yaml](compose.local.yaml) → [API Dockerfile](Dockerfile.api) → [web Dockerfile](Dockerfile.web) (two-stage standalone Next.js build running `node server.js`, with base images pinned by version and digest). Find the browser port, the backend URL used by Next.js, the local models, and the volumes that preserve data. Use [pyproject.toml](backend/pyproject.toml) and [package.json](frontend/package.json) to see what each side installs.

**Try it.** Open the browser’s Network tab, change the month, and inspect `GET /api/overview` (and note `POST /api/subscriptions/materialize` firing when the dashboard opens, never on `GET`). Match what you see to the Next.js proxy and the FastAPI route.

**Check yourself.** Can you draw the path from a click on **Save to ledger** to `review_document`, the transactional LangGraph checkpoint, and back to the changed monthly total?

## 9. Learn to prove the app works

1. [tracing.py](backend/ledger/tracing.py) → Find `observe`, `_safe_fields`, `trace_event`, and `track_usage`. Follow a `document.extract`, `ollama.chat`, or `ask.route` span/event back to the code that emits it. Tracing is opt-in and records scalar metadata (model, route, outcome, token counts, estimated USD cost) without exporting raw receipts, prompts, or answers.
2. [mcp_server.py](backend/ledger/mcp_server.py) → Follow the `summarize_ledger` MCP tool to `GET /api/overview` (which never bills and defaults to the current month in `LEDGER_TIMEZONE`), and read the `mint-token` subcommand that issues a read-only token for external MCP clients.
3. [verify.sh](scripts/verify.sh) → [test_app.py](backend/tests/integration/test_app.py) → [evals/README.md](evals/README.md) & [run-evals.sh](scripts/run-evals.sh) → [CI workflow](.github/workflows/ci.yml). CI runs two jobs: `tests-and-evals` (with a pinned `pgvector` service for PostgreSQL-backed pytest tests, Vitest `npm test` before the Next.js build, `Fixture integration flow (extraction, S3, retrieval, MCP)`, `Eval harness smoke test (fixture provider)`, and the Playwright browser check) and `supply-chain` (`npm audit`, `pip-audit`, and `gitleaks`). Fixture runs are deterministic harness/regression checks; for real-model quality measurement, run `./scripts/run-evals.sh models` (see [evals/README.md](evals/README.md)). Optional local UI and stress-test helpers not run in CI live in [scripts/dev/README.md](scripts/dev/README.md).

**Try it.** Add one question with an expected source filename to the `expected` mapping in `test_fixture_flow`. Use the synthetic invoices, run the check, and verify that a deliberately wrong expected filename fails. Restore the correct expectation. The script creates an isolated Compose project for the test data.

```sh
# From the repository root
./scripts/verify.sh fixture
```

**Check yourself.** If a wrong answer appears, what evidence tells you whether the issue came from OCR, extraction, tool choice, retrieval, or answer writing? Which of those failures can the fixture smoke test catch, and which need a real-model run with `./scripts/run-evals.sh models`?

## A final exercise

Close the guide and trace **an unpaid scanned invoice that you later settle with a receipt**. Draw the two graph paths, name each storage location, and explain what the user must approve. Then write one query that needs SQL totals and document evidence together. Name the test you’d add to catch a regression in that behavior.
