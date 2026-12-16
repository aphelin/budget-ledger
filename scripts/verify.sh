#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

scenario=${1:-fixture}
case "$scenario" in
    fixture|web|models) ;;
    *) echo "Usage: $0 fixture|web|models" >&2; exit 2 ;;
esac

project="${CHECK_COMPOSE_PROJECT:-budget-ledger-check-${scenario}-$$}"
export CHECK_COMPOSE_PROJECT="$project"
# The integration tests call the API and S3 directly, not only through web.
export COMPOSE_FILE=compose.yaml:compose.local.yaml
export LLM_PROVIDER=fixture LLM_MODEL="" OPENAI_API_KEY="" ANTHROPIC_API_KEY=""
export LANGFUSE_PUBLIC_KEY="" LANGFUSE_SECRET_KEY="" LANGFUSE_BASE_URL=""
export CURRENCY=EUR OLLAMA_URL=""
# The tests use a throwaway single-user stack and never sign in; compose
# otherwise defaults REQUIRE_AUTH to true.
export REQUIRE_AUTH=false
export API_PORT="${CHECK_API_PORT:-18765}" WEB_PORT="${CHECK_WEB_PORT:-13030}" S3_PORT="${CHECK_S3_PORT:-14566}"
export BUDGET_LEDGER_TEST_API="http://127.0.0.1:$API_PORT"
export BUDGET_LEDGER_TEST_WEB="http://127.0.0.1:$WEB_PORT"
export BUDGET_LEDGER_TEST_S3="http://127.0.0.1:$S3_PORT"
export BUDGET_LEDGER_TEST_SCENARIO="$scenario"

compose=(docker compose --env-file /dev/null -p "$project")
cleanup() {
    local status=$?
    if [[ "$status" -ne 0 ]]; then
        "${compose[@]}" logs --tail=50 api
    fi
    "${compose[@]}" down --volumes --remove-orphans >/dev/null 2>&1 || true
}
trap cleanup EXIT

case "$scenario" in
    fixture)
        test_name=test_fixture_flow
        "${compose[@]}" up -d --build --wait --wait-timeout 180 api
        ;;
    web)
        test_name=test_nextjs
        "${compose[@]}" up -d --build --wait --wait-timeout 180 web
        ;;
    models)
        test_name=test_local_models
        export LLM_PROVIDER=ollama
        if [[ -n "${BUDGET_LEDGER_OLLAMA_URL:-}" ]]; then
            export OLLAMA_URL="$BUDGET_LEDGER_OLLAMA_URL"
        else
            compose+=(--profile models)
            docker volume create budget-ledger-model-cache >/dev/null
        fi
        "${compose[@]}" up -d --build --wait --wait-timeout 600 api
        ;;
esac

(cd backend && uv run --frozen pytest -q "tests/integration/test_app.py::$test_name")
case "$scenario" in
    fixture) echo "Budget Ledger fixture flow passed";;
    web) echo "Budget Ledger browser flow passed";;
    models) echo "Budget Ledger local-model flow passed";;
esac
