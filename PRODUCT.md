# Budget Ledger product overview

## What it is
A multi-currency ledger for individuals and small studios that runs on localhost by default. Users sign into isolated personal accounts (or try the pre-filled Guest Demo workspace) and upload receipts and invoices (PDF, DOCX, TXT, JPEG, PNG). They review the AI-extracted drafts before anything enters the ledger, and track cash-basis income and expenses, open obligations, monthly category budgets and recurring subscriptions in one base currency (`USD` by default, converted with built-in reference rates for 34 currencies). They can also ask the AI Copilot questions; its answers use totals computed in SQL and cite the original documents.

## Core user flows
1. **Authentication and workspaces:** From the landing page, open the Guest Demo workspace in one click, or sign up / sign in to an empty private account. Each account's data is isolated (`REQUIRE_AUTH=true` by default).
2. **Period overview, budgets and subscriptions:** See settled cash in and out, open income and expenses, net cash position, monthly category budgets, recurring subscription schedules and approved ledger entries for a single month or a custom date range, in the configured base currency (`USD` by default).
3. **Document intake and review:** Drop or pick a file, check the extracted evidence highlighted in the source text, check or edit the accounting fields (with a reference FX conversion preview), then approve or reject the draft, which is held in a PostgreSQL-backed checkpoint.
4. **Copilot questions and confirmation cards:** Ask questions in plain language. Answers combine approved SQL totals with hybrid search over approved document passages, and citations open the original file in a sandboxed inline viewer. Proposed changes to entries, budgets or subscriptions only apply after the user confirms them; destructive, multi-item and document-approval cards always need a button click.

## Architecture and constraints
- Stack: Next.js App Router, FastAPI, PostgreSQL 17 with `pgvector`, Floci S3 and local Ollama (`qwen3.5:4b` + `embeddinggemma`), with optional cloud LLM providers (`cerebras`, `openai`, `anthropic`).
- Currency conversion uses a built-in table of static reference rates for 34 currencies. The UI labels them as reference rates, not live market rates.
- The browser test (`backend/tests/integration/test_app.py::test_nextjs`) finds controls by their accessible names: `Monthly overview`, `Invoice or receipt`, `Upload file`, `Save to ledger`, `Question`, `Ask`, the `Approved entries` region, and the single `<article>` landmark for the latest Copilot reply. It picks a month through the visible period picker: the `.month-trigger-btn` button, then the `Select date or month range` dialog with its `Previous year`, `Next year` and `Apply single month` buttons. Renaming any of them breaks that test.
- No horizontal overflow from `320px` to `1440px` wide; tap targets are at least `44px`.
