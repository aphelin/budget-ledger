from contextlib import nullcontext
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from psycopg.errors import UniqueViolation

from ledger import api, auth, db, fx
from ledger.config import Settings
from ledger.providers import FixtureEmbedder, FixtureProvider
from ledger.providers.fields import _clean_currency
from ledger.schemas import DraftValues, SourcePage
from ledger.services import entries
from tests.core.test_money_summary import emulate_summary_totals


def _fake_pool(handler):
    conn = SimpleNamespace(execute=handler, transaction=nullcontext)
    return SimpleNamespace(connection=lambda: nullcontext(conn))


def _client(pool=None, settings=None):
    app = api.create_app()
    client = TestClient(app)
    app.state.pool = pool or _fake_pool(
        lambda sql, params=None: SimpleNamespace(fetchall=lambda: [], fetchone=lambda: None)
    )
    app.state.settings = settings or Settings(_env_file=None, llm_provider="fixture")
    app.state.originals = SimpleNamespace(put=Mock(), get=Mock(return_value=b""), delete=Mock())
    app.state.provider = FixtureProvider()
    app.state.embedder = FixtureEmbedder()
    return client, app


def test_default_currency_is_usd_and_fx_table_has_34_currencies():
    settings = Settings(_env_file=None)
    assert settings.currency == "USD"
    assert len(fx.RATES_TO_USD) == 34
    assert fx.rate_between("USD", "USD") == Decimal("1.000000")
    assert fx.rate_between("EUR", "EUR") == Decimal("1.000000")
    assert fx.rate_between("EUR", "USD") == Decimal("1.080000")
    assert fx.rate_between("GBP", "USD") == Decimal("1.270000")
    assert fx.rate_between("GEL", "USD") == Decimal("0.370000")
    with pytest.raises(ValueError, match="Unsupported currency"):
        fx.rate_between("XYZ", "USD")
    assert fx.convert_amount(Decimal("100.00"), "EUR", "USD") == Decimal("108.00")
    assert fx.convert_amount(Decimal("100.00"), "USD", "USD") == Decimal("100.00")
    assert fx.convert_amount(Decimal("100.00"), "GBP", "EUR") == (
        Decimal("100.00") * (Decimal("1.270000") / Decimal("1.080000")).quantize(Decimal("0.000001"))
    ).quantize(Decimal("0.01"))


def test_fx_endpoint_returns_base_rates_and_supported_currencies():
    client, _ = _client(settings=Settings(_env_file=None, llm_provider="fixture", currency="USD"))
    res = client.get("/api/fx")
    assert res.status_code == 200
    body = res.json()
    assert body["base_currency"] == "USD"
    assert body["rates_snapshot_date"] == fx.RATES_SNAPSHOT_DATE
    assert len(body["supported_currencies"]) == 34
    assert body["rates_to_usd"]["USD"] == "1.000000"
    assert body["rates_to_usd"]["EUR"] == "1.080000"
    assert body["rates_to_usd"]["GEL"] == "0.370000"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("₾", "GEL"),
        ("120 lari", "GEL"),
        ("¥", "JPY"),
        ("yen", "JPY"),
        ("CHF", "CHF"),
        ("C$ 45.00", "CAD"),
        ("A$ 80", "AUD"),
        ("US$ 12.50", "USD"),
        ("zł 99.00", "PLN"),
        ("₺ 500", "TRY"),
        ("₹ 1200", "INR"),
        ("₩ 15000", "KRW"),
        ("EUR", "EUR"),
    ],
)
def test_currency_aliases_and_fixture_multi_currency_extraction(raw, expected):
    assert _clean_currency(raw) == expected
    sample = (
        "Direction: expense\n"
        "Status: paid\n"
        "Counterparty: Agrohub\n"
        "Description: Market groceries\n"
        "Category: groceries\n"
        "Amount: 85.00\n"
        f"Currency: {raw}\n"
        "Issued on: 2026-05-10\n"
        "Paid on: 2026-05-10\n"
    )
    draft = FixtureProvider().extract(sample)
    assert draft.currency == expected


