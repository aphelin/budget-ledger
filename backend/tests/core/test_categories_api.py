from contextlib import nullcontext
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb
from pydantic import ValidationError

from ledger import api, auth, db
from ledger.config import Settings
from ledger.providers import FixtureEmbedder, FixtureProvider
from ledger.schemas import (
    CategoryMainItem,
    CategorySubItem,
    CategoryTaxonomyResponse,
    CategoryTaxonomyUpdateRequest,
)


def _fake_pool(handler):
    conn = SimpleNamespace(execute=handler, transaction=nullcontext)
    return SimpleNamespace(connection=lambda: nullcontext(conn))


def _client_with_state(pool=None, settings=None):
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


def _make_memory_db():
    """In-memory fake DB supporting users, sessions, and user_categories."""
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
    categories: dict[UUID, list[dict]] = {}
    locks: list[str] = []

    def execute(sql, params=None):
        normalized = " ".join(sql.split())
        if "pg_advisory_xact_lock" in normalized:
            locks.append(params[0])
            return SimpleNamespace(fetchone=lambda: None, fetchall=lambda: [])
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
            return SimpleNamespace(fetchone=lambda: {"count": 0})
        if "SELECT taxonomy FROM user_categories WHERE user_id = %s" in normalized:
            user_id = params[0]
            if user_id not in categories:
                return SimpleNamespace(fetchone=lambda: None)
            return SimpleNamespace(fetchone=lambda: {"taxonomy": categories[user_id]})
        if "INSERT INTO user_categories" in normalized:
            user_id, taxonomy_param = params
            raw_obj = taxonomy_param.obj if isinstance(taxonomy_param, Jsonb) else taxonomy_param
            categories[user_id] = raw_obj
            return SimpleNamespace(fetchone=lambda: None)
        if "DELETE FROM user_categories WHERE user_id = %s" in normalized:
            categories.pop(params[0], None)
            return SimpleNamespace(fetchone=lambda: None)
        return SimpleNamespace(fetchall=lambda: [], fetchone=lambda: None)

    return execute, categories, locks


def test_schema_sql_defines_user_categories_table():
    schema_sql = (Path(db.__file__).parent / "migrations" / "0001_initial.sql").read_text()
    assert "CREATE TABLE user_categories" in schema_sql
    assert "user_id uuid PRIMARY KEY REFERENCES users (id) ON DELETE CASCADE" in schema_sql
    assert "taxonomy jsonb NOT NULL" in schema_sql
    assert "updated_at timestamptz NOT NULL DEFAULT now()" in schema_sql


def test_category_schemas_validate_trim_and_normalize():
    payload = CategoryTaxonomyUpdateRequest.model_validate(
        {
            "categories": [
                {
                    "id": "  Food_And_Drink  ",
                    "label": "  Food & Drink  ",
                    "group": "expense",
                    "tone": "  cat-tone-emerald  ",
                    "icon": "  groceries  ",
                    "subcategories": [
                        {"id": "  SuperMarket ", "label": "  Supermarket  "},
                        {"id": "COFFEE-SHOPS", "label": "Coffee Shops"},
                    ],
                },
                {
                    "id": "Salary",
                    "label": "Salary",
                    "group": "income",
                    "tone": "cat-tone-soft-mint",
                    "icon": "income",
                },
            ]
        }
    )
    assert len(payload.categories) == 2
    first = payload.categories[0]
    assert first.id == "food_and_drink"
    assert first.label == "Food & Drink"
    assert first.tone == "cat-tone-emerald"
    assert first.icon == "groceries"
    assert [(s.id, s.label) for s in first.subcategories] == [
        ("supermarket", "Supermarket"),
        ("coffee-shops", "Coffee Shops"),
    ]
    assert payload.categories[1].id == "salary"
    assert payload.categories[1].subcategories == []

    response = CategoryTaxonomyResponse(categories=payload.categories, is_custom=True)
    assert response.is_custom is True
    assert len(response.categories) == 2


@pytest.mark.parametrize(
    "bad_tone",
    [
        "",
        "   ",
        "emerald",
        "cat-tone-",
        "cat-tone-EMERALD",
        "cat-tone-123",
        "cat-tone-emerald_1",
        "bg-emerald-500",
    ],
)
def test_category_main_item_rejects_invalid_tone(bad_tone):
    with pytest.raises(ValidationError):
        CategoryMainItem(
            id="groceries",
            label="Groceries",
            group="expense",
            tone=bad_tone,
            icon="groceries",
        )


