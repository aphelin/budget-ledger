"""System, health, FX, and workspace metadata endpoints."""

from __future__ import annotations

import logging

import psycopg
from fastapi import APIRouter, Depends, HTTPException
from psycopg_pool import PoolTimeout

from ledger import auth, db
from ledger.fx import fx_payload
from ledger.providers import DEFAULT_MODELS, CerebrasProvider
from ledger.routers.deps import Pool, SignedInUser, State, rate_limit_writes
from ledger.schemas import WorkspaceMeta

logger = logging.getLogger(__name__)

router = APIRouter(tags=["system"], dependencies=[Depends(rate_limit_writes)])


@router.get("/api/health")
def health(pool: Pool) -> dict:
    try:
        with pool.connection() as connection:
            connection.execute("SELECT 1")
    except (psycopg.Error, PoolTimeout) as exc:
        logger.warning("Health check DB probe failed: %s", exc)
        raise HTTPException(status_code=503, detail="Database unavailable.") from exc
    return {"status": "ok"}


@router.get("/api/fx")
def get_fx(state: State) -> dict:
    return fx_payload(state.settings.currency)


@router.get("/api/meta", response_model=WorkspaceMeta)
def meta(state: State, signed_in: SignedInUser) -> dict:
    settings = state.settings
    model_name = (
        getattr(state.provider, "model", None)
        or settings.llm_model
        or DEFAULT_MODELS.get(settings.llm_provider, settings.llm_provider)
    )
    if signed_in is None and settings.require_auth:
        return WorkspaceMeta(
            currency=settings.currency,
            provider=settings.llm_provider,
            model=model_name,
            recorded_months=[],
            total_entries=0,
            total_documents=0,
        ).model_dump(mode="json")
    tokens_used = token_limit = None
    if isinstance(state.provider, CerebrasProvider):
        tokens_used, token_limit = state.provider.tokens_used, state.provider.token_limit
    return db.workspace_meta(
        state.pool,
        currency=settings.currency,
        provider=settings.llm_provider,
        model=model_name,
        cerebras_tokens_used=tokens_used,
        cerebras_token_limit=token_limit,
        user_id=signed_in or auth.DEMO_USER_ID,
    )
