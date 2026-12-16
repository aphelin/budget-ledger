# Development scripts

One-off checks used while building the UI and tuning extraction. CI does not run them,
and nothing else in the repository calls them. The Python scripts need the backend
environment (`cd backend && uv sync`) and are run from `backend/` with `uv run python`.
Browser checks use Google Chrome or Chromium when installed, otherwise Playwright's own
Chromium (`uv run playwright install chromium`).

| Script | What it does | Needs | Cost |
| --- | --- | --- | --- |
| `audit-frontend.mjs` | Static checks on `frontend/` sources: fonts, 44px controls, reduced motion, no uppercase or violet colours, no placeholder copy, one `<article>` landmark, and the UI strings the browser test depends on. `--live <url> [--shots <dir>]` also opens the guest demo at five viewports and checks overflow, tap-target size and console errors. | Node 22; `--live` also needs `backend/.venv` and a running stack | None |
| `check-overlaps.py` | Looks for overlapping sibling elements, horizontal overflow and native `<select>` elements on the landing page and the guest demo, at six viewports in both themes. Arguments: `[base_url] [shots_dir]`. | A running stack with guest login enabled | None |
| `verify-heavy-playwright.py` | End-to-end browser run: landing page, guest demo (FX popover, date picker contrast, Copilot layout), sign-up, manual multi-currency entries, log out and back in, with screenshots. Arguments: `[base_url] [shots_dir]`. | A running stack seeded with `./scripts/start.sh --seed-demo`, sign-up and guest login enabled | One live Copilot question to the configured model provider |
| `stress-test-cerebras.py` | Generates 12 receipts and invoices (scanned and digital PDF, PNG, JPEG, DOCX, TXT), uploads and approves them, then scores extracted fields, an open-to-paid invoice merge, the May 2026 totals and five Copilot questions. Without `--api-url` it starts its own Compose stack (`compose.yaml` + `compose.local.yaml`, API on 127.0.0.1:18775, plus the `models` profile for embeddings unless `OLLAMA_URL` is set) and removes it, volumes included, at the end. | `CEREBRAS_API_KEY` in the environment or `.env` | Real Cerebras tokens on every run; it aborts once usage reaches 1,400,000 |

Examples:

```sh
node scripts/dev/audit-frontend.mjs
(cd backend && uv run python ../scripts/dev/check-overlaps.py http://127.0.0.1:3030 /tmp/overlap-shots)
(cd backend && uv run python ../scripts/dev/verify-heavy-playwright.py http://127.0.0.1:3030 /tmp/e2e-shots)
(cd backend && uv run python ../scripts/dev/stress-test-cerebras.py)
```
