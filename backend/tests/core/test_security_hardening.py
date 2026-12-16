import hashlib
import io
import struct
import threading
from contextlib import nullcontext
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import Mock
from uuid import UUID, uuid4
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from botocore.response import StreamingBody
from botocore.stub import Stubber
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver
from psycopg.errors import UniqueViolation

from ledger import api, auth, db, documents, fx, mcp_server, subscriptions
from ledger.approval import ApprovalFlow
from ledger.config import Settings
from ledger.providers import CerebrasProvider, FixtureEmbedder, FixtureProvider
from ledger.schemas import DraftValues, SignupRequest, SubscriptionCreate
from ledger.services import entries as entry_service
from ledger.storage import Originals


def _fake_pool(handler):
    conn = SimpleNamespace(execute=handler, transaction=nullcontext)
    return SimpleNamespace(connection=lambda: nullcontext(conn))


def _make_auth_store():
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
    deleted_tokens: list[str] = []
    pruned_calls: list[datetime] = []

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
            pruned_calls.append(cutoff)
            expired = [k for k, (_, exp) in sessions.items() if exp <= cutoff]
            for k in expired:
                sessions.pop(k, None)
            return SimpleNamespace(fetchone=lambda: None)
        if "DELETE FROM sessions WHERE token_hash = %s" in normalized:
            deleted_tokens.append(params[0])
            sessions.pop(params[0], None)
            return SimpleNamespace(fetchone=lambda: None)
        if "count(*) AS count FROM documents WHERE user_id = %s" in normalized:
            return SimpleNamespace(fetchone=lambda: {"count": 5})
        return SimpleNamespace(fetchall=lambda: [], fetchone=lambda: None)

    return execute, users, sessions, deleted_tokens, pruned_calls


def _build_client(settings: Settings, pool=None, originals=None, provider=None):
    app = api.create_app(settings)
    client = TestClient(app)
    app.state.settings = settings
    app.state.pool = pool or _fake_pool(
        lambda sql, params=None: SimpleNamespace(fetchall=lambda: [], fetchone=lambda: None)
    )
    app.state.originals = originals or SimpleNamespace(
        put=Mock(), get=Mock(return_value=b""), delete=Mock()
    )
    app.state.provider = provider or FixtureProvider()
    app.state.embedder = FixtureEmbedder()
    app.state.approval = ApprovalFlow(InMemorySaver())
    return client, app


def test_settings_security_defaults_and_fixture_mode_overrides():
    default_settings = Settings(_env_file=None)
    assert default_settings.llm_provider == "ollama"
    assert default_settings.require_auth is True
    assert default_settings.rate_limit_enabled is True
    assert default_settings.expose_openapi is False
    assert default_settings.allow_signup is True
    assert default_settings.cookie_secure is None
    assert default_settings.allowed_origins == ""

    fixture_settings = Settings(_env_file=None, llm_provider="fixture")
    assert fixture_settings.require_auth is False
    assert fixture_settings.rate_limit_enabled is False

    explicit_fixture = Settings(
        _env_file=None, llm_provider="fixture", require_auth=True, rate_limit_enabled=True
    )
    assert explicit_fixture.require_auth is True
    assert explicit_fixture.rate_limit_enabled is True


def test_require_auth_blocks_unauthenticated_endpoints_and_hides_meta_private_counts():
    execute, _, _, _, _ = _make_auth_store()
    settings = Settings(_env_file=None, llm_provider="ollama", require_auth=True)
    provider = CerebrasProvider("csk-test", "qwen-3.8-27b", max_tokens=1_500_000)
    provider._tokens_used = 9_999
    client, _ = _build_client(settings, pool=_fake_pool(execute), provider=provider)

    # User-scoped endpoints reject unauthenticated requests with 401.
    assert client.get("/api/overview?month=2026-05").status_code == 401
    assert client.get("/api/documents").status_code == 401
    assert client.get("/api/budgets").status_code == 401
    assert client.get("/api/categories").status_code == 401
    assert client.get("/api/subscriptions").status_code == 401
    assert (
        client.post("/api/ask", json={"question": "How much did I spend?", "month": "2026-05"})
        .status_code
        == 401
    )

    # Public endpoints stay accessible without 401.
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/fx").status_code == 200
    me = client.get("/api/auth/me")
    assert me.status_code == 200
    assert me.json()["authenticated"] is False

    meta = client.get("/api/meta")
    assert meta.status_code == 200
    assert meta.json()["recorded_months"] == []
    assert meta.json()["total_entries"] == 0
    assert meta.json()["total_documents"] == 0
    assert meta.json()["cerebras_tokens_used"] is None
    assert meta.json()["cerebras_token_limit"] is None

    # Guest demo issues a signed session cookie that unlocks authenticated access.
    guest = client.post("/api/auth/guest")
    assert guest.status_code == 200
    assert auth.SESSION_COOKIE in guest.cookies
    assert client.get("/api/overview?month=2026-05").status_code == 200


