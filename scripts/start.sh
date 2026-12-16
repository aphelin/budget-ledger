#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."

# compose.local.yaml publishes the API and S3 on loopback for local tools.
# Run with COMPOSE_FILE=compose.yaml to publish only the web container.
export COMPOSE_FILE="${COMPOSE_FILE:-compose.yaml:compose.local.yaml}"

SEED_DEMO="${SEED_DEMO:-0}"
for arg in "$@"; do
    if [[ "$arg" == "--seed-demo" ]]; then
        SEED_DEMO=1
    fi
done

if [[ -n "${OLLAMA_URL:-}" ]]; then
    docker compose up -d --build --wait --wait-timeout 300
else
    docker volume create budget-ledger-model-cache >/dev/null
    docker compose --profile models up -d --build --wait --wait-timeout 300
fi

if [[ "$SEED_DEMO" == "1" ]]; then
    echo "Seeding Guest Demo workspace (idempotent)..."
    docker compose exec -T api /app/.venv/bin/python - < scripts/seed_demo_data.py
fi

docker compose ps
