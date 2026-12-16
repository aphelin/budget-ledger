"""Multi-user authentication, scrypt password hashing, and DB-backed cookie sessions."""

import hashlib
import hmac
import secrets
import threading
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from fastapi import HTTPException, Request, Response
from psycopg import Connection
from psycopg.errors import UniqueViolation
from psycopg_pool import ConnectionPool

DEMO_USER_ID = UUID("00000000-0000-0000-0000-000000000001")
DEMO_USER_EMAIL = "demo@budgetledger.local"
DEMO_USER_NAME = "Demo Workspace"

SESSION_COOKIE = "bl_session"
SESSION_TTL_DAYS = 30
SESSION_TTL_SECONDS = SESSION_TTL_DAYS * 24 * 60 * 60

# OWASP Password Storage Cheat Sheet minimum for scrypt. Each hash keeps the parameters it
# was made with, so raising these only affects new hashes and rehashes on login.
SCRYPT_N = 2**17
_SCRYPT_N = SCRYPT_N
_SCRYPT_R = 8
_SCRYPT_P = 1
_SCRYPT_DKLEN = 32
_DUMMY_PASSWORD_HASH = (
    f"scrypt${SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${'00' * 16}${'00' * _SCRYPT_DKLEN}"
)
# Each hash allocates about 128 MiB, so a burst of logins must not run them all at once.
_HASH_SLOTS = threading.BoundedSemaphore(4)

READ_ONLY_TOKEN_PREFIX = "ro."
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


class DuplicateEmailError(ValueError):
    """An account with this email address already exists."""


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int, dklen: int) -> bytes:
    with _HASH_SLOTS:
        return hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=n,
            r=r,
            p=p,
            # OpenSSL needs 128 * r * (n + p + 2) bytes; the extra MiB is headroom.
            maxmem=128 * r * (n + p + 2) + 1024 * 1024,
            dklen=dklen,
        )


def _parse_password_hash(stored_hash: str) -> tuple[int, int, int, bytes, bytes] | None:
    parts = (stored_hash or "").split("$")
    if len(parts) != 6 or parts[0] != "scrypt":
        return None
    try:
        n, r, p = int(parts[1]), int(parts[2]), int(parts[3])
        salt = bytes.fromhex(parts[4])
        expected = bytes.fromhex(parts[5])
    except ValueError:
        return None
    if n <= 1 or (n & (n - 1)) != 0 or r <= 0 or p <= 0 or not salt or not expected:
        return None
    return n, r, p, salt, expected


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    derived = _scrypt(password, salt, _SCRYPT_N, _SCRYPT_R, _SCRYPT_P, _SCRYPT_DKLEN)
    return f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${salt.hex()}${derived.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    parsed = _parse_password_hash(stored_hash)
    if parsed is None:
        return False
    n, r, p, salt, expected = parsed
    try:
        derived = _scrypt(password, salt, n, r, p, len(expected))
    except ValueError:
        return False
    return hmac.compare_digest(derived, expected)


def password_needs_rehash(stored_hash: str) -> bool:
    parsed = _parse_password_hash(stored_hash)
    if parsed is None:
        return False
    n, r, p, _salt, expected = parsed
    return (n, r, p, len(expected)) != (_SCRYPT_N, _SCRYPT_R, _SCRYPT_P, _SCRYPT_DKLEN)


def hash_session_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def generate_session_token() -> tuple[str, str]:
    raw_token = secrets.token_urlsafe(32)
    return raw_token, hash_session_token(raw_token)


def is_read_only_token(raw_token: str | None) -> bool:
    # "." never occurs in token_urlsafe output, so a browser session cannot carry this prefix,
    # and the prefix is part of the hashed token, so it cannot be added or removed.
    return bool(raw_token) and raw_token.startswith(READ_ONLY_TOKEN_PREFIX)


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


def create_user(
    connection: Connection, *, name: str, email: str, password_hash: str
) -> dict:
    """Insert an account; hash the password before opening the connection."""
    normalized_email = email.strip().lower()
    cleaned_name = name.strip()
    user_id = uuid4()
    try:
        row = connection.execute(
            """
            INSERT INTO users (id, email, name, password_hash, is_guest)
            VALUES (%s, %s, %s, %s, false)
            RETURNING id, email, name, is_guest
            """,
            (user_id, normalized_email, cleaned_name, password_hash),
        ).fetchone()
    except UniqueViolation as exc:
        raise DuplicateEmailError(
            "Could not create a workspace with these details. "
            "Sign in if you already have an account, or use a different email."
        ) from exc
    assert row is not None
    return _user_dict(row)


def authenticate_user(pool: ConnectionPool, *, email: str, password: str) -> dict | None:
    """Check a password login; scrypt runs while no pooled connection is held."""
    normalized_email = email.strip().lower()
    with pool.connection() as connection:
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
    if password_needs_rehash(row["password_hash"]):
        new_hash = hash_password(password)
        with pool.connection() as connection:
            connection.execute(
                "UPDATE users SET password_hash = %s WHERE id = %s", (new_hash, row["id"])
            )
    return _user_dict(row)


def create_session(connection: Connection, user_id: UUID) -> str:
    raw_token, token_hash = generate_session_token()
    _insert_session(connection, token_hash, user_id, SESSION_TTL_DAYS)
    return raw_token


def create_read_only_token(
    connection: Connection, user_id: UUID, *, days: int = SESSION_TTL_DAYS
) -> str:
    """Mint a session token that may only read, for tools such as the MCP server."""
    raw_token = READ_ONLY_TOKEN_PREFIX + secrets.token_urlsafe(32)
    _insert_session(connection, hash_session_token(raw_token), user_id, days)
    return raw_token


def _insert_session(connection: Connection, token_hash: str, user_id: UUID, days: int) -> None:
    expires_at = datetime.now(timezone.utc) + timedelta(days=days)
    connection.execute(
        """
        INSERT INTO sessions (token_hash, user_id, expires_at)
        VALUES (%s, %s, %s)
        """,
        (token_hash, user_id, expires_at),
    )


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
    """Resolve authenticated user; raise 401 if a session cookie was sent but is invalid/expired.

    Raises 403 when a read-only token is used for anything but a read.
    """
    if SESSION_COOKIE not in request.cookies:
        return None
    raw_token = request.cookies.get(SESSION_COOKIE)
    if not raw_token:
        raise HTTPException(status_code=401, detail="Session expired or invalid. Sign in again.")
    if is_read_only_token(raw_token) and request.method not in SAFE_METHODS:
        raise HTTPException(status_code=403, detail="This token can only read the ledger.")
    # Router dependencies and handlers both resolve the user, so look it up once per request.
    user = getattr(request.state, "session_user", None)
    if user is None:
        with request.app.state.pool.connection() as connection:
            user = get_session_user(connection, raw_token)
        if user is None:
            raise HTTPException(
                status_code=401, detail="Session expired or invalid. Sign in again."
            )
        request.state.session_user = user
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
