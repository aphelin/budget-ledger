# Budget Ledger — Product Context

## What it is
A localhost-first, multi-currency financial ledger workspace for individuals and small studios. Users sign into isolated personal accounts (or explore a pre-populated Guest Demo workspace), upload receipts and invoices (PDF, DOCX, TXT, JPEG, PNG), review AI-extracted drafts before anything enters the ledger, track cash-basis income/expenses, open obligations, monthly category budgets, and recurring subscriptions in a unified base currency (`USD` by default via built-in 34-currency reference FX rates), and ask grounded AI Copilot questions returning SQL-verified totals with direct citations to original documents.

## Core user flows
1. **Authentication & workspaces:** Land on the editorial overview page, launch the one-click Guest Demo workspace, or sign up / sign in to an empty private account with strict per-user isolation (`REQUIRE_AUTH=true` by default).
2. **Period overview, budgets & subscriptions:** Inspect settled cash in/out, open income/expenses, net cash position, monthly category budgets, recurring subscription schedules, and approved ledger entries across single months or custom date ranges in the configured base currency (`USD` default).
3. **Document intake & human review:** Drop or pick a file, inspect extracted evidence highlighted inside the source text, verify/edit accounting fields (with 34-currency reference FX conversion preview), and approve or reject the PostgreSQL-checkpointed draft.
4. **Cited AI Copilot Q&A & guarded action cards:** Ask natural-language questions over approved SQL totals and hybrid-indexed approved document passages, clicking through to sandboxed inline originals. Proposed ledger/budget/subscription mutations require explicit user confirmation (with mandatory button clicks for destructive, multi-item, and document-approval cards).

## Architecture & guardrails
- Localhost-first stack: Next.js App Router + FastAPI + PostgreSQL 17/`pgvector` + Floci S3 + local Ollama (`qwen3.5:4b` + `embeddinggemma`), with optional cloud LLM providers (`cerebras`, `openai`, `anthropic`).
- Built-in 34-currency **Reference FX** conversion (static reference rates — never presented as a live market feed).
- All interactive controls must preserve exact accessible labels and Playwright E2E selectors (`Monthly overview`, `Month`, `Invoice or receipt`, `Upload file`, `Save to ledger`, `Ask`, single `<article>` landmark for Q&A replies).
- Zero horizontal overflow from `320px` to `1440px`; `44px` minimum tap targets.