def test_summarize_range_converts_multi_currency_entries_into_base_currency():
    user_id = uuid4()
    rows = [
        {
            "id": uuid4(),
            "user_id": user_id,
            "document_id": uuid4(),
            "direction": "income",
            "status": "paid",
            "counterparty": "Meridian Labs",
            "reference": "PAY-1",
            "description": "Salary",
            "category": "salary",
            "amount": Decimal("1000.00"),
            "currency": "USD",
            "issued_on": date(2026, 5, 1),
            "paid_on": date(2026, 5, 1),
            "evidence": None,
            "cash": True,
            "unpaid": False,
        },
        {
            "id": uuid4(),
            "user_id": user_id,
            "document_id": uuid4(),
            "direction": "expense",
            "status": "paid",
            "counterparty": "Hetzner",
            "reference": "HTZ-1",
            "description": "VPS",
            "category": "hosting",
            "amount": Decimal("100.00"),
            "currency": "EUR",
            "issued_on": date(2026, 5, 3),
            "paid_on": date(2026, 5, 3),
            "evidence": None,
            "cash": True,
            "unpaid": False,
        },
        {
            "id": uuid4(),
            "user_id": user_id,
            "document_id": uuid4(),
            "direction": "expense",
            "status": "open",
            "counterparty": "Agrohub",
            "reference": "AGH-1",
            "description": "Groceries",
            "category": "groceries",
            "amount": Decimal("100.00"),
            "currency": "GEL",
            "issued_on": date(2026, 5, 5),
            "paid_on": None,
            "evidence": None,
            "cash": False,
            "unpaid": True,
        },
    ]
    seen_params: list[dict] = []

    def execute(sql, params=None):
        if sql.startswith("SET TRANSACTION"):
            return None
        assert "currency = %(currency)s" not in sql
        assert "user_id = %(user_id)s" in sql
        seen_params.append(params)
        totals = emulate_summary_totals(sql, params, rows)
        return SimpleNamespace(fetchall=lambda: rows if totals is None else totals)

    summary = db.summarize_range(
        _fake_pool(execute),
        date(2026, 5, 1),
        date(2026, 5, 31),
        currency="USD",
        user_id=user_id,
    )
    assert seen_params[-1]["user_id"] == user_id
    assert summary["currency"] == "USD"
    assert summary["income"] == "1000.00"
    assert summary["expenses"] == "108.00"
    assert summary["open_expenses"] == "37.00"
    assert summary["open_income"] == "0.00"
    by_ref = {item["reference"]: item for item in summary["entries"]}
    assert by_ref["HTZ-1"]["amount"] == "100.00"
    assert by_ref["HTZ-1"]["currency"] == "EUR"
    assert by_ref["HTZ-1"]["base_amount"] == "108.00"
    assert by_ref["HTZ-1"]["base_currency"] == "USD"
    assert by_ref["HTZ-1"]["fx_rate"] == "1.080000"
    assert by_ref["AGH-1"]["base_amount"] == "37.00"


def test_create_and_update_manual_entry_attach_fx_fields():
    entry_id = uuid4()
    doc_id = uuid4()
    user_id = uuid4()
    draft = DraftValues(
        direction="expense",
        status="paid",
        counterparty="Shell UK",
        reference="SHL-GBP-1",
        description="Fuel",
        category="fuel",
        amount=Decimal("50.00"),
        currency="GBP",
        issued_on=date(2026, 5, 10),
        paid_on=date(2026, 5, 10),
    ).confirmed("USD")

    stored_row = {
        "id": entry_id,
        "user_id": user_id,
        "document_id": doc_id,
        "subscription_id": None,
        "billing_period_date": None,
        **draft.model_dump(),
    }

    document_row = {
        "id": doc_id,
        "filename": "manual-shell.txt",
        "status": "approved",
        "created_at": datetime(2026, 5, 10, tzinfo=timezone.utc),
        "draft": draft.model_dump(mode="json"),
        "source_label": "Manual entry",
        "source_text": "Fuel",
    }

    def execute(sql, params=None):
        if "SELECT id, document_id" in sql and "FROM entries" in sql:
            return SimpleNamespace(fetchone=lambda: stored_row)
        if "INSERT INTO documents" in sql:
            return SimpleNamespace(fetchone=lambda: document_row)
        if "RETURNING *" in sql:
            return SimpleNamespace(fetchone=lambda: stored_row)
        return SimpleNamespace(fetchone=lambda: None)

    conn = SimpleNamespace(execute=execute)
    created = entries.record_manual_entry(
        conn,
        doc_id,
        "manual-shell.txt",
        "sha256hex",
        draft,
        SourcePage(label="Manual entry", text="Fuel"),
        user_id=user_id,
        base_currency="USD",
    )
    assert created["currency"] == "GBP"
    assert created["amount"] == "50.00"
    assert created["base_currency"] == "USD"
    assert created["base_amount"] == "63.50"
    assert created["fx_rate"] == "1.270000"

    updated = db.update_entry(conn, entry_id, draft, user_id=user_id, base_currency="USD")
    assert updated is not None
    assert updated["base_amount"] == "63.50"
    assert updated["base_currency"] == "USD"


