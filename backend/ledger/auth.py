"""Multi-user authentication, scrypt password hashing, and DB-backed cookie sessions."""

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from fastapi import HTTPException, Request, Response
from psycopg import Connection
from psycopg.errors import UniqueViolation

DEMO_USER_ID = UUID("00000000-0000-0000-0000-000000000001")
DEMO_USER_EMAIL = "demo@budgetledger.local"
DEMO_USER_NAME = "Demo Workspace"

SESSION_COOKIE = "bl_session"
SESSION_TTL_DAYS = 30
SESSION_TTL_SECONDS = SESSION_TTL_DAYS * 24 * 60 * 60

SCRYPT_N = 32768
_SCRYPT_N = SCRYPT_N
_SCRYPT_R = 8
_SCRYPT_P = 1
_SCRYPT_DKLEN = 32
_SCRYPT_MAXMEM = 64 * 1024 * 1024
_DUMMY_PASSWORD_HASH = (
    f"scrypt${SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${'00' * 16}${'00' * _SCRYPT_DKLEN}"
)


class DuplicateEmailError(ValueError):
    """An account with this email address already exists."""


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    derived = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        maxmem=_SCRYPT_MAXMEM,
        dklen=_SCRYPT_DKLEN,
    )
    return f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${salt.hex()}${derived.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    if not stored_hash:
        return False
    parts = stored_hash.split("$")
    if len(parts) != 6 or parts[0] != "scrypt":
        return False
    try:
        n = int(parts[1])
        r = int(parts[2])
        p = int(parts[3])
        salt = bytes.fromhex(parts[4])
        expected = bytes.fromhex(parts[5])
    except ValueError:
        return False
    if n <= 1 or (n & (n - 1)) != 0 or r <= 0 or p <= 0 or not salt or not expected:
        return False
    try:
        derived = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=n,
            r=r,
            p=p,
            maxmem=_SCRYPT_MAXMEM,
            dklen=len(expected),
        )
    except ValueError:
        return False
    return hmac.compare_digest(derived, expected)


def hash_session_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def generate_session_token() -> tuple[str, str]:
    raw_token = secrets.token_urlsafe(32)
    return raw_token, hash_session_token(raw_token)


def _user_dict(row: dict) -> dict:
    return {
        "id": row["id"],
        "email": row["email"],
        "name": row["name"],
        "is_guest": bool(row["is_guest"]),
    }


def ensure_demo_user(connection: Connection) -> dict:
    connection.execute(
        """
        INSERT INTO users (id, email, name, password_hash, is_guest)
        VALUES (%s, %s, %s, '', true)
        ON CONFLICT (id) DO NOTHING
        """,
        (DEMO_USER_ID, DEMO_USER_EMAIL, DEMO_USER_NAME),
    )
    row = connection.execute(
        "SELECT id, email, name, is_guest FROM users WHERE id = %s",
        (DEMO_USER_ID,),
    ).fetchone()
    if row is None:
        return {
            "id": DEMO_USER_ID,
            "email": DEMO_USER_EMAIL,
            "name": DEMO_USER_NAME,
            "is_guest": True,
        }
    return _user_dict(row)


def create_user(connection: Connection, *, name: str, email: str, password: str) -> dict:
    normalized_email = email.strip().lower()
    cleaned_name = name.strip()
    user_id = uuid4()
    pw_hash = hash_password(password)
    try:
        row = connection.execute(
            """
            INSERT INTO users (id, email, name, password_hash, is_guest)
            VALUES (%s, %s, %s, %s, false)
            RETURNING id, email, name, is_guest
            """,
            (user_id, normalized_email, cleaned_name, pw_hash),
        ).fetchone()
    except UniqueViolation as exc:
        raise DuplicateEmailError("An account with this email already exists.") from exc
    assert row is not None
    return _user_dict(row)


def authenticate_user(connection: Connection, *, email: str, password: str) -> dict | None:
    normalized_email = email.strip().lower()
    row = connection.execute(
        """
        SELECT id, email, name, password_hash, is_guest
        FROM users
        WHERE lower(email) = %s AND is_guest = false
        """,
        (normalized_email,),
    ).fetchone()
    if row is None:
        verify_password(password, _DUMMY_PASSWORD_HASH)
        return None
    if not verify_password(password, row["password_hash"]):
        return None
    return _user_dict(row)