def test_category_schemas_reject_invalid_payloads():
    # Empty categories list
    with pytest.raises(ValidationError):
        CategoryTaxonomyUpdateRequest(categories=[])

    # Too many main categories (> 32)
    too_many = [
        CategoryMainItem(
            id=f"cat-{idx}",
            label=f"Category {idx}",
            group="expense",
            tone="cat-tone-slate",
            icon="default",
        )
        for idx in range(33)
    ]
    with pytest.raises(ValidationError):
        CategoryTaxonomyUpdateRequest(categories=too_many)

    # Too many subcategories (> 32)
    too_many_subs = [CategorySubItem(id=f"sub-{idx}", label=f"Sub {idx}") for idx in range(33)]
    with pytest.raises(ValidationError):
        CategoryMainItem(
            id="food",
            label="Food",
            group="expense",
            tone="cat-tone-emerald",
            icon="groceries",
            subcategories=too_many_subs,
        )

    # Blank / whitespace-only ID, label, and icon
    with pytest.raises(ValidationError):
        CategorySubItem(id="   ", label="Valid")
    with pytest.raises(ValidationError):
        CategorySubItem(id="valid", label="   ")
    with pytest.raises(ValidationError):
        CategoryMainItem(
            id="   ",
            label="Valid",
            group="expense",
            tone="cat-tone-emerald",
            icon="groceries",
        )
    with pytest.raises(ValidationError):
        CategoryMainItem(
            id="food",
            label="Food",
            group="expense",
            tone="cat-tone-emerald",
            icon="   ",
        )

    # Invalid group
    with pytest.raises(ValidationError):
        CategoryMainItem(
            id="transfer",
            label="Transfer",
            group="transfer",  # type: ignore[arg-type]
            tone="cat-tone-slate",
            icon="default",
        )

    # Extra fields forbidden
    with pytest.raises(ValidationError):
        CategorySubItem(id="coffee", label="Coffee", extra_field="nope")  # type: ignore[call-arg]
    with pytest.raises(ValidationError):
        CategoryMainItem(
            id="dining",
            label="Dining",
            group="expense",
            tone="cat-tone-amber",
            icon="dining",
            color="#fff",  # type: ignore[call-arg]
        )
    with pytest.raises(ValidationError):
        CategoryTaxonomyUpdateRequest(
            categories=[
                CategoryMainItem(
                    id="dining",
                    label="Dining",
                    group="expense",
                    tone="cat-tone-amber",
                    icon="dining",
                )
            ],
            unknown=True,  # type: ignore[call-arg]
        )


def test_db_categories_deduplicates_preserving_order_locks_and_upserts():
    executed: list[tuple[str, tuple | None]] = []

    def execute(sql, params=None):
        executed.append((sql, params))
        return SimpleNamespace(fetchall=lambda: [], fetchone=lambda: None)

    conn = SimpleNamespace(execute=execute)
    items = [
        CategoryMainItem(
            id="Transport",
            label="Transport Old",
            group="expense",
            tone="cat-tone-sky",
            icon="transport",
            subcategories=[
                CategorySubItem(id="Metro", label="Metro Old"),
                CategorySubItem(id="Taxi", label="Taxi"),
                CategorySubItem(id="metro", label="Metro New"),
            ],
        ),
        CategoryMainItem(
            id="groceries",
            label="Groceries",
            group="expense",
            tone="cat-tone-emerald",
            icon="groceries",
            subcategories=[CategorySubItem(id="taxi", label="Delivery Tip")],
        ),
        CategoryMainItem(
            id="transport",
            label="Transit & Mobility",
            group="expense",
            tone="cat-tone-cobalt",
            icon="transport",
            subcategories=[
                CategorySubItem(id="Rail", label="Rail"),
                CategorySubItem(id="Bus", label="Bus"),
                CategorySubItem(id="rail", label="Commuter Rail"),
            ],
        ),
    ]

    saved = db.save_user_categories(conn, items, user_id=auth.DEMO_USER_ID)
    # Preserves first-seen order: transport before groceries (NOT alphabetical)
    assert [c["id"] for c in saved] == ["transport", "groceries"]
    assert saved[0]["label"] == "Transit & Mobility"
    assert saved[0]["tone"] == "cat-tone-cobalt"
    # Subcategories deduplicated within each main category, preserving order
    assert saved[0]["subcategories"] == [
        {"id": "rail", "label": "Commuter Rail"},
        {"id": "bus", "label": "Bus"},
    ]
    assert saved[1]["subcategories"] == [{"id": "taxi", "label": "Delivery Tip"}]

    assert any(
        "pg_advisory_xact_lock" in sql and params == (f"ledger:categories:{auth.DEMO_USER_ID}",)
        for sql, params in executed
    )
    upsert_calls = [
        (sql, params)
        for sql, params in executed
        if "INSERT INTO user_categories" in sql and "ON CONFLICT (user_id) DO UPDATE" in sql
    ]
    assert len(upsert_calls) == 1
    upsert_user_id, upsert_payload = upsert_calls[0][1]
    assert upsert_user_id == auth.DEMO_USER_ID
    assert isinstance(upsert_payload, Jsonb)
    assert upsert_payload.obj == saved

    # Empty list rejected defensively at DB layer
    with pytest.raises(ValueError, match="Provide at least one category"):
        db.save_user_categories(conn, [], user_id=auth.DEMO_USER_ID)