def test_expired_or_invalid_session_cookie_never_falls_back_to_demo_even_when_require_auth_false():
    execute, _, sessions, _, _ = _make_auth_store()
    expired_raw = "expired-session-token"
    sessions[auth.hash_session_token(expired_raw)] = (
        uuid4(),
        datetime.now(timezone.utc) - timedelta(hours=1),
    )
    settings = Settings(_env_file=None, llm_provider="fixture", require_auth=False)
    client, _ = _build_client(settings, pool=_fake_pool(execute))

    # Without a cookie and require_auth=False, fixture mode can access demo workspace.
    assert client.get("/api/overview?month=2026-05").status_code == 200

    # With an expired cookie, MUST return 401 (zero silent fallback to DEMO_USER_ID).
    client.cookies.set(auth.SESSION_COOKIE, expired_raw)
    assert client.get("/api/overview?month=2026-05").status_code == 401
    assert client.get("/api/documents").status_code == 401
    assert client.get("/api/meta").status_code == 401

    # With a forged/unknown cookie, MUST also return 401.
    client.cookies.set(auth.SESSION_COOKIE, "completely-invalid-token")
    assert client.get("/api/overview?month=2026-05").status_code == 401


def test_scrypt_n_upgraded_and_legacy_16384_hash_verified():
    new_hash = auth.hash_password("strong-pass-99")
    assert new_hash.startswith(f"scrypt${auth.SCRYPT_N}$8$1$")
    assert auth.SCRYPT_N == 2**17
    assert auth.verify_password("strong-pass-99", new_hash) is True

    # Legacy N=16384 hash remains verifiable for existing accounts.
    salt = b"0123456789abcdef"
    derived = hashlib.scrypt(b"legacy-pass-42", salt=salt, n=16384, r=8, p=1, dklen=32)
    legacy_hash = f"scrypt$16384$8$1${salt.hex()}${derived.hex()}"
    assert auth.verify_password("legacy-pass-42", legacy_hash) is True
    assert auth.verify_password("wrong-pass", legacy_hash) is False


def test_authenticate_user_runs_dummy_scrypt_on_unknown_email(monkeypatch):
    calls: list[tuple[str, str]] = []
    real_verify = auth.verify_password

    def spy_verify(password: str, stored_hash: str) -> bool:
        calls.append((password, stored_hash))
        return real_verify(password, stored_hash)

    monkeypatch.setattr(auth, "verify_password", spy_verify)
    conn = SimpleNamespace(execute=lambda _sql, _params=None: SimpleNamespace(fetchone=lambda: None))
    result = auth.authenticate_user(
        _fake_pool(conn.execute), email="missing@example.com", password="any-password"
    )
    assert result is None
    assert len(calls) == 1
    assert calls[0][0] == "any-password"
    assert calls[0][1].startswith(f"scrypt${auth.SCRYPT_N}$")


@pytest.mark.parametrize("bad_password", ["        ", "\t\n   \t\n ", "  12345 ", "1234567"])
def test_signup_rejects_blank_or_short_passwords(bad_password):
    with pytest.raises(ValueError):
        SignupRequest(name="Alice", email="alice@example.com", password=bad_password)


