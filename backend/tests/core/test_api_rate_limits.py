"""Write rate limits, per-email login limits, and trusted proxy resolution."""

import socket
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from starlette.requests import Request

from ledger import api, auth
from ledger.config import Settings
from ledger.routers import ALL_ROUTERS, deps
from tests.core.test_security_hardening import _fake_pool, _make_auth_store

PROXY_PEER = ("10.0.0.5", 50000)


def _app(settings: Settings, execute=None):
    app = api.create_app(settings)
    app.state.settings = settings
    app.state.pool = _fake_pool(
        execute
        or (lambda _sql, _params=None: SimpleNamespace(fetchall=lambda: [], fetchone=lambda: None))
    )
    return app


@pytest.fixture
def resolver(monkeypatch):
    """Resolve hostnames from a dict the test controls, counting lookups."""
    addresses: dict[str, str] = {}
    lookups: list[str] = []

    def getaddrinfo(host, _port, **_kwargs):
        lookups.append(host)
        if host not in addresses:
            raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (addresses[host], 0))]

    monkeypatch.setattr(deps.socket, "getaddrinfo", getaddrinfo)
    monkeypatch.setattr(deps, "_proxy_host_cache", {})
    return addresses, lookups


def test_every_state_changing_route_inherits_a_rate_limit():
    limiters = {deps.rate_limit_writes, deps.rate_limit_auth_writes}
    write_routes = [
        route
        for router in ALL_ROUTERS
        for route in router.routes
        if isinstance(route, APIRoute) and route.methods - {"GET", "HEAD", "OPTIONS"}
    ]

    assert len(write_routes) >= 15
    for route in write_routes:
        dependencies = {dependency.call for dependency in route.dependant.dependencies}
        assert dependencies & limiters, f"{sorted(route.methods)} {route.path} has no rate limit"


def test_writes_are_limited_per_guest_session_and_reads_are_not(monkeypatch):
    monkeypatch.setattr(deps, "_RATE_LIMIT_WRITES_PER_MIN", 3)
    guest = {"id": auth.DEMO_USER_ID, "email": "", "name": "Guest", "is_guest": True}
    monkeypatch.setattr(auth, "get_session_user", lambda _connection, token: guest)
    settings = Settings(_env_file=None, llm_provider="fixture", rate_limit_enabled=True)
    app = _app(settings)
    first_guest = TestClient(app, cookies={auth.SESSION_COOKIE: "guest-one"})
    second_guest = TestClient(app, cookies={auth.SESSION_COOKIE: "guest-two"})

    for _ in range(3):
        assert first_guest.put("/api/budgets", json={"budgets": []}).status_code == 200
    throttled = first_guest.put("/api/budgets", json={"budgets": []})
    assert throttled.status_code == 429
    assert int(throttled.headers["retry-after"]) >= 1
    assert first_guest.get("/api/budgets").status_code == 200
    # Every guest is the shared demo user, so one guest must not use up the others' budget.
    assert second_guest.put("/api/budgets", json={"budgets": []}).status_code == 200


def test_a_burst_of_ui_writes_stays_under_the_default_limit():
    settings = Settings(_env_file=None, llm_provider="fixture", rate_limit_enabled=True)
    client = TestClient(_app(settings))

    # Approving every pending draft or applying a chat batch sends one request per item.
    statuses = {client.put("/api/budgets", json={"budgets": []}).status_code for _ in range(60)}

    assert statuses == {200}


def test_login_is_limited_per_email_whichever_address_it_comes_from(monkeypatch):
    monkeypatch.setattr(auth, "authenticate_user", lambda *_args, **_kwargs: None)
    execute, *_ = _make_auth_store()
    settings = Settings(
        _env_file=None,
        llm_provider="ollama",
        rate_limit_enabled=True,
        trusted_proxy_ips="10.0.0.0/8",
    )
    client = TestClient(_app(settings, execute), client=PROXY_PEER)

    def login(email: str, client_ip: str):
        return client.post(
            "/api/auth/login",
            json={"email": email, "password": "wrong-password"},
            headers={"x-forwarded-for": client_ip},
        )

    for attempt in range(deps._RATE_LIMIT_LOGIN_PER_EMAIL_PER_MIN):
        assert login("Victim@Example.com", f"203.0.113.{attempt}").status_code == 401
    assert login(" victim@example.com", "198.51.100.1").status_code == 429
    assert login("someone@example.com", "198.51.100.1").status_code == 401