def create_session(connection: Connection, user_id: UUID) -> str:
    raw_token, token_hash = generate_session_token()
    expires_at = datetime.now(timezone.utc) + timedelta(days=SESSION_TTL_DAYS)
    connection.execute(
        """
        INSERT INTO sessions (token_hash, user_id, expires_at)
        VALUES (%s, %s, %s)
        """,
        (token_hash, user_id, expires_at),
    )
    return raw_token


def get_session_user(connection: Connection, raw_token: str | None) -> dict | None:
    if not raw_token:
        return None
    token_hash = hash_session_token(raw_token)
    row = connection.execute(
        """
        SELECT u.id, u.email, u.name, u.is_guest
        FROM sessions s
        JOIN users u ON u.id = s.user_id
        WHERE s.token_hash = %s
          AND s.expires_at > now()
        """,
        (token_hash,),
    ).fetchone()
    return _user_dict(row) if row is not None else None


def delete_session(connection: Connection, raw_token: str | None) -> None:
    if not raw_token:
        return
    token_hash = hash_session_token(raw_token)
    connection.execute("DELETE FROM sessions WHERE token_hash = %s", (token_hash,))


def prune_expired_sessions(connection: Connection) -> None:
    connection.execute(
        "DELETE FROM sessions WHERE expires_at <= %s",
        (datetime.now(timezone.utc),),
    )


def count_demo_documents(connection: Connection) -> int:
    row = connection.execute(
        "SELECT COUNT(*) AS count FROM documents WHERE user_id = %s",
        (DEMO_USER_ID,),
    ).fetchone()
    return int(row["count"]) if row and row.get("count") is not None else 0


def _is_https_request(request: Request | None) -> bool:
    if request is None:
        return False
    forwarded_proto = (
        (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
    )
    return request.url.scheme == "https" or forwarded_proto == "https"


def _is_secure_cookie(request: Request | None) -> bool:
    if request is not None:
        state = getattr(getattr(request, "app", None), "state", None)
        settings = getattr(state, "settings", None)
        if settings is not None and getattr(settings, "cookie_secure", None) is not None:
            return bool(settings.cookie_secure)
    return _is_https_request(request)


def set_session_cookie(
    response: Response, raw_token: str, request: Request | None = None
) -> None:
    response.set_cookie(
        key=SESSION_COOKIE,
        value=raw_token,
        max_age=SESSION_TTL_SECONDS,
        httponly=True,
        samesite="lax",
        secure=_is_secure_cookie(request),
        path="/",
    )


def clear_session_cookie(response: Response, request: Request | None = None) -> None:
    response.delete_cookie(
        key=SESSION_COOKIE,
        httponly=True,
        samesite="lax",
        secure=_is_secure_cookie(request),
        path="/",
    )


def resolve_session_user(request: Request) -> dict | None:
    raw_token = request.cookies.get(SESSION_COOKIE)
    if not raw_token:
        return None
    with request.app.state.pool.connection() as connection:
        return get_session_user(connection, raw_token)


def resolve_session_user_strict(request: Request) -> dict | None:
    """Resolve authenticated user; raise 401 if a session cookie was sent but is invalid/expired."""
    if SESSION_COOKIE not in request.cookies:
        return None
    raw_token = request.cookies.get(SESSION_COOKIE)
    if not raw_token:
        raise HTTPException(status_code=401, detail="Session expired or invalid. Sign in again.")
    with request.app.state.pool.connection() as connection:
        user = get_session_user(connection, raw_token)
    if user is None:
        raise HTTPException(status_code=401, detail="Session expired or invalid. Sign in again.")
    return user


def effective_user_id(request: Request) -> UUID:
    user = resolve_session_user_strict(request)
    if user is not None:
        raw_id = user["id"]
        return raw_id if isinstance(raw_id, UUID) else UUID(str(raw_id))
    settings = getattr(request.app.state, "settings", None)
    require_auth = True if settings is None else bool(settings.require_auth)
    if require_auth:
        raise HTTPException(status_code=401, detail="Authentication required.")
    return DEMO_USER_ID


require_user_id = effective_user_id