def test_cookie_secure_override_session_rotation_pruning_allow_signup_and_openapi():
    execute, _, sessions, deleted_tokens, pruned_calls = _make_auth_store()
    expired_hash = auth.hash_session_token("old-expired")
    sessions[expired_hash] = (auth.DEMO_USER_ID, datetime.now(timezone.utc) - timedelta(days=2))

    # OpenAPI disabled by default
    closed_settings = Settings(
        _env_file=None,
        llm_provider="ollama",
        cookie_secure=True,
        allow_signup=False,
        expose_openapi=False,
        rate_limit_enabled=False,
    )
    client, _ = _build_client(closed_settings, pool=_fake_pool(execute))
    assert client.get("/docs").status_code == 404
    assert client.get("/redoc").status_code == 404
    assert client.get("/openapi.json").status_code == 404

    # Signup disabled -> 403
    blocked = client.post(
        "/api/auth/signup",
        json={"name": "Alice", "email": "alice@example.com", "password": "password123"},
    )
    assert blocked.status_code == 403

    # Explicit cookie_secure=True sets Secure even over plain HTTP, prunes expired sessions,
    # and rotates prior session token on re-login.
    first_guest = client.post("/api/auth/guest")
    assert first_guest.status_code == 200
    assert "; Secure" in first_guest.headers["set-cookie"]
    assert expired_hash not in sessions
    assert len(pruned_calls) == 1
    first_token = first_guest.cookies[auth.SESSION_COOKIE]

    # Send prior session cookie explicitly on re-login (HTTP client omits Secure cookies on http://).
    second_guest = client.post(
        "/api/auth/guest", headers={"cookie": f"{auth.SESSION_COOKIE}={first_token}"}
    )
    assert second_guest.status_code == 200
    assert auth.hash_session_token(first_token) in deleted_tokens

    # Explicit expose_openapi=True enables /openapi.json, and cookie_secure=False omits Secure.
    open_settings = Settings(
        _env_file=None,
        llm_provider="fixture",
        cookie_secure=False,
        expose_openapi=True,
    )
    open_app = api.create_app(open_settings)
    https_client = TestClient(open_app, base_url="https://ledger.example.com")
    open_app.state.settings = open_settings
    open_app.state.pool = _fake_pool(execute)
    assert https_client.get("/openapi.json").status_code == 200
    res = https_client.post("/api/auth/guest")
    assert res.status_code == 200
    assert "; Secure" not in res.headers["set-cookie"]


def test_rate_limiting_returns_429_with_retry_after():
    execute, _, _, _, _ = _make_auth_store()
    settings = Settings(
        _env_file=None, llm_provider="ollama", require_auth=True, rate_limit_enabled=True
    )
    client, _ = _build_client(settings, pool=_fake_pool(execute))

    for attempt in range(20):
        res = client.post(
            "/api/auth/login",
            json={"email": f"nobody{attempt}@example.com", "password": "password123"},
        )
        assert res.status_code == 401

    throttled = client.post(
        "/api/auth/login",
        json={"email": "nobody20@example.com", "password": "password123"},
    )
    assert throttled.status_code == 429
    assert int(throttled.headers["retry-after"]) >= 1


def test_heavy_work_concurrency_semaphore_returns_503_when_saturated():
    settings = Settings(_env_file=None, llm_provider="fixture")
    client, app = _build_client(settings)
    app.state.heavy_semaphore = threading.Semaphore(0)
    app.state.heavy_semaphore_timeout = 0.01

    res = client.post(
        "/api/ask",
        json={"question": "How much did I spend?", "month": "2026-05"},
    )
    assert res.status_code == 503


def test_csrf_rejects_same_site_cross_site_and_disallowed_origins():
    execute, _, _, _, _ = _make_auth_store()
    settings = Settings(
        _env_file=None,
        llm_provider="fixture",
        allowed_origins="https://ledger.example.com",
    )
    client, _ = _build_client(settings, pool=_fake_pool(execute))

    assert client.post("/api/auth/guest", headers={"sec-fetch-site": "cross-site"}).status_code == 403
    assert client.post("/api/auth/guest", headers={"sec-fetch-site": "same-site"}).status_code == 403
    assert (
        client.post("/api/auth/guest", headers={"origin": "https://evil.example.com"}).status_code
        == 403
    )
    assert (
        client.post(
            "/api/auth/guest",
            headers={
                "sec-fetch-site": "same-origin",
                "origin": "https://ledger.example.com",
            },
        ).status_code
        == 200
    )

    # Without explicit allowed_origins, mismatched host Origin is rejected.
    default_client, _ = _build_client(
        Settings(_env_file=None, llm_provider="fixture"), pool=_fake_pool(execute)
    )
    assert (
        default_client.post(
            "/api/auth/guest", headers={"origin": "https://attacker.example"}
        ).status_code
        == 403
    )
    assert default_client.post("/api/auth/guest", headers={"origin": "null"}).status_code == 403