def test_db_get_and_delete_user_categories():
    execute, store, locks = _make_memory_db()
    conn = SimpleNamespace(execute=execute)

    # Empty initially
    assert db.get_user_categories(conn, user_id=auth.DEMO_USER_ID) == ([], False)

    # Empty stored array treated safely as non-custom fallback
    store[auth.DEMO_USER_ID] = []
    assert db.get_user_categories(conn, user_id=auth.DEMO_USER_ID) == ([], False)

    # Stored row validates and returns is_custom=True
    store[auth.DEMO_USER_ID] = [
        {
            "id": "  Dining  ",
            "label": "  Dining  ",
            "group": "expense",
            "tone": "cat-tone-apricot",
            "icon": "dining",
            "subcategories": [{"id": "Coffee", "label": "Coffee"}],
        }
    ]
    items, is_custom = db.get_user_categories(conn, user_id=auth.DEMO_USER_ID)
    assert is_custom is True
    assert items == [
        {
            "id": "dining",
            "label": "Dining",
            "group": "expense",
            "tone": "cat-tone-apricot",
            "icon": "dining",
            "subcategories": [{"id": "coffee", "label": "Coffee"}],
        }
    ]

    # Delete removes row and locks user key
    db.delete_user_categories(conn, user_id=auth.DEMO_USER_ID)
    assert f"ledger:categories:{auth.DEMO_USER_ID}" in locks
    assert db.get_user_categories(conn, user_id=auth.DEMO_USER_ID) == ([], False)


def test_categories_api_crud_and_validation():
    execute, _, _ = _make_memory_db()
    client, _ = _client_with_state(pool=_fake_pool(execute))

    # 1. GET initially returns empty list and is_custom=False
    initial = client.get("/api/categories")
    assert initial.status_code == 200
    assert initial.json() == {"categories": [], "is_custom": False}

    # 2. PUT persists custom main + sub categories and returns is_custom=True
    put_payload = {
        "categories": [
            {
                "id": "  Living ",
                "label": "  Living Expenses ",
                "group": "expense",
                "tone": "cat-tone-emerald",
                "icon": "housing",
                "subcategories": [
                    {"id": "Rent", "label": "Rent"},
                    {"id": "  Utilities  ", "label": "Utilities"},
                    {"id": "rent", "label": "Apartment Rent"},
                ],
            },
            {
                "id": "Consulting",
                "label": "Consulting Income",
                "group": "income",
                "tone": "cat-tone-mint",
                "icon": "income",
                "subcategories": [{"id": "Retainer", "label": "Monthly Retainer"}],
            },
        ]
    }
    saved = client.put("/api/categories", json=put_payload)
    assert saved.status_code == 200
    expected = {
        "categories": [
            {
                "id": "living",
                "label": "Living Expenses",
                "group": "expense",
                "tone": "cat-tone-emerald",
                "icon": "housing",
                "subcategories": [
                    {"id": "rent", "label": "Apartment Rent"},
                    {"id": "utilities", "label": "Utilities"},
                ],
            },
            {
                "id": "consulting",
                "label": "Consulting Income",
                "group": "income",
                "tone": "cat-tone-mint",
                "icon": "income",
                "subcategories": [{"id": "retainer", "label": "Monthly Retainer"}],
            },
        ],
        "is_custom": True,
    }
    assert saved.json() == expected

    # 3. GET returns persisted custom taxonomy
    fetched = client.get("/api/categories")
    assert fetched.status_code == 200
    assert fetched.json() == expected

    # 4. PUT replaces taxonomy cleanly
    replaced = client.put(
        "/api/categories",
        json={
            "categories": [
                {
                    "id": "travel",
                    "label": "Travel",
                    "group": "expense",
                    "tone": "cat-tone-cyan",
                    "icon": "travel",
                }
            ]
        },
    )
    assert replaced.status_code == 200
    assert replaced.json() == {
        "categories": [
            {
                "id": "travel",
                "label": "Travel",
                "group": "expense",
                "tone": "cat-tone-cyan",
                "icon": "travel",
                "subcategories": [],
            }
        ],
        "is_custom": True,
    }
    assert client.get("/api/categories").json() == replaced.json()

    # 5. DELETE resets back to default (empty, is_custom=False)
    deleted = client.delete("/api/categories")
    assert deleted.status_code == 200
    assert deleted.json() == {"categories": [], "is_custom": False}
    assert client.get("/api/categories").json() == {"categories": [], "is_custom": False}

    # Repeating DELETE is idempotent
    deleted_again = client.delete("/api/categories")
    assert deleted_again.status_code == 200
    assert deleted_again.json() == {"categories": [], "is_custom": False}

    # 6. Validation errors return 422
    assert client.put("/api/categories", json={"categories": []}).status_code == 422
    assert (
        client.put(
            "/api/categories",
            json={
                "categories": [
                    {
                        "id": "food",
                        "label": "Food",
                        "group": "expense",
                        "tone": "invalid-tone",
                        "icon": "groceries",
                    }
                ]
            },
        ).status_code
        == 422
    )
    assert (
        client.put(
            "/api/categories",
            json={
                "categories": [
                    {
                        "id": "food",
                        "label": "   ",
                        "group": "expense",
                        "tone": "cat-tone-emerald",
                        "icon": "groceries",
                    }
                ]
            },
        ).status_code
        == 422
    )

    # 7. Cross-site writes rejected by middleware
    assert (
        client.put(
            "/api/categories",
            json=put_payload,
            headers={"sec-fetch-site": "cross-site"},
        ).status_code
        == 403
    )
    assert (
        client.delete("/api/categories", headers={"sec-fetch-site": "cross-site"}).status_code
        == 403
    )


