"""System, health, FX, and workspace metadata endpoints."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Request

from ledger import auth, db
from ledger.fx import fx_payload
from ledger.providers import DEFAULT_MODELS, CerebrasProvider
from ledger.routers.deps import get_state, rate_limit_writes, resolve_user_id
from ledger.schemas import WorkspaceMeta

logger = logging.getLogger(__name__)

router = APIRouter(tags=["system"], dependencies=[Depends(rate_limit_writes)])


@router.get("/api/health")
def health(request: Request) -> dict:
    pool = getattr(get_state(request), "pool", None)
    if pool is not None and hasattr(pool, "connection"):
        try:
            with pool.connection() as connection:
                connection.execute("SELECT 1")
        except Exception as exc:
            logger.warning("Health check DB probe failed: %s", exc)
            raise HTTPException(status_code=503, detail="Database unavailable.") from exc
    return {"status": "ok"}


@router.get("/api/fx")
def get_fx(request: Request) -> dict:
    return fx_payload(get_state(request).settings.currency)


@router.get("/api/meta", response_model=WorkspaceMeta)
def meta(request: Request) -> dict:
    state = get_state(request)
    resolved_user_id = resolve_user_id(request)
    provider_obj = getattr(state, "provider", None)
    model_name = (
        getattr(provider_obj, "model", None)
        or state.settings.llm_model
        or DEFAULT_MODELS.get(state.settings.llm_provider, state.settings.llm_provider)
    )
    if resolved_user_id is None and state.settings.require_auth:
        return WorkspaceMeta(
            currency=state.settings.currency,
            provider=state.settings.llm_provider,
            model=model_name,
            recorded_months=[],
            total_entries=0,
            total_documents=0,
            cerebras_tokens_used=None,
            cerebras_token_limit=None,
        ).model_dump(mode="json")
    user_id = resolved_user_id if resolved_user_id is not None else auth.DEMO_USER_ID
    cerebras_tokens_used = None
    cerebras_token_limit = None
    if isinstance(provider_obj, CerebrasProvider):
        cerebras_tokens_used = provider_obj.tokens_used
        cerebras_token_limit = provider_obj.token_limit
    return db.workspace_meta(
        state.pool,
        currency=state.settings.currency,
        provider=state.settings.llm_provider,
        model=model_name,
        cerebras_tokens_used=cerebras_tokens_used,
        cerebras_token_limit=cerebras_token_limit,
        user_id=user_id,
    )