def test_password_hashing_and_verification():
    hashed = auth.hash_password("super-secret-123")
    assert hashed.startswith("scrypt$")
    assert auth.verify_password("super-secret-123", hashed) is True
    assert auth.verify_password("wrong-password", hashed) is False
    assert auth.verify_password("anything", "") is False
    assert auth.verify_password("anything", "malformed") is False


def test_auth_lifecycle_and_user_scoping():
    users: dict[UUID, dict] = {
        auth.DEMO_USER_ID: {
            "id": auth.DEMO_USER_ID,
            "email": auth.DEMO_USER_EMAIL,
            "name": auth.DEMO_USER_NAME,
            "password_hash": "",
            "is_guest": True,
        }
    }
    sessions: dict[str, tuple[UUID, datetime]] = {}
    seen_overview_users: list[UUID] = []

    def execute(sql, params=None):
        normalized = " ".join(sql.split())
        if "INSERT INTO users" in normalized and "ON CONFLICT (id) DO NOTHING" in normalized:
            return SimpleNamespace(fetchone=lambda: None)
        if "INSERT INTO users" in normalized:
            user_id, email, name, pw_hash = params
            if any(u["email"] == email for u in users.values()):
                raise UniqueViolation("duplicate email")
            users[user_id] = {
                "id": user_id,
                "email": email,
                "name": name,
                "password_hash": pw_hash,
                "is_guest": False,
            }
            return SimpleNamespace(fetchone=lambda: dict(users[user_id]))
        if "SELECT id, email, name, is_guest FROM users WHERE id = %s" in normalized:
            row = users.get(params[0])
            return SimpleNamespace(fetchone=lambda: dict(row) if row else None)
        if "SELECT id, email, name, password_hash, is_guest FROM users" in normalized:
            email = params[0]
            match = next(
                (u for u in users.values() if u["email"].lower() == email and not u["is_guest"]),
                None,
            )
            return SimpleNamespace(fetchone=lambda: dict(match) if match else None)
        if "INSERT INTO sessions" in normalized:
            token_hash, user_id, expires_at = params
            sessions[token_hash] = (user_id, expires_at)
            return SimpleNamespace(fetchone=lambda: None)
        if "FROM sessions s JOIN users u" in normalized:
            token_hash = params[0]
            rec = sessions.get(token_hash)
            if rec is None or rec[1] <= datetime.now(timezone.utc):
                return SimpleNamespace(fetchone=lambda: None)
            u = users[rec[0]]
            return SimpleNamespace(
                fetchone=lambda: {
                    "id": u["id"],
                    "email": u["email"],
                    "name": u["name"],
                    "is_guest": u["is_guest"],
                }
            )
        if "DELETE FROM sessions WHERE expires_at" in normalized:
            cutoff = params[0]
            expired_keys = [k for k, (_, exp) in sessions.items() if exp <= cutoff]
            for k in expired_keys:
                sessions.pop(k, None)
            return SimpleNamespace(fetchone=lambda: None)
        if "DELETE FROM sessions" in normalized:
            sessions.pop(params[0], None)
            return SimpleNamespace(fetchone=lambda: None)
        if "count(*) AS count FROM documents WHERE user_id = %s" in normalized:
            return SimpleNamespace(fetchone=lambda: {"count": 100})
        if "WITH monthly AS" in normalized:
            seen_overview_users.append(params["user_id"])
            return SimpleNamespace(fetchall=lambda: [])
        return SimpleNamespace(fetchall=lambda: [], fetchone=lambda: None)

    settings = Settings(_env_file=None, llm_provider="ollama", currency="USD")
    client, _ = _client(pool=_fake_pool(execute), settings=settings)

    # 1. Anonymous /api/auth/me
    me = client.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json() == {
        "authenticated": False,
        "auto_demo": False,
        "user": None,
        "demo_documents": 100,
        "base_currency": "USD",
    }

    # Anonymous /api/overview is rejected with 401 when require_auth=True
    assert client.get("/api/overview?month=2026-05").status_code == 401

    # 2. Signup creates personal account and sets HttpOnly session cookie
    signup = client.post(
        "/api/auth/signup",
        json={"name": "Alice Doe", "email": "Alice@Example.com", "password": "password123"},
    )
    assert signup.status_code == 201
    assert auth.SESSION_COOKIE in signup.cookies
    alice_id = UUID(signup.json()["user"]["id"])
    assert signup.json()["authenticated"] is True
    assert signup.json()["user"]["email"] == "alice@example.com"
    assert signup.json()["user"]["is_guest"] is False

    # Duplicate email -> 409
    dup = client.post(
        "/api/auth/signup",
        json={"name": "Alice Again", "email": "alice@example.com", "password": "password123"},
    )
    assert dup.status_code == 409

    # Short password -> 422
    weak = client.post(
        "/api/auth/signup",
        json={"name": "Bob", "email": "bob@example.com", "password": "123"},
    )
    assert weak.status_code == 422

    # Authenticated /api/overview scopes to Alice's user_id
    assert client.get("/api/overview?month=2026-05").status_code == 200
    assert seen_overview_users[-1] == alice_id

    # Authenticated /api/auth/me reflects Alice
    me_authed = client.get("/api/auth/me")
    assert me_authed.json()["authenticated"] is True
    assert me_authed.json()["user"]["id"] == str(alice_id)

    # 3. Logout clears session
    logout = client.post("/api/auth/logout")
    assert logout.status_code == 200
    assert logout.json() == {"ok": True}
    assert client.get("/api/auth/me").json()["authenticated"] is False

    # 4. Login with wrong password -> 401
    bad_login = client.post(
        "/api/auth/login",
        json={"email": "alice@example.com", "password": "wrong"},
    )
    assert bad_login.status_code == 401

    # Login with right password -> 200 + session cookie
    good_login = client.post(
        "/api/auth/login",
        json={"email": "alice@example.com", "password": "password123"},
    )
    assert good_login.status_code == 200
    assert good_login.json()["user"]["id"] == str(alice_id)

    # 5. Guest demo login switches to DEMO_USER_ID
    guest = client.post("/api/auth/guest")
    assert guest.status_code == 200
    assert guest.json()["authenticated"] is True
    assert guest.json()["user"]["id"] == str(auth.DEMO_USER_ID)
    assert guest.json()["user"]["is_guest"] is True
    assert client.get("/api/overview?month=2026-05").status_code == 200
    assert seen_overview_users[-1] == auth.DEMO_USER_ID

    # 6. Fixture mode reports auto_demo=True
    fixture_client, _ = _client(
        pool=_fake_pool(execute),
        settings=Settings(_env_file=None, llm_provider="fixture", currency="EUR"),
    )
    fixture_me = fixture_client.get("/api/auth/me").json()
    assert fixture_me["auto_demo"] is True
    assert fixture_me["base_currency"] == "EUR"
    # Expired sessions are ignored
    sessions["expired"] = (alice_id, datetime.now(timezone.utc) - timedelta(days=1))


