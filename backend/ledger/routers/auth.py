"""Authentication and session management endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from ledger import auth
from ledger.routers.deps import (
    _RATE_LIMIT_AUTH_PER_MIN,
    _RATE_LIMIT_GUEST_PER_MIN,
    _RATE_LIMIT_LOGIN_PER_EMAIL_PER_MIN,
    _enforce_rate_limit,
    get_state,
    rate_limit_auth_writes,
)
from ledger.schemas import AuthStatus, LoginRequest, SignupRequest

router = APIRouter(tags=["auth"], dependencies=[Depends(rate_limit_auth_writes)])


def _enforce_email_rate_limit(request: Request, bucket: str, email: str) -> None:
    # Caps guesses against one account however many addresses the guesser uses.
    _enforce_rate_limit(
        request,
        bucket,
        _RATE_LIMIT_LOGIN_PER_EMAIL_PER_MIN,
        subject=f"email:{email.strip().lower()}",
    )


@router.get("/api/auth/me", response_model=AuthStatus)
def auth_me(request: Request, response: Response) -> dict:
    state = get_state(request)
    raw_token = request.cookies.get(auth.SESSION_COOKIE)
    with state.pool.connection() as connection:
        user = auth.get_session_user(connection, raw_token) if raw_token else None
        demo_documents = auth.count_demo_documents(connection)
    if auth.SESSION_COOKIE in request.cookies and user is None:
        auth.clear_session_cookie(response, request)
    return {
        "authenticated": user is not None,
        "auto_demo": not state.settings.require_auth,
        "user": user,
        "demo_documents": demo_documents,
        "base_currency": state.settings.currency,
    }


@router.post("/api/auth/signup", status_code=201, response_model=AuthStatus)
def auth_signup(request: Request, response: Response, payload: SignupRequest) -> dict:
    _enforce_rate_limit(request, "auth_signup", _RATE_LIMIT_AUTH_PER_MIN)
    _enforce_email_rate_limit(request, "auth_signup:email", payload.email)
    state = get_state(request)
    if not state.settings.allow_signup:
        raise HTTPException(
            status_code=403, detail="New account sign-ups are disabled on this workspace."
        )
    prior_token = request.cookies.get(auth.SESSION_COOKIE)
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
        if prior_token:
            auth.delete_session(connection, prior_token)
        auth.prune_expired_sessions(connection)
        raw_token = auth.create_session(connection, user["id"])
        demo_documents = auth.count_demo_documents(connection)
    auth.set_session_cookie(response, raw_token, request)
    return {
        "authenticated": True,
        "auto_demo": not state.settings.require_auth,
        "user": user,
        "demo_documents": demo_documents,
        "base_currency": state.settings.currency,
    }


@router.post("/api/auth/login", response_model=AuthStatus)
def auth_login(request: Request, response: Response, payload: LoginRequest) -> dict:
    _enforce_rate_limit(request, "auth_login", _RATE_LIMIT_AUTH_PER_MIN)
    _enforce_email_rate_limit(request, "auth_login:email", payload.email)
    state = get_state(request)
    prior_token = request.cookies.get(auth.SESSION_COOKIE)
    user = auth.authenticate_user(state.pool, email=payload.email, password=payload.password)
    if user is None:
        raise HTTPException(status_code=401, detail="Invalid email or password.")
    with state.pool.connection() as connection:
        if prior_token:
            auth.delete_session(connection, prior_token)
        auth.prune_expired_sessions(connection)
        raw_token = auth.create_session(connection, user["id"])
        demo_documents = auth.count_demo_documents(connection)
    auth.set_session_cookie(response, raw_token, request)
    return {
        "authenticated": True,
        "auto_demo": not state.settings.require_auth,
        "user": user,
        "demo_documents": demo_documents,
        "base_currency": state.settings.currency,
    }


@router.post("/api/auth/guest", response_model=AuthStatus)
def auth_guest(request: Request, response: Response) -> dict:
    _enforce_rate_limit(request, "auth_guest", _RATE_LIMIT_GUEST_PER_MIN)
    state = get_state(request)
    if not getattr(state.settings, "allow_guest", True):
        raise HTTPException(
            status_code=403, detail="Guest demo access is disabled on this workspace."
        )
    prior_token = request.cookies.get(auth.SESSION_COOKIE)
    with state.pool.connection() as connection:
        user = auth.ensure_demo_user(connection)
        if prior_token:
            auth.delete_session(connection, prior_token)
        auth.prune_expired_sessions(connection)
        raw_token = auth.create_session(connection, auth.DEMO_USER_ID)
        demo_documents = auth.count_demo_documents(connection)
    auth.set_session_cookie(response, raw_token, request)
    return {
        "authenticated": True,
        "auto_demo": not state.settings.require_auth,
        "user": user,
        "demo_documents": demo_documents,
        "base_currency": state.settings.currency,
    }


@router.post("/api/auth/logout")
def auth_logout(request: Request, response: Response) -> dict:
    state = get_state(request)
    raw_token = request.cookies.get(auth.SESSION_COOKIE)
    if raw_token:
        with state.pool.connection() as connection:
            auth.delete_session(connection, raw_token)
    auth.clear_session_cookie(response, request)
    return {"ok": True}
