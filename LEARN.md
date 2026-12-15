# Learn AI engineering with Budget Ledger

Start with **one receipt and one question**. Follow each through the app before opening the next set of files. Each lesson gives you a reading order, something to try, and a question you should be able to answer from the code.

## 1. Use the app before reading it

Open [Budget Ledger](http://127.0.0.1:3030/). If it’s stopped, follow the [startup instructions](README.md#quick-start). Keep the default local models for these exercises.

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

## 2. Learn the FastAPI entry point

1. [api.py](backend/ledger/api.py) → Read `create_app`, then skim `upload_file`, `review`, `overview`, and `ask`. Start with the route decorators and function signatures. `lifespan` creates the shared database pools, model clients, and approval flow.
2. [schemas.py](backend/ledger/schemas.py) → Read `DraftValues`, `ReviewRequest`, `Overview`, and `Answer`. Compare a draft with missing fields to the stricter rules in `DraftValues.confirmed()`.
3. [config.py](backend/ledger/config.py) → Follow `Settings` to see where the database, currency, and model provider come from.

Think of a FastAPI route as a typed HTTP controller method and a Pydantic model as a request/response schema with built-in validation. Look for where the route handler delegates business logic to an ordinary Python function.

**Try it.** With `EXPOSE_OPENAPI=true` (and either a `bl_session` cookie from signing in or `REQUIRE_AUTH=false` in local dev), open [FastAPI’s interactive docs](http://127.0.0.1:8765/docs) and call `GET /api/overview` with `month=2026-05`. Find the same numbers in the UI and in the JSON.

**Check yourself.** Which fields can the model leave empty in a draft? Which operation requires them before money appears in the ledger?

## 3. Follow an upload through OCR, extraction, and storage

1. [api.py](backend/ledger/api.py) → Follow `upload_file` in order. It checks the size and SHA-256 digest, parses the file, extracts a draft, verifies its evidence, indexes the text, stores the original, and starts approval.
2. [documents.py](backend/ledger/documents.py) → Start at `read_document`. Follow `_read_pdf` to see how a text PDF yields source pages. Follow `_ocr_page` and `_ocr_image` for scans and photos. Notice the bounds on the amount of OCR work and the source labels preserved for citations.
3. [storage.py](backend/ledger/storage.py) → Follow `Originals.put` and `Originals.get`. The original bytes go to Floci through `boto3` using the file’s digest as part of the object key.
4. [schema.sql](backend/ledger/schema.sql) → Start with the three core document/ledger tables (`documents` for uploads and drafts, `entries` for approved accounting data, and `chunks` for searchable passages and vectors), then skim the companion tables (`users`, `sessions`, `category_budgets`, `user_categories`, `subscriptions`, `token_usage`). A pending document can already appear in search; cash totals always use approved entries only.

**Try it.** Upload the exact same sample a second time. Match the duplicate message to the digest lookup and the uniqueness rule in SQL. Then read [the scanned PDF test fixture](backend/tests/integration/test_app.py#L69) and see how it creates an image-only PDF so the test exercises real OCR.

**Check yourself.** Where would you look if a PDF uploaded successfully but the quantity in its draft was wrong? Where are the original file, the extracted draft, and the text used for retrieval stored?

## 4. Trace human approval and the ledger numbers

1. [approval.py](backend/ledger/approval.py) → Read `ApprovalFlow.start`, `ask_for_review`, and `ApprovalFlow.resume`. `interrupt()` pauses the graph. The document ID is the thread ID used to find the saved state. The review request resumes that same thread with `Command(resume=...)`.
2. [api.py](backend/ledger/api.py) → Read `review` again. Follow the validation, row lock, ledger update, and graph resume inside the request. Notice how an identical retry returns the existing result and how a conflicting decision is handled.
3. [db.py](backend/ledger/db.py) → Read `apply_review`, `_save_entry`, `_merge_invoice`, and `summarize`. Follow the matching invoice reference and payment date through the SQL. Amounts use Python `Decimal` and PostgreSQL `numeric`.

**Try it.** Read `test_pause_resume_same_checkpoint_and_idempotent_retry` in [test_approval.py](backend/tests/core/test_approval.py). Predict what happens after the first approval and after the retry. Then read the approval and restart portion of [the integration test](backend/tests/integration/test_app.py#L119) to see how it checks that the saved state survives an API restart.

```sh
cd backend
uv run --frozen pytest -q tests/core/test_approval.py
```

**Check yourself.** An invoice is issued in May and paid in June. Explain which date controls cash out and why May can still show that invoice as open.

## 5. Follow one model call and one embedding call

Open [providers.py](backend/ledger/providers.py) and follow these methods in order.

1. `build_provider` and `ModelProvider.extract` show how the selected generation model turns receipt text into a proposed entry.
2. `OllamaProvider.structured` shows the JSON schema sent with the prompt and the Pydantic validation of the response. `choose_tools` turns the model response into tool names and arguments for Python to handle.
3. `build_embedder` and `OllamaEmbedder.embed` show the other type of model call. EmbeddingGemma turns text into numbers for search. Qwen 3.5 handles extraction, tool choice, and answer writing by default.
4. Read one method in `OpenAIProvider` and the equivalent in `AnthropicProvider`. Follow how each adapter translates the same app-level contract into its SDK. The generation provider is configurable, and the embedding model stays local.

**Try it.** In [test_providers.py](backend/tests/ai/test_providers.py), find where a mocked Ollama response includes a malformed tool call. Predict which calls survive, then run the test.

```sh
cd backend
uv run --frozen pytest -q tests/ai/test_providers.py
```

**Check yourself.** Why can an invoice amount be wrong even when the output passes the JSON schema? If you switch from Ollama to Anthropic for generation, why can you keep the existing search vectors?

## 6. Learn hybrid RAG by tracing an invoice reference

1. [search.py](backend/ledger/search.py) → Read `chunks_from_pages` and `index_document`. Chunks overlap, retain their original source label, and get embedded before they enter PostgreSQL.
2. In the same file, read `search_documents` and then the `HYBRID_SEARCH` query. Follow the keyword rank, cosine distance rank, and exact invoice reference rank separately. Reciprocal rank fusion adds the scores from those ranked lists. The exact-reference branch adds a boost for matching IDs.
3. [test_search.py](backend/tests/ai/test_search.py) → Follow the matching document and query prompts, the vector validation, and the tests for keeping invoice references.

**Try it.** Ask **“Find invoice INV-HOST-030”** and then **“Which bill was for keeping my studio website online?”** Compare the cited source with the original. For the first question, trace the exact reference branch. For the second, trace how keyword and semantic results can both help rank the hosting invoice.

**Check yourself.** How does chunk overlap help when a useful phrase crosses a chunk boundary? Why is an exact invoice ID worth keeping even if the model rewrites the query?

## 7. Learn the Q&A agent and its limits

1. [ask.py](backend/ledger/ask.py) → Read `TOOLS` and `validated_plan`. The available tools are `summarize_ledger`, `search_documents`, `propose_ledger_action`, and `list_subscriptions` — all read-only on the server (proposed mutations return structured cards that require explicit user confirmation). Python validates which calls and arguments it will execute.
2. Read the three nodes inside `answer_question` in order. `plan` asks the model which tools to use. `use_tools` runs regular Python and SQL. `compose` gives the model numbered source passages and maps valid citation numbers back to actual results.
3. [test_ask.py](backend/tests/ai/test_ask.py) → Read the two-tool test, the invalid-tools test, and the fabricated-citations test. Follow the assertions to see what the app actually guarantees.

**Try it.** Compare a totals question, an invoice lookup, and the combined question from lesson 1. Before asking each one, predict which tools it needs and which output fields should be populated.

**Check yourself.** Where do the displayed totals come from? What happens if the model calls an unknown tool, returns a citation number outside the source list, or suggests a tool that changes data?

## 8. Follow a browser action and a local startup

1. [page.tsx](frontend/app/page.tsx) and [layout.tsx](frontend/app/layout.tsx) show the page entry point and shell. Jump to `upload`, `review`, and `ask` in [dashboard.tsx](frontend/app/dashboard.tsx). Follow what each handler sends and which part of the UI it updates.
2. [review-form.tsx](frontend/app/review-form.tsx) shows how draft edits become an approval payload. [ledger.ts](frontend/app/ledger.ts) holds the TypeScript response shapes, API helper, and money formatting. Compare `Draft` to the Python `DraftValues` you read earlier.
3. [The Next.js API proxy](frontend/app/api/%5B...path%5D/route.ts) receives same-origin browser calls and forwards the supported paths to FastAPI. Use [the stylesheet](frontend/app/globals.css) to find the layout rules when you’re curious about the page.
4. [start.sh](scripts/start.sh) → [compose.yaml](compose.yaml) → [API Dockerfile](Dockerfile.api) → [web Dockerfile](Dockerfile.web). Find the browser port, the backend URL used by Next.js, the local models, and the volumes that preserve the data. Use [pyproject.toml](backend/pyproject.toml) and [package.json](frontend/package.json) to see what each side installs.

**Try it.** Open the browser’s Network tab, change the month, and inspect `GET /api/overview`. Match what you see to the Next.js proxy and the FastAPI route. Find the ports and service URLs in Compose.

**Check yourself.** Can you draw the path from a click on **Save to ledger** to the approval graph and back to the changed monthly total?

## 9. Learn to prove the app works

1. [tracing.py](backend/ledger/tracing.py) → Find `observe`, `_safe_fields`, and `track_usage`. Follow a `document.extract` or `ollama.chat` span back to the code that creates it. Tracing is opt-in. The span records useful metadata such as model and token counts and leaves raw document text out of the trace.
2. [mcp_server.py](backend/ledger/mcp_server.py) → Follow the Python MCP tool to `GET /api/overview`. Compare this with the Q&A agent’s `summarize_ledger` tool. The MCP server exposes the existing monthly totals to a separate client over stdio.
3. [verify.sh](scripts/verify.sh) → [test_app.py](backend/tests/integration/test_app.py) → [CI workflow](.github/workflows/ci.yml). Read `test_fixture_flow`, `test_local_models`, and `test_nextjs`. The CI job uses deterministic fixture models for the full pipeline and browser checks. The local-model check runs Qwen 3.5 and EmbeddingGemma so you can measure actual model behavior separately.

**Try it.** Add one question with an expected source filename to the `expected` mapping in `test_fixture_flow`. Use the synthetic invoices, run the check, and verify that a deliberately wrong expected filename fails. Restore the correct expectation. The script creates an isolated Compose project for the test data.

```sh
# From the repository root
./scripts/verify.sh fixture
```

**Check yourself.** If a wrong answer appears, what evidence tells you whether the issue came from OCR, extraction, tool choice, retrieval, or answer writing? Which of those failures can the fixture eval catch, and which need a check with the real models?

## A final exercise

Close the guide and trace **an unpaid scanned invoice that you later settle with a receipt**. Draw the two graph paths, name each storage location, and explain what the user must approve. Then write one query that needs SQL totals and document evidence together. Name the test you’d add to catch a regression in that behavior.
