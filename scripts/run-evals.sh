#!/usr/bin/env bash
# Run the eval set (evals/) against a throwaway Compose stack, then remove the stack.
#   fixture  smoke test of the harness with the deterministic fixture provider
#   models   measure a real provider: LLM_PROVIDER (default ollama), LLM_MODEL and the
#            provider's API key come from the environment
# Extra arguments go to evals/run.py, for example --out, --timeout or, with fixture,
# --update-baseline to save the smoke test's pass counts to evals/fixture-baseline.json.
set -euo pipefail
cd "$(dirname "$0")/.."

mode=${1:-}
case "$mode" in
    fixture|models) shift ;;
    *) echo "Usage: $0 fixture|models [evals/run.py options]" >&2; exit 2 ;;
esac

project="${CHECK_COMPOSE_PROJECT:-budget-ledger-evals-${mode}-$$}"
# The runner calls the API directly, so the local override that publishes it is needed.
export COMPOSE_FILE=compose.yaml:compose.local.yaml
# The gold totals are in USD. The runner signs up its own workspace, so sign-in stays on.
export CURRENCY=USD LEDGER_TIMEZONE=UTC REQUIRE_AUTH=true ALLOW_SIGNUP=true
export API_PORT="${CHECK_API_PORT:-18865}" WEB_PORT="${CHECK_WEB_PORT:-13130}" S3_PORT="${CHECK_S3_PORT:-14666}"

compose=(docker compose --env-file /dev/null -p "$project")
cleanup() {
    local status=$?
    if [[ "$status" -ne 0 ]]; then
        "${compose[@]}" logs --tail=50 api
    fi
    "${compose[@]}" down --volumes --remove-orphans >/dev/null 2>&1 || true
}
trap cleanup EXIT

case "$mode" in
    fixture)
        echo "Eval harness smoke test: the fixture provider measures the harness, not a model."
        export LLM_PROVIDER=fixture LLM_MODEL="" OLLAMA_URL=""
        export CEREBRAS_API_KEY="" OPENAI_API_KEY="" ANTHROPIC_API_KEY=""
        export LANGFUSE_PUBLIC_KEY="" LANGFUSE_SECRET_KEY="" LANGFUSE_BASE_URL=""
        "${compose[@]}" up -d --build --wait --wait-timeout 180 api
        ;;
    models)
        export LLM_PROVIDER="${LLM_PROVIDER:-ollama}"
        # Every provider embeds with Ollama, so a stack without an external Ollama needs one.
        if [[ -n "${BUDGET_LEDGER_OLLAMA_URL:-}" ]]; then
            export OLLAMA_URL="$BUDGET_LEDGER_OLLAMA_URL"
        else
            # An OLLAMA_URL from the caller's shell would send the API past the bundled Ollama.
            export OLLAMA_URL=""
            compose+=(--profile models)
            docker volume create budget-ledger-model-cache >/dev/null
        fi
        "${compose[@]}" up -d --build --wait --wait-timeout 900 api
        ;;
esac

(cd backend && uv run --frozen python ../evals/run.py --api-url "http://127.0.0.1:$API_PORT" "$@")