def test_create_subscription_source_document_id_bola_protection():
    alice_id = uuid4()
    bob_id = uuid4()
    alice_doc_id = uuid4()
    bob_doc_id = uuid4()
    docs = {
        (alice_doc_id, alice_id): {"id": alice_doc_id, "user_id": alice_id},
        (bob_doc_id, bob_id): {"id": bob_doc_id, "user_id": bob_id},
    }
    now = datetime.now(timezone.utc)

    def execute(sql, params=None):
        normalized = " ".join(sql.split())
        if "SELECT * FROM documents WHERE id = %s AND user_id = %s" in normalized:
            return SimpleNamespace(fetchone=lambda: docs.get((params[0], params[1])))
        if "INSERT INTO subscriptions" in normalized:
            return SimpleNamespace(
                fetchone=lambda: {
                    "id": params[0],
                    "user_id": params[1],
                    "source_document_id": params[2],
                    "direction": params[3],
                    "status": "active",
                    "counterparty": params[4],
                    "description": params[5],
                    "category": params[6],
                    "amount": params[7],
                    "currency": params[8],
                    "cadence_unit": params[9],
                    "cadence_interval": params[10],
                    "billing_day": params[11],
                    "billing_month": params[12],
                    "start_on": params[13],
                    "next_charge_on": params[14],
                    "last_charged_on": None,
                    "end_on": params[15],
                    "paused_at": None,
                    "cancelled_at": None,
                    "notes": params[16],
                    "created_at": now,
                    "updated_at": now,
                }
            )
        return SimpleNamespace(fetchone=lambda: None, fetchall=lambda: [])

    conn = SimpleNamespace(execute=execute)
    # Alice cannot reference Bob's source_document_id.
    with pytest.raises(subscriptions.SourceDocumentNotFound, match="Source document not found"):
        subscriptions.create_subscription(
            conn,
            SubscriptionCreate(
                counterparty="Netflix",
                amount=Decimal("15.99"),
                currency="USD",
                next_charge_on=date(2027, 1, 15),
                source_document_id=bob_doc_id,
            ),
            user_id=alice_id,
            materialize=False,
        )

    # Alice can reference her own source_document_id.
    created = subscriptions.create_subscription(
        conn,
        SubscriptionCreate(
            counterparty="Netflix",
            amount=Decimal("15.99"),
            currency="USD",
            next_charge_on=date(2027, 1, 15),
            source_document_id=alice_doc_id,
        ),
        user_id=alice_id,
        materialize=False,
    )
    assert created["source_document_id"] == str(alice_doc_id)

    # Via HTTP API, cross-tenant source_document_id returns 404.
    settings = Settings(_env_file=None, llm_provider="fixture")
    client, _ = _build_client(settings, pool=_fake_pool(execute))
    res = client.post(
        "/api/subscriptions",
        json={
            "counterparty": "Netflix",
            "amount": "15.99",
            "currency": "USD",
            "next_charge_on": "2027-01-15",
            "source_document_id": str(bob_doc_id),
        },
    )
    assert res.status_code == 404


def test_storage_tenant_prefix_legacy_fallback_and_best_effort_delete():
    store = Originals(Settings(_env_file=None, s3_bucket="ledger-test", aws_region="us-east-1"))
    user_id = uuid4()
    digest = "deadbeef"
    assert store.key_for(digest) == "originals/deadbeef"
    assert store.key_for(digest, user_id=user_id) == f"originals/{user_id}/deadbeef"

    tenant_key = f"originals/{user_id}/{digest}"
    legacy_key = f"originals/{digest}"

    with Stubber(store.client) as stubber:
        stubber.add_response(
            "put_object",
            {},
            {
                "Bucket": "ledger-test",
                "Key": tenant_key,
                "Body": b"tenant-bytes",
                "ContentType": "application/pdf",
            },
        )
        stubber.add_response(
            "get_object",
            {"Body": StreamingBody(io.BytesIO(b"tenant-bytes"), 12)},
            {"Bucket": "ledger-test", "Key": tenant_key},
        )
        # Missing tenant key falls back seamlessly to legacy key.
        stubber.add_client_error(
            "get_object", "NoSuchKey", expected_params={"Bucket": "ledger-test", "Key": tenant_key}
        )
        stubber.add_response(
            "get_object",
            {"Body": StreamingBody(io.BytesIO(b"legacy-bytes"), 12)},
            {"Bucket": "ledger-test", "Key": legacy_key},
        )
        # Best-effort delete succeeds and swallows S3 errors without raising.
        stubber.add_response("delete_object", {}, {"Bucket": "ledger-test", "Key": tenant_key})
        stubber.add_client_error(
            "delete_object",
            "InternalError",
            expected_params={"Bucket": "ledger-test", "Key": tenant_key},
        )

        store.put(digest, b"tenant-bytes", "application/pdf", user_id=user_id)
        assert store.get(digest, user_id=user_id) == b"tenant-bytes"
        assert store.get(digest, user_id=user_id) == b"legacy-bytes"
        store.delete(digest, user_id=user_id)
        store.delete(digest, user_id=user_id)
        stubber.assert_no_pending_responses()

    store.close()


