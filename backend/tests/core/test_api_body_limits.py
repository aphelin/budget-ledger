"""Request bodies are capped before any route reads them."""

import json

from ledger import db
from tests.core.test_adversarial_regressions import _build_client

KIB = 1024


def test_json_body_over_the_default_cap_is_rejected_before_parsing():
    client, _ = _build_client()
    body = json.dumps({"email": "a" * (70 * KIB), "password": "secret"}).encode()

    res = client.post(
        "/api/auth/login", content=body, headers={"content-type": "application/json"}
    )

    assert res.status_code == 413
    assert res.json() == {"detail": "The request body is too large."}


def test_streamed_json_body_without_content_length_is_capped():
    client, _ = _build_client()

    def chunks():
        yield b'{"counterparty": "'
        for _ in range(16):
            yield b"x" * (8 * KIB)
        yield b'"}'

    res = client.post(
        "/api/entries", content=chunks(), headers={"content-type": "application/json"}
    )

    assert res.status_code == 413


def test_ask_history_and_category_taxonomy_keep_their_larger_caps(monkeypatch):
    client, _ = _build_client()
    turn = "é" * 4_000
    history = [
        {"role": "user" if index % 2 == 0 else "assistant", "content": turn} for index in range(12)
    ]
    ask = {"question": "How much did I spend?", "month": "2026-05", "history": history}
    assert len(json.dumps(ask, ensure_ascii=False).encode()) > 64 * KIB

    answered = client.post(
        "/api/ask",
        content=json.dumps(ask, ensure_ascii=False).encode(),
        headers={"content-type": "application/json"},
    )
    assert answered.status_code == 200

    monkeypatch.setattr(db, "save_user_categories", lambda _conn, items, **_kw: items)
    categories = [
        {
            "id": f"main-{main}",
            "label": "🧾" * 64,
            "group": "expense",
            "tone": "cat-tone-emerald",
            "icon": "housing",
            "subcategories": [{"id": f"sub-{main}-{sub}", "label": "🧾" * 64} for sub in range(32)],
        }
        for main in range(32)
    ]
    taxonomy = json.dumps({"categories": categories}, ensure_ascii=False).encode()
    assert len(taxonomy) > 256 * KIB

    saved = client.put(
        "/api/categories", content=taxonomy, headers={"content-type": "application/json"}
    )
    assert saved.status_code == 200
