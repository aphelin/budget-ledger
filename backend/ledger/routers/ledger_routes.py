"""Ledger overview, entries, budgets, and category taxonomy endpoints."""

from __future__ import annotations

from calendar import monthrange
from datetime import date
from uuid import UUID

from botocore.exceptions import BotoCoreError, ClientError
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException

from ledger import db
from ledger.providers import ModelError
from ledger.routers.deps import (
    _RATE_LIMIT_ENTRIES_PER_MIN,
    CurrentUser,
    State,
    limit_per_user,
    rate_limit_writes,
)
from ledger.schemas import (
    BudgetList,
    BudgetUpdateRequest,
    CategoryTaxonomyResponse,
    CategoryTaxonomyUpdateRequest,
    DraftValues,
    Entry,
    Month,
    Overview,
    OverviewJson,
    ledger_today,
)
from ledger.services import entries as entry_service

router = APIRouter(tags=["ledger"], dependencies=[Depends(rate_limit_writes)])


def _overview_period(
    month: str | None,
    start_date: date | None,
    end_date: date | None,
    start_month: str | None,
    end_month: str | None,
) -> tuple[date, date, str | None]:
    """Resolve the requested period to its first and last day and the month it is shown as."""
    has_date_range = start_date is not None or end_date is not None
    has_month_range = start_month is not None or end_month is not None
    if has_date_range and has_month_range:
        raise ValueError("Provide either a date range or a month range, not both.")
    if has_date_range:
        if start_date is None or end_date is None:
            raise ValueError("Provide both start_date and end_date.")
        if start_date > end_date:
            raise ValueError("start_date must be on or before end_date.")
        return start_date, end_date, None
    if has_month_range:
        if start_month is None or end_month is None:
            raise ValueError("Provide both start_month and end_month.")
        start, _ = _month_bounds(start_month, "Select a valid month range.")
        _, end = _month_bounds(end_month, "Select a valid month range.")
        if start > end:
            raise ValueError("start_month must be on or before end_month.")
        return start, end, end_month
    selected = month or ledger_today().strftime("%Y-%m")
    start, end = _month_bounds(selected, "Select a valid month.")
    return start, end, selected


def _month_bounds(month: str, invalid: str) -> tuple[date, date]:
    try:
        start = date.fromisoformat(f"{month}-01")
    except ValueError as exc:
        raise ValueError(invalid) from exc
    return start, start.replace(day=monthrange(start.year, start.month)[1])


@router.get("/api/overview", response_model=Overview)
def overview(
    state: State,
    user_id: CurrentUser,
    month: Month | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    start_month: Month | None = None,
    end_month: Month | None = None,
) -> OverviewJson:
    """Summarise a month or range. Reading never bills: the API's timer and the dashboard's
    POST /api/subscriptions/materialize bill due subscription cycles."""
    try:
        start, end, shown_month = _overview_period(
            month, start_date, end_date, start_month, end_month
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return db.summarize_range(
        state.pool,
        start,
        end,
        month=shown_month,
        currency=state.settings.currency,
        user_id=user_id,
    )


@router.get("/api/budgets", response_model=BudgetList)
def get_budgets(state: State, user_id: CurrentUser) -> dict:
    with state.pool.connection() as connection:
        budgets = db.list_budgets(connection, currency=state.settings.currency, user_id=user_id)
    return {"currency": state.settings.currency, "budgets": budgets}


@router.put("/api/budgets", response_model=BudgetList)
def put_budgets(state: State, user_id: CurrentUser, payload: BudgetUpdateRequest) -> dict:
    try:
        with state.pool.connection() as connection:
            budgets = db.replace_budgets(
                connection, payload.budgets, currency=state.settings.currency, user_id=user_id
            )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"currency": state.settings.currency, "budgets": budgets}


@router.get("/api/categories", response_model=CategoryTaxonomyResponse)
def get_categories(state: State, user_id: CurrentUser) -> dict:
    with state.pool.connection() as connection:
        items, is_custom = db.get_user_categories(connection, user_id=user_id)
    return {"categories": items, "is_custom": is_custom}


@router.put("/api/categories", response_model=CategoryTaxonomyResponse)
def put_categories(
    state: State, user_id: CurrentUser, payload: CategoryTaxonomyUpdateRequest
) -> dict:
    try:
        with state.pool.connection() as connection:
            saved = db.save_user_categories(connection, payload.categories, user_id=user_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"categories": saved, "is_custom": True}


@router.delete("/api/categories", response_model=CategoryTaxonomyResponse)
def delete_categories(state: State, user_id: CurrentUser) -> dict:
    with state.pool.connection() as connection:
        db.delete_user_categories(connection, user_id=user_id)
    return {"categories": [], "is_custom": False}


@router.post(
    "/api/entries",
    status_code=201,
    response_model=Entry,
    dependencies=[Depends(limit_per_user("entries_create", _RATE_LIMIT_ENTRIES_PER_MIN))],
)
def create_entry(state: State, user_id: CurrentUser, payload: DraftValues) -> dict:
    try:
        return entry_service.create_entry(state, user_id, payload)
    except (ValueError, OverflowError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except ModelError as exc:
        raise HTTPException(
            status_code=502, detail="The model could not index this entry."
        ) from exc
    except (BotoCoreError, ClientError) as exc:
        raise HTTPException(
            status_code=503, detail="The manual entry note could not be stored."
        ) from exc


@router.patch("/api/entries/{entry_id}", response_model=Entry)
def patch_entry(
    state: State,
    user_id: CurrentUser,
    entry_id: UUID,
    payload: DraftValues,
    background: BackgroundTasks,
) -> dict:
    try:
        updated, reindex = entry_service.update_entry(state, user_id, entry_id, payload)
    except (ValueError, OverflowError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if reindex is not None:
        background.add_task(entry_service.reindex_note, state, user_id, reindex)
    return updated


@router.delete("/api/entries/{entry_id}")
def remove_entry(state: State, user_id: CurrentUser, entry_id: UUID) -> dict:
    entry_service.delete_entry(state, user_id, entry_id)
    return {"deleted": True, "entry_id": str(entry_id)}