def test_reject_upload_and_delete_manual_entry_purge_s3_originals(monkeypatch):
    doc_id = uuid4()
    entry_id = uuid4()
    digest = "abc123digest"
    deleted_calls: list[tuple[str, UUID]] = []
    originals = SimpleNamespace(
        put=Mock(),
        get=Mock(return_value=b""),
        delete=lambda d, *, user_id, delete_legacy=False: deleted_calls.append((d, user_id)),
    )

    row = {
        "id": doc_id,
        "filename": "receipt.txt",
        "media_type": "text/plain",
        "sha256": digest,
        "status": "pending",
        "created_at": datetime.now(timezone.utc),
        "draft": DraftValues().model_dump(mode="json"),
        "source_label": "Text",
        "source_text": "Total 10.00",
    }
    monkeypatch.setattr(db, "find_document", lambda conn, target, **kw: row if target == doc_id else None)
    monkeypatch.setattr(
        entry_service,
        "apply_review",
        lambda conn, target, decision, draft, **kw: db.document_from_row({**row, "status": "rejected"}),
    )
    monkeypatch.setattr(db, "has_original", lambda conn, d, **kw: False)

    def fake_delete_entry(conn, target, *, purged_digests=None, **kw):
        if target == entry_id:
            if purged_digests is not None:
                purged_digests.append("manual-digest-99")
            return True
        return False

    monkeypatch.setattr(db, "delete_entry", fake_delete_entry)

    settings = Settings(_env_file=None, llm_provider="fixture")
    client, _ = _build_client(settings, originals=originals)

    rej = client.post(f"/api/documents/{doc_id}/review", json={"decision": "reject"})
    assert rej.status_code == 200
    assert (digest, auth.DEMO_USER_ID) in deleted_calls

    rem = client.delete(f"/api/entries/{entry_id}")
    assert rem.status_code == 200
    assert ("manual-digest-99", auth.DEMO_USER_ID) in deleted_calls


def test_docx_zip_bomb_actual_decompressed_bytes_rejected(monkeypatch):
    # Tiny compressed DOCX (~1 KiB) whose cumulative decompressed members exceed the byte limit.
    monkeypatch.setattr(documents, "MAX_DOCX_EXPANDED_BYTES", 128 * 1024)
    buf = io.BytesIO()
    with ZipFile(buf, "w", compression=ZIP_DEFLATED) as zf:
        zf.writestr("word/document.xml", "<w:document/>")
        for idx in range(4):
            zf.writestr(f"word/part-{idx}.xml", "A" * (64 * 1024))
    compressed = buf.getvalue()
    assert len(compressed) < 4096

    with pytest.raises(documents.DocumentError, match="too large"):
        documents.read_document("bomb.docx", compressed)

    # Spoofed central directory uncompressed size is also rejected cleanly as a DocumentError.
    spoofed = bytearray(compressed)
    pos = 0
    while (idx := spoofed.find(b"PK\x01\x02", pos)) != -1:
        struct.pack_into("<I", spoofed, idx + 24, 1)
        pos = idx + 4
    with pytest.raises(documents.DocumentError):
        documents.read_document("spoofed.docx", bytes(spoofed))


def test_invisible_and_bidi_unicode_controls_stripped_from_text_and_rejected_in_filename():
    dirty = "Invoice\u200b Ref\u202e-100\u2066 Total\ufeff 42.00 USD"
    _, pages = documents.read_document("invoice.txt", dirty.encode("utf-8"))
    assert pages[0].text == "Invoice Ref-100 Total 42.00 USD"

    with pytest.raises(documents.DocumentError, match="valid filename"):
        documents.clean_filename("invoice\u202efdp.txt")


def test_pdf_image_check_uses_xobject_metadata_without_touching_page_images(monkeypatch):
    class FakePage:
        def extract_text(self) -> str:
            return "Short"

        def get(self, key: str):
            if key == "/Resources":
                return {"/XObject": {"/Im0": {"/Subtype": "/Image"}}}
            return None

        @property
        def images(self):
            raise AssertionError("page.images must not be accessed eagerly")

    class FakeReader:
        is_encrypted = False
        pages = [FakePage()]

    monkeypatch.setattr(documents, "PdfReader", lambda _buf: FakeReader())
    monkeypatch.setattr(documents, "_ocr_page", lambda _src, _num, _dl: "OCR total 99.00 USD")

    _, pages = documents.read_document("scan.pdf", b"%PDF-1.4\nfake")
    assert pages[0].text == "OCR total 99.00 USD"


