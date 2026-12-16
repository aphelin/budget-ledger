"""Password hashing cost, signup enumeration, and read-only tokens."""

import hashlib
from contextlib import nullcontext
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from ledger import api, auth, db, mcp_server
from ledger.config import Settings
from tests.core.test_security_hardening import _fake_pool, _make_auth_store

SALT = b"0123456789abcdef"


def _stored_hash(password: str, *, n: int) -> str:
    key = hashlib.scrypt(
        password.encode(), salt=SALT, n=n, r=8, p=1, maxmem=256 * 1024 * 1024, dklen=32
    )
    return f"scrypt${n}$8$1${SALT.hex()}${key.hex()}"


def test_new_hashes_meet_the_owasp_scrypt_minimum():
    stored = auth.hash_password("correct horse battery")

    _, n, r, p, _salt, _key = stored.split("$")
    assert (int(n), int(r), int(p)) == (2**17, 8, 1)
    assert auth.verify_password("correct horse battery", stored)
    assert not auth.verify_password("wrong horse battery", stored)
    assert not auth.password_needs_rehash(stored)


def test_hashes_that_need_more_than_64_mib_still_verify():
    assert auth.verify_password("pw-131072", _stored_hash("pw-131072", n=2**17))


def test_login_rehashes_a_legacy_hash_only_after_the_password_matches():
    user_id = uuid4()
    legacy = _stored_hash("legacy-pass-42", n=2**14)
    updates: list[tuple] = []

    def execute(sql, params=None):
        normalized = " ".join(sql.split())
        if normalized.startswith("SELECT id, email, name, password_hash, is_guest FROM users"):
            row = {
                "id": user_id,
                "email": "ana@example.com",
                "name": "Ana",
                "password_hash": legacy,
                "is_guest": False,
            }
            return SimpleNamespace(fetchone=lambda: row)
        if normalized.startswith("UPDATE users SET password_hash"):
            updates.append(params)
        return SimpleNamespace(fetchone=lambda: None)

    pool = _fake_pool(execute)
    assert auth.authenticate_user(pool, email="ana@example.com", password="wrong") is None
    assert updates == []

    user = auth.authenticate_user(pool, email="ana@example.com", password="legacy-pass-42")

    assert user is not None and user["id"] == user_id
    assert len(updates) == 1
    new_hash, updated_id = updates[0]
    assert updated_id == user_id
    assert new_hash.startswith("scrypt$131072$8$1$")
    assert auth.verify_password("legacy-pass-42", new_hash)


def test_signup_does_not_confirm_that_an_email_is_registered():
    execute, *_ = _make_auth_store()
    settings = Settings(_env_file=None, llm_provider="ollama", rate_limit_enabled=False)
    app = api.create_app(settings)
    app.state.settings = settings
    app.state.pool = _fake_pool(execute)
    client = TestClient(app)
    account = {"name": "Ana", "email": "ana@example.com", "password": "password123"}

    assert client.post("/api/auth/signup", json=account).status_code == 201
    client.cookies.clear()
    duplicate = client.post("/api/auth/signup", json={**account, "email": "ANA@example.com"})

    assert duplicate.status_code == 409
    detail = duplicate.json()["detail"].lower()
    assert "exists" not in detail and "registered" not in detail and "taken" not in detail


def test_signup_attempts_are_limited_per_email(monkeypatch):
    def duplicate(*_args, **_kwargs):
        raise auth.DuplicateEmailError("Could not create a workspace with these details.")

    monkeypatch.setattr(auth, "create_user", duplicate)
    execute, *_ = _make_auth_store()
    settings = Settings(
        _env_file=None,
        llm_provider="ollama",
        rate_limit_enabled=True,
        trusted_proxy_ips="10.0.0.0/8",
    )
    app = api.create_app(settings)
    app.state.settings = settings
    app.state.pool = _fake_pool(execute)
    client = TestClient(app, client=("10.0.0.5", 50000))

    def signup(client_ip: str):
        return client.post(
            "/api/auth/signup",
            json={"name": "Ana", "email": "ana@example.com", "password": "password123"},
            headers={"x-forwarded-for": client_ip},
        )

    for attempt in range(10):
        assert signup(f"203.0.113.{attempt}").status_code == 409
    assert signup("198.51.100.1").status_code == 429


def test_read_only_token_can_read_but_never_write():
    execute, users, sessions, _deleted, _pruned = _make_auth_store()
    user_id = uuid4()
    users[user_id] = {
        "id": user_id,
        "email": "ana@example.com",
        "name": "Ana",
        "password_hash": "",
        "is_guest": False,
    }
    with nullcontext(SimpleNamespace(execute=execute)) as connection:
        token = auth.create_read_only_token(connection, user_id, days=7)
    assert auth.is_read_only_token(token)
    assert auth.hash_session_token(token) in sessions
    assert not auth.is_read_only_token(auth.generate_session_token()[0])

    settings = Settings(_env_file=None, llm_provider="fixture", require_auth=True)
    app = api.create_app(settings)
    app.state.settings = settings
    app.state.pool = _fake_pool(execute)
    client = TestClient(app, cookies={auth.SESSION_COOKIE: token})

    assert client.get("/api/auth/me").json()["user"]["email"] == "ana@example.com"
    assert client.get("/api/overview?month=2026-05&materialize=false").status_code == 200
    for method, path, body in (
        ("PUT", "/api/budgets", {"budgets": []}),
        ("POST", "/api/ask", {"question": "What did I spend?", "month": "2026-05"}),
        ("DELETE", "/api/categories", None),
    ):
        denied = client.request(method, path, json=body)
        assert denied.status_code == 403, path
        assert denied.json() == {"detail": "This token can only read the ledger."}


def test_mcp_cli_mints_a_read_only_token(monkeypatch, capsys):
    user_id = uuid4()
    inserted: list[tuple] = []

    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

        def execute(self, sql, params=None):
            normalized = " ".join(sql.split())
            if normalized.startswith("SELECT id FROM users"):
                found = {"id": user_id} if params == ("ana@example.com",) else None
                return SimpleNamespace(fetchone=lambda: found)
            if normalized.startswith("INSERT INTO sessions"):
                inserted.append(params)
            return SimpleNamespace(fetchone=lambda: None)

    monkeypatch.setattr(mcp_server.psycopg, "connect", lambda *_args, **_kwargs: Connection())

    mcp_server.main(["mint-token", "--email", " Ana@Example.com ", "--days", "7"])

    token = capsys.readouterr().out.strip()
    assert auth.is_read_only_token(token)
    assert [(token_hash, owner) for token_hash, owner, _expires in inserted] == [
        (auth.hash_session_token(token), user_id)
    ]
    with pytest.raises(SystemExit) as unknown:
        mcp_server.main(["mint-token", "--email", "nobody@example.com"])
    assert unknown.value.code == 1


def test_the_landing_page_counts_the_demo_files_the_way_the_vault_lists_them(monkeypatch):
    counted: list = []

    def count_documents(_connection, *, user_id):
        counted.append(user_id)
        return 100

    monkeypatch.setattr(db, "count_documents", count_documents)
    app = api.create_app(Settings(_env_file=None, llm_provider="fixture"))
    app.state.pool = _fake_pool(lambda _sql, _params=None: SimpleNamespace(fetchone=lambda: None))

    status = TestClient(app).get("/api/auth/me").json()

    assert status["demo_documents"] == 100
    assert counted == [auth.DEMO_USER_ID]
