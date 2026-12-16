"""Status codes come from exception types and explicit checks, not message text."""

from types import SimpleNamespace

import pytest
from psycopg.errors import DeadlockDetected, SerializationFailure

from ledger import subscriptions
from tests.core.test_adversarial_regressions import _build_client, _fake_pool

SUBSCRIPTION = {
    "counterparty": "Netflix",
    "amount": "15.99",
    "currency": "USD",
    "next_charge_on": "2027-01-15",
}


def test_validation_error_mentioning_not_found_stays_422(monkeypatch):
    def reject(*_args, **_kwargs):
        raise ValueError("Billing day not found in that month.")

    monkeypatch.setattr(subscriptions, "create_subscription", reject)
    client, _ = _build_client()

    response = client.post("/api/subscriptions", json=SUBSCRIPTION)

    assert response.status_code == 422
    assert response.json() == {"detail": "Billing day not found in that month."}


def test_missing_source_document_is_404_before_the_subscription_is_built(monkeypatch):
    def unreachable(*_args, **_kwargs):
        raise AssertionError("create_subscription must not run without its source document")

    monkeypatch.setattr(subscriptions, "create_subscription", unreachable)
    statements: list[str] = []

    def execute(sql, _params=None):
        statements.append(" ".join(sql.split()))
        return SimpleNamespace(fetchone=lambda: None, fetchall=lambda: [])

    client, _ = _build_client(pool=_fake_pool(execute))

    response = client.post(
        "/api/subscriptions",
        json={**SUBSCRIPTION, "source_document_id": "0b0e9d0e-8f37-4a43-9c2c-5c3d36b0a001"},
    )

    assert response.status_code == 404
    assert response.json() == {"detail": "Source document not found."}
    assert any(statement.endswith("FOR UPDATE") for statement in statements)


@pytest.mark.parametrize("error", [DeadlockDetected, SerializationFailure])
def test_lost_lock_races_ask_the_client_to_retry(error):
    def execute(_sql, _params=None):
        raise error("could not serialize access")

    client, _ = _build_client(pool=_fake_pool(execute))

    response = client.put("/api/budgets", json={"budgets": []})

    assert response.status_code == 409
    assert response.json() == {
        "detail": "Another change to the ledger got in the way. Please retry."
    }