def test_streaming_upload_limit_enforced_without_content_length():
    settings = Settings(_env_file=None, llm_provider="fixture")
    client, _ = _build_client(settings)

    boundary = "----testbound123"

    def oversized_stream():
        yield (
            f"--{boundary}\r\n"
            'Content-Disposition: form-data; name="file"; filename="huge.txt"\r\n'
            "Content-Type: text/plain\r\n\r\n"
        ).encode()
        chunk = b"x" * (512 * 1024)
        for _ in range(18):  # 9 MiB > 8 MiB + 64 KiB envelope
            yield chunk
        yield f"\r\n--{boundary}--\r\n".encode()

    res = client.post(
        "/api/documents",
        content=oversized_stream(),
        headers={"content-type": f"multipart/form-data; boundary={boundary}"},
    )
    assert res.status_code == 413


def test_put_categories_value_error_returns_422(monkeypatch):
    monkeypatch.setattr(
        db, "save_user_categories", Mock(side_effect=ValueError("Provide at least one category."))
    )
    settings = Settings(_env_file=None, llm_provider="fixture")
    client, _ = _build_client(settings)

    res = client.put(
        "/api/categories",
        json={
            "categories": [
                {
                    "id": "ops",
                    "label": "Ops",
                    "group": "expense",
                    "tone": "cat-tone-slate",
                    "icon": "operations",
                    "subcategories": [],
                }
            ]
        },
    )
    assert res.status_code == 422
    assert "at least one category" in res.json()["detail"]


def test_fx_snapshot_date_and_unknown_currency_rejection():
    assert fx.RATES_SNAPSHOT_DATE == "2026-12-01"
    payload = fx.fx_payload("USD")
    assert payload["rates_snapshot_date"] == "2026-12-01"

    with pytest.raises(ValueError, match="Unsupported currency: ZZZ"):
        fx.rate_between("ZZZ", "USD")
    with pytest.raises(ValueError, match="Unsupported currency: ZZZ"):
        fx.rate_between("USD", "ZZZ")
    with pytest.raises(ValueError, match="Unsupported currency: ZZZ"):
        fx.convert_amount(Decimal("10.00"), "ZZZ", "USD")


def test_reads_never_bill_and_mcp_server_cookie_auth(monkeypatch):
    materialize_spy = Mock(return_value=0)
    monkeypatch.setattr(subscriptions, "materialize_due_subscriptions_pool", materialize_spy)

    settings = Settings(_env_file=None, llm_provider="fixture")
    client, _ = _build_client(settings)

    for path in (
        "/api/overview?month=2026-05",
        "/api/overview?month=2026-05&materialize=true",
        "/api/overview?start_date=2026-05-01&end_date=2026-05-31",
        "/api/subscriptions",
    ):
        assert client.get(path).status_code == 200
    assert materialize_spy.call_count == 0

    assert client.post("/api/subscriptions/materialize").status_code == 200
    assert materialize_spy.call_count == 1

    # The MCP server reads with the session cookie.
    seen_request: dict = {}

    def fake_get(url, *, params=None, headers=None, timeout=None):
        seen_request["url"] = url
        seen_request["params"] = params
        seen_request["headers"] = headers
        return SimpleNamespace(
            status_code=200,
            raise_for_status=lambda: None,
            json=lambda: {
                "month": "2026-05",
                "currency": "USD",
                "income": "0.00",
                "expenses": "0.00",
                "open_income": "0.00",
                "open_expenses": "0.00",
                "entries": [],
            },
        )

    monkeypatch.setenv("BUDGET_LEDGER_API_URL", "http://127.0.0.1:8765")
    monkeypatch.setenv("LEDGER_SESSION_COOKIE", "secret-session-token")
    monkeypatch.setattr(mcp_server.httpx, "get", fake_get)

    overview = mcp_server.summarize_ledger("2026-05")
    assert overview.month == "2026-05"
    assert seen_request["url"] == "http://127.0.0.1:8765/api/overview"
    assert seen_request["params"] == {"month": "2026-05"}
    assert seen_request["headers"]["Cookie"] == "bl_session=secret-session-token"

    # Without a month the API picks the current one in the ledger timezone, not the MCP host's.
    mcp_server.summarize_ledger()
    assert seen_request["params"] == {}