def test_categories_api_isolates_guest_demo_and_personal_users():
    execute, _, _ = _make_memory_db()
    settings = Settings(_env_file=None, llm_provider="ollama", currency="USD")
    pool = _fake_pool(execute)
    client, _ = _client_with_state(pool=pool, settings=settings)

    demo_cat = {
        "categories": [
            {
                "id": "demo-ops",
                "label": "Demo Ops",
                "group": "expense",
                "tone": "cat-tone-slate",
                "icon": "operations",
                "subcategories": [{"id": "tools", "label": "Tools"}],
            }
        ]
    }
    alice_cat = {
        "categories": [
            {
                "id": "alice-home",
                "label": "Alice Home",
                "group": "expense",
                "tone": "cat-tone-rose",
                "icon": "housing",
                "subcategories": [{"id": "mortgage", "label": "Mortgage"}],
            }
        ]
    }
    bob_cat = {
        "categories": [
            {
                "id": "bob-studio",
                "label": "Bob Studio",
                "group": "income",
                "tone": "cat-tone-forest",
                "icon": "income",
                "subcategories": [],
            }
        ]
    }

    # Guest demo saves categories
    assert client.post("/api/auth/guest").status_code == 200
    assert client.put("/api/categories", json=demo_cat).status_code == 200
    assert client.get("/api/categories").json()["categories"][0]["id"] == "demo-ops"

    # Alice signs up -> starts clean (isolated from Guest Demo)
    assert (
        client.post(
            "/api/auth/signup",
            json={"name": "Alice", "email": "alice@example.com", "password": "password123"},
        ).status_code
        == 201
    )
    assert client.get("/api/categories").json() == {"categories": [], "is_custom": False}
    assert client.put("/api/categories", json=alice_cat).status_code == 200
    assert client.get("/api/categories").json()["categories"][0]["id"] == "alice-home"

    # Bob signs up -> isolated from both Demo and Alice
    assert (
        client.post(
            "/api/auth/signup",
            json={"name": "Bob", "email": "bob@example.com", "password": "password123"},
        ).status_code
        == 201
    )
    assert client.get("/api/categories").json() == {"categories": [], "is_custom": False}
    assert client.put("/api/categories", json=bob_cat).status_code == 200
    assert client.get("/api/categories").json()["categories"][0]["id"] == "bob-studio"

    # Switch back to Alice -> sees Alice's categories; DELETE resets only Alice
    assert (
        client.post(
            "/api/auth/login",
            json={"email": "alice@example.com", "password": "password123"},
        ).status_code
        == 200
    )
    assert client.get("/api/categories").json()["categories"][0]["id"] == "alice-home"
    assert client.delete("/api/categories").json() == {"categories": [], "is_custom": False}
    assert client.get("/api/categories").json() == {"categories": [], "is_custom": False}

    # Bob's categories remain untouched
    assert (
        client.post(
            "/api/auth/login",
            json={"email": "bob@example.com", "password": "password123"},
        ).status_code
        == 200
    )
    bob_res = client.get("/api/categories").json()
    assert bob_res["is_custom"] is True
    assert bob_res["categories"][0]["id"] == "bob-studio"

    # Guest demo's categories remain untouched
    assert client.post("/api/auth/guest").status_code == 200
    demo_res = client.get("/api/categories").json()
    assert demo_res["is_custom"] is True
    assert demo_res["categories"][0]["id"] == "demo-ops"
