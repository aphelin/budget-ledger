"""Natural-language ledger question and action endpoint."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from ledger.ask import answer_question
from ledger.providers import (
    ModelError,
    ProviderRateLimitError,
    TokenBudgetExceededError,
)
from ledger.routers.deps import (
    _RATE_LIMIT_ASK_PER_MIN,
    CurrentUser,
    State,
    limit_per_user,
    provider_http_exception,
    rate_limit_writes,
)
from ledger.schemas import Answer, AskRequest
from ledger.state import heavy_work_slot

router = APIRouter(tags=["ask"], dependencies=[Depends(rate_limit_writes)])


@router.post(
    "/api/ask",
    response_model=Answer,
    dependencies=[Depends(limit_per_user("ask", _RATE_LIMIT_ASK_PER_MIN))],
)
def ask(state: State, user_id: CurrentUser, payload: AskRequest) -> dict:
    try:
        with heavy_work_slot(state):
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