def test_proxy_named_by_hostname_keeps_each_client_in_its_own_login_bucket(
    monkeypatch, resolver
):
    addresses, _lookups = resolver
    addresses["web"] = PROXY_PEER[0]
    monkeypatch.setattr(auth, "authenticate_user", lambda *_args, **_kwargs: None)
    execute, *_ = _make_auth_store()
    settings = Settings(
        _env_file=None, llm_provider="ollama", rate_limit_enabled=True, trusted_proxy_ips="web"
    )
    client = TestClient(_app(settings, execute), client=PROXY_PEER)

    def login(email: str, forwarded_for: str):
        return client.post(
            "/api/auth/login",
            json={"email": email, "password": "wrong-password"},
            headers={"x-forwarded-for": forwarded_for},
        )

    for attempt in range(deps._RATE_LIMIT_AUTH_PER_MIN):
        assert login(f"guess{attempt}@example.com", "198.51.100.7").status_code == 401
    assert login("guess-final@example.com", "198.51.100.7").status_code == 429
    # A spoofed left-hand hop does not move the attacker into another bucket.
    assert login("guess-spoof@example.com", "203.0.113.9, 198.51.100.7").status_code == 429
    assert login("victim@example.com", "203.0.113.9").status_code == 401


def test_trusted_proxy_entries_accept_ips_cidrs_and_lazily_resolved_hostnames(
    monkeypatch, resolver
):
    addresses, lookups = resolver
    clock = [1000.0]
    monkeypatch.setattr(deps.time, "monotonic", lambda: clock[0])
    raw = "10.0.0.1, 192.168.0.0/16, web, proxy, not a host!"

    # Hostnames that do not resolve yet are retried soon, because the proxy may start later.
    assert {str(net) for net in deps._parse_trusted_proxies(raw)} == {
        "10.0.0.1/32",
        "192.168.0.0/16",
    }
    addresses["web"] = "172.18.0.9"
    clock[0] += deps._PROXY_HOST_RETRY_SECONDS - 1
    assert "172.18.0.9/32" not in {str(net) for net in deps._parse_trusted_proxies(raw)}
    clock[0] += 1
    assert "172.18.0.9/32" in {str(net) for net in deps._parse_trusted_proxies(raw)}

    # Resolved addresses are cached for about a minute, then looked up again.
    lookups.clear()
    addresses["web"] = "172.18.0.10"
    clock[0] += deps._PROXY_HOST_TTL_SECONDS - 1
    deps._parse_trusted_proxies(raw)
    assert "web" not in lookups
    clock[0] += 1
    assert "172.18.0.10/32" in {str(net) for net in deps._parse_trusted_proxies(raw)}
    assert lookups.count("web") == 1

    # A failed lookup keeps the last known address rather than distrusting the proxy.
    del addresses["web"]
    clock[0] += deps._PROXY_HOST_TTL_SECONDS
    assert "172.18.0.10/32" in {str(net) for net in deps._parse_trusted_proxies(raw)}


def _guest_request(app, token: str) -> Request:
    return Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/api/ask",
            "headers": [(b"cookie", f"{auth.SESSION_COOKIE}={token}".encode())],
            "client": ("203.0.113.5", 40000),
            "app": app,
        }
    )


def test_model_and_upload_caps_are_shared_by_every_guest_session():
    settings = Settings(_env_file=None, llm_provider="fixture", rate_limit_enabled=True)
    app = _app(settings)

    deps._enforce_user_and_ip_rate_limit(
        _guest_request(app, "guest-one"), "ask", 1, auth.DEMO_USER_ID
    )
    # A fresh guest session does not reset what guests may spend on model calls in total.
    with pytest.raises(HTTPException) as throttled:
        deps._enforce_user_and_ip_rate_limit(
            _guest_request(app, "guest-two"), "ask", 1, auth.DEMO_USER_ID
        )
    assert throttled.value.status_code == 429

    for token in ("guest-one", "guest-two"):
        deps._enforce_user_and_ip_rate_limit(
            _guest_request(app, token), "edits", 1, auth.DEMO_USER_ID, per_guest_session=True
        )
