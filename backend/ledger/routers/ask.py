"""Natural-language ledger question and action endpoint."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from ledger.ask import answer_question
from ledger.providers import (
    ModelError,
    ProviderRateLimitError,
    TokenBudgetExceededError,
)
from ledger.routers.deps import (
    _RATE_LIMIT_ASK_PER_MIN,
    _enforce_user_and_ip_rate_limit,
    _heavy_work_slot,
    get_state,
    provider_http_exception,
    rate_limit_writes,
    require_user_id,
)
from ledger.schemas import Answer, AskRequest

router = APIRouter(tags=["ask"], dependencies=[Depends(rate_limit_writes)])


@router.post("/api/ask", response_model=Answer)
def ask(request: Request, payload: AskRequest) -> dict:
    state = get_state(request)
    user_id = require_user_id(request)
    _enforce_user_and_ip_rate_limit(
        request,
        "ask",
        _RATE_LIMIT_ASK_PER_MIN,
        user_id,
    )
    try:
        with _heavy_work_slot(request):
            return answer_question(
                state.pool,
                state.settings,
                state.provider,
                state.embedder,
                payload.question,
                payload.month,
                start_date=payload.start_date,
                end_date=payload.end_date,
                history=[turn.model_dump() for turn in payload.history],
                user_id=user_id,
            )
    except (TokenBudgetExceededError, ProviderRateLimitError, ModelError) as exc:
        raise provider_http_exception(
            exc, model_error_detail="The model could not answer this question."
        ) from exc
