"""Authentication and session management endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from psycopg import Connection

from ledger import auth, db
from ledger.routers.deps import (
    _RATE_LIMIT_AUTH_PER_MIN,
    _RATE_LIMIT_GUEST_PER_MIN,
    _RATE_LIMIT_LOGIN_PER_EMAIL_PER_MIN,
    State,
    _enforce_rate_limit,
    rate_limit_auth_writes,
)
from ledger.schemas import AuthStatus, LoginRequest, SignupRequest
from ledger.state import AppState

router = APIRouter(tags=["auth"], dependencies=[Depends(rate_limit_auth_writes)])


def _enforce_email_rate_limit(request: Request, bucket: str, email: str) -> None:
    # Caps guesses against one account however many addresses the guesser uses.
    _enforce_rate_limit(
        request,
        bucket,
        _RATE_LIMIT_LOGIN_PER_EMAIL_PER_MIN,
        subject=f"email:{email.strip().lower()}",
    )


def _auth_status(state: AppState, connection: Connection, user: dict | None) -> dict:
    return {
        "authenticated": user is not None,
        "auto_demo": not state.settings.require_auth,
        "user": user,
        # The landing page counts the demo's files the way its document vault lists them.
        "demo_documents": db.count_documents(connection, user_id=auth.DEMO_USER_ID),
        "base_currency": state.settings.currency,
    }


def _start_session(
    request: Request, response: Response, connection: Connection, user: dict
) -> None:
    """Replace any session the browser had with a new one for ``user``."""
    prior_token = request.cookies.get(auth.SESSION_COOKIE)
    if prior_token:
        auth.delete_session(connection, prior_token)
    auth.prune_expired_sessions(connection)
    auth.set_session_cookie(response, auth.create_session(connection, user["id"]), request)


@router.get("/api/auth/me", response_model=AuthStatus)
def auth_me(request: Request, response: Response, state: State) -> dict:
    raw_token = request.cookies.get(auth.SESSION_COOKIE)
    with state.pool.connection() as connection:
        user = auth.get_session_user(connection, raw_token)
        status = _auth_status(state, connection, user)
    if auth.SESSION_COOKIE in request.cookies and user is None:
        auth.clear_session_cookie(response, request)
    return status


@router.post("/api/auth/signup", status_code=201, response_model=AuthStatus)
def auth_signup(
    request: Request, response: Response, state: State, payload: SignupRequest
) -> dict:
    _enforce_rate_limit(request, "auth_signup", _RATE_LIMIT_AUTH_PER_MIN)
    _enforce_email_rate_limit(request, "auth_signup:email", payload.email)
    if not state.settings.allow_signup:
        raise HTTPException(
            status_code=403, detail="New account sign-ups are disabled on this workspace."
        )
    password_hash = auth.hash_password(payload.password)
    with state.pool.connection() as connection:
        try:
            user = auth.create_user(
                connection,
                name=payload.name,
                email=payload.email,
                password_hash=password_hash,
            )
        except auth.DuplicateEmailError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        _start_session(request, response, connection, user)
        return _auth_status(state, connection, user)


@router.post("/api/auth/login", response_model=AuthStatus)
def auth_login(
    request: Request, response: Response, state: State, payload: LoginRequest
) -> dict:
    _enforce_rate_limit(request, "auth_login", _RATE_LIMIT_AUTH_PER_MIN)
    _enforce_email_rate_limit(request, "auth_login:email", payload.email)
    user = auth.authenticate_user(state.pool, email=payload.email, password=payload.password)
    if user is None:
        raise HTTPException(status_code=401, detail="Invalid email or password.")
    with state.pool.connection() as connection:
        _start_session(request, response, connection, user)
        return _auth_status(state, connection, user)


@router.post("/api/auth/guest", response_model=AuthStatus)
def auth_guest(request: Request, response: Response, state: State) -> dict:
    _enforce_rate_limit(request, "auth_guest", _RATE_LIMIT_GUEST_PER_MIN)
    if not state.settings.allow_guest:
        raise HTTPException(
            status_code=403, detail="Guest demo access is disabled on this workspace."
        )
    with state.pool.connection() as connection:
        user = auth.ensure_demo_user(connection)
        _start_session(request, response, connection, user)
        return _auth_status(state, connection, user)


@router.post("/api/auth/logout")
def auth_logout(request: Request, response: Response, state: State) -> dict:
    raw_token = request.cookies.get(auth.SESSION_COOKIE)
    if raw_token:
        with state.pool.connection() as connection:
            auth.delete_session(connection, raw_token)
    auth.clear_session_cookie(response, request)
    return {"ok": True}