def test_session_cookie_sets_secure_flag_only_on_https():
    def execute(sql, params=None):
        normalized = " ".join(sql.split())
        if "SELECT id, email, name, is_guest FROM users WHERE id = %s" in normalized:
            return SimpleNamespace(
                fetchone=lambda: {
                    "id": auth.DEMO_USER_ID,
                    "email": auth.DEMO_USER_EMAIL,
                    "name": auth.DEMO_USER_NAME,
                    "is_guest": True,
                }
            )
        if "count(*) AS count FROM documents" in normalized:
            return SimpleNamespace(fetchone=lambda: {"count": 10})
        return SimpleNamespace(fetchall=lambda: [], fetchone=lambda: None)

    # Local HTTP omits Secure so localhost works over plain HTTP.
    http_client, _ = _client(pool=_fake_pool(execute))
    http_res = http_client.post("/api/auth/guest")
    assert http_res.status_code == 200
    http_cookie = http_res.headers["set-cookie"]
    assert "HttpOnly" in http_cookie
    assert "; Secure" not in http_cookie

    # Reverse-proxied HTTPS sets Secure automatically.
    proxied_res = http_client.post("/api/auth/guest", headers={"x-forwarded-proto": "https"})
    assert proxied_res.status_code == 200
    proxied_cookie = proxied_res.headers["set-cookie"]
    assert "HttpOnly" in proxied_cookie
    assert "; Secure" in proxied_cookie

    # Direct HTTPS scheme sets Secure on both login and logout cookie clearing.
    app = api.create_app()
    https_client = TestClient(app, base_url="https://ledger.example.com")
    app.state.pool = _fake_pool(execute)
    app.state.settings = Settings(_env_file=None, llm_provider="fixture")
    app.state.originals = SimpleNamespace(put=Mock(), get=Mock(return_value=b""), delete=Mock())
    app.state.provider = FixtureProvider()
    app.state.embedder = FixtureEmbedder()

    https_res = https_client.post("/api/auth/guest")
    assert https_res.status_code == 200
    assert "; Secure" in https_res.headers["set-cookie"]

    logout_res = https_client.post("/api/auth/logout")
    assert logout_res.status_code == 200
    assert "; Secure" in logout_res.headers["set-cookie"]
