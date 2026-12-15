"""Unit tests for the thread-safe CircuitBreaker state machine."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from ledger import api
from ledger.circuit_breaker import (
    CircuitBreaker,
    CircuitOpenError,
    default_is_transient,
)
from ledger.config import Settings
from ledger.providers import FixtureEmbedder, OllamaProvider


class FakeClock:
    """Deterministic monotonic clock for unit tests."""

    def __init__(self, start: float = 100.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def _http_status_error(status_code: int) -> httpx.HTTPStatusError:
    request = httpx.Request("POST", "https://api.example.test/v1/chat")
    response = httpx.Response(status_code, request=request)
    return httpx.HTTPStatusError(f"HTTP {status_code}", request=request, response=response)


def test_config_circuit_breaker_defaults_and_overrides() -> None:
    defaults = Settings(llm_provider="ollama")
    assert defaults.circuit_breaker_failure_threshold == 4
    assert defaults.circuit_breaker_recovery_seconds == 45.0

    custom = Settings(
        llm_provider="ollama",
        circuit_breaker_failure_threshold=7,
        circuit_breaker_recovery_seconds=12.5,
    )
    assert custom.circuit_breaker_failure_threshold == 7
    assert custom.circuit_breaker_recovery_seconds == 12.5


def test_constructor_validation() -> None:
    with pytest.raises(ValueError):
        CircuitBreaker(name="")
    with pytest.raises(ValueError):
        CircuitBreaker(name="   ")
    with pytest.raises(ValueError):
        CircuitBreaker(name="openai", failure_threshold=0)
    with pytest.raises(ValueError):
        CircuitBreaker(name="openai", recovery_timeout=-0.1)


def test_default_is_transient_classification() -> None:
    assert default_is_transient(TimeoutError("timed out")) is True
    assert default_is_transient(ConnectionError("reset")) is True
    assert default_is_transient(httpx.ConnectTimeout("connect timeout")) is True
    assert default_is_transient(httpx.ReadTimeout("read timeout")) is True
    assert default_is_transient(httpx.ConnectError("dns fail")) is True
    assert default_is_transient(_http_status_error(500)) is True
    assert default_is_transient(_http_status_error(502)) is True
    assert default_is_transient(_http_status_error(503)) is True
    assert default_is_transient(_http_status_error(504)) is True
    assert default_is_transient(_http_status_error(429)) is True
    assert default_is_transient(_http_status_error(408)) is True

    assert default_is_transient(_http_status_error(400)) is False
    assert default_is_transient(_http_status_error(401)) is False
    assert default_is_transient(_http_status_error(403)) is False
    assert default_is_transient(_http_status_error(404)) is False
    assert default_is_transient(_http_status_error(422)) is False
    assert default_is_transient(ValueError("bad schema")) is False
    assert default_is_transient(TypeError("bad arg")) is False
    assert default_is_transient(CircuitOpenError("openai", 10)) is False


def test_closed_flow_and_non_transient_errors_do_not_trip_breaker() -> None:
    clock = FakeClock()
    cb = CircuitBreaker(name="openai", failure_threshold=3, recovery_timeout=30.0, clock=clock)

    assert cb.snapshot() == {
        "name": "openai",
        "state": "closed",
        "failures": 0,
        "retry_after": 0,
    }

    assert cb.call(lambda x, y=1: x + y, 2, y=5) == 7
    assert cb.state == "closed"
    assert cb.failures == 0

    # Repeated 4xx and validation errors never increment failures or open the circuit.
    for _ in range(10):
        with pytest.raises(httpx.HTTPStatusError):
            cb.call(lambda: (_ for _ in ()).throw(_http_status_error(422)))
        with pytest.raises(ValueError):
            cb.call(lambda: (_ for _ in ()).throw(ValueError("invalid payload")))

    assert cb.state == "closed"
    assert cb.failures == 0
    assert cb.snapshot()["state"] == "closed"

    # Custom predicate can explicitly mark errors as non-transient.
    for _ in range(5):
        with pytest.raises(RuntimeError):
            cb.call(
                lambda: (_ for _ in ()).throw(RuntimeError("custom client error")),
                is_transient=lambda _exc: False,
            )

    assert cb.state == "closed"
    assert cb.failures == 0


def test_success_resets_consecutive_failure_count() -> None:
    clock = FakeClock()
    cb = CircuitBreaker(name="anthropic", failure_threshold=3, recovery_timeout=45.0, clock=clock)

    def fail_transient() -> None:
        raise TimeoutError("upstream timeout")

    for _ in range(2):
        with pytest.raises(TimeoutError):
            cb.call(fail_transient)

    assert cb.state == "closed"
    assert cb.failures == 2

    # A single success resets the consecutive failure counter.
    assert cb.call(lambda: "ok") == "ok"
    assert cb.state == "closed"
    assert cb.failures == 0

    # Two more failures still stay closed because the counter was reset.
    for _ in range(2):
        with pytest.raises(TimeoutError):
            cb.call(fail_transient)

    assert cb.state == "closed"
    assert cb.failures == 2


def test_consecutive_transient_failures_trip_open_and_short_circuit() -> None:
    clock = FakeClock(start=200.0)
    cb = CircuitBreaker(name="cerebras", failure_threshold=4, recovery_timeout=45.0, clock=clock)

    upstream_calls = 0

    def flaky_upstream() -> str:
        nonlocal upstream_calls
        upstream_calls += 1
        raise _http_status_error(503)

    # First 3 failures stay CLOSED.
    for expected_failures in (1, 2, 3):
        with pytest.raises(httpx.HTTPStatusError):
            cb.call(flaky_upstream)
        assert cb.state == "closed"
        assert cb.failures == expected_failures

    assert upstream_calls == 3

    # 4th consecutive transient failure trips CLOSED -> OPEN.
    with pytest.raises(httpx.HTTPStatusError):
        cb.call(flaky_upstream)
    assert upstream_calls == 4
    assert cb.state == "open"
    assert cb.failures == 4
    assert cb.snapshot() == {
        "name": "cerebras",
        "state": "open",
        "failures": 4,
        "retry_after": 45,
    }

    # Immediate subsequent call fails fast with CircuitOpenError without calling upstream.
    with pytest.raises(CircuitOpenError) as exc_info:
        cb.call(flaky_upstream)
    assert upstream_calls == 4
    assert exc_info.value.provider == "cerebras"
    assert exc_info.value.retry_after == 45

    # Advance clock and verify ceil retry_after countdown.
    clock.advance(0.1)  # 44.9s remaining -> ceil = 45
    with pytest.raises(CircuitOpenError) as exc_info:
        cb.call(flaky_upstream)
    assert exc_info.value.retry_after == 45
    assert cb.snapshot()["retry_after"] == 45

    clock.advance(1.9)  # 43.0s remaining -> ceil = 43
    with pytest.raises(CircuitOpenError) as exc_info:
        cb.call(flaky_upstream)
    assert exc_info.value.retry_after == 43
    assert cb.snapshot()["retry_after"] == 43

    clock.advance(42.9)  # 0.1s remaining -> ceil = 1
    with pytest.raises(CircuitOpenError) as exc_info:
        cb.call(flaky_upstream)
    assert exc_info.value.retry_after == 1
    assert upstream_calls == 4


def test_half_open_allows_single_probe_and_blocks_concurrent_callers() -> None:
    clock = FakeClock(start=50.0)
    cb = CircuitBreaker(name="ollama", failure_threshold=2, recovery_timeout=20.0, clock=clock)

    for _ in range(2):
        cb.record_failure()
    assert cb.state == "open"

    # Advance right up to recovery_timeout.
    clock.advance(20.0)
    assert cb.snapshot() == {
        "name": "ollama",
        "state": "open",
        "failures": 2,
        "retry_after": 0,
    }

    probe_entered = threading.Event()
    release_probe = threading.Event()
    probe_calls = 0

    def slow_probe() -> str:
        nonlocal probe_calls
        probe_calls += 1
        probe_entered.set()
        assert release_probe.wait(timeout=5.0)
        return "recovered"

    probe_result: list[str] = []

    def run_probe() -> None:
        probe_result.append(cb.call(slow_probe))

    worker = threading.Thread(target=run_probe)
    worker.start()

    assert probe_entered.wait(timeout=5.0)
    assert cb.state == "half_open"
    assert cb.snapshot() == {
        "name": "ollama",
        "state": "half_open",
        "failures": 2,
        "retry_after": 1,
    }

    # Concurrent caller while probe is in flight is rejected without invoking upstream.
    blocked_calls = 0

    def should_not_run() -> str:
        nonlocal blocked_calls
        blocked_calls += 1
        return "nope"

    with pytest.raises(CircuitOpenError) as exc_info:
        cb.call(should_not_run)
    assert exc_info.value.provider == "ollama"
    assert exc_info.value.retry_after >= 1
    assert blocked_calls == 0

    # Release the probe and verify HALF_OPEN -> CLOSED transition.
    release_probe.set()
    worker.join(timeout=5.0)

    assert probe_calls == 1
    assert probe_result == ["recovered"]
    assert cb.state == "closed"
    assert cb.failures == 0
    assert cb.snapshot() == {
        "name": "ollama",
        "state": "closed",
        "failures": 0,
        "retry_after": 0,
    }

    # Normal calls now succeed freely.
    assert cb.call(lambda: "healthy") == "healthy"


def test_half_open_probe_failure_reopens_immediately() -> None:
    clock = FakeClock(start=10.0)
    cb = CircuitBreaker(name="openai", failure_threshold=3, recovery_timeout=30.0, clock=clock)

    for _ in range(3):
        cb.record_failure()
    assert cb.state == "open"

    clock.advance(30.0)

    # Probe fails transiently -> immediately re-opens at t=40.0 for another 30s.
    with pytest.raises(ConnectionError):
        cb.call(lambda: (_ for _ in ()).throw(ConnectionError("still down")))

    assert cb.state == "open"
    assert cb.failures == 4
    assert cb.snapshot() == {
        "name": "openai",
        "state": "open",
        "failures": 4,
        "retry_after": 30,
    }

    # Even 10s later it remains open with 20s remaining.
    clock.advance(10.0)
    with pytest.raises(CircuitOpenError) as exc_info:
        cb.call(lambda: "should not execute")
    assert exc_info.value.provider == "openai"
    assert exc_info.value.retry_after == 20


def test_half_open_non_transient_error_releases_probe_slot() -> None:
    clock = FakeClock(start=0.0)
    cb = CircuitBreaker(name="openai", failure_threshold=2, recovery_timeout=10.0, clock=clock)

    cb.record_failure()
    cb.record_failure()
    assert cb.state == "open"

    clock.advance(10.0)

    # A 4xx validation error during the probe does not re-open or deadlock the breaker.
    with pytest.raises(ValueError):
        cb.call(lambda: (_ for _ in ()).throw(ValueError("bad caller input")))

    assert cb.state == "half_open"
    assert cb.snapshot()["retry_after"] == 0

    # Next caller can still execute the probe and close the breaker on success.
    assert cb.call(lambda: "ok") == "ok"
    assert cb.state == "closed"
    assert cb.failures == 0


def test_thread_safety_strictly_one_probe_in_flight() -> None:
    clock = FakeClock(start=100.0)
    cb = CircuitBreaker(name="cerebras", failure_threshold=2, recovery_timeout=15.0, clock=clock)

    cb.record_failure()
    cb.record_failure()
    clock.advance(15.0)

    num_threads = 16
    start_barrier = threading.Barrier(num_threads)
    all_checked_barrier = threading.Barrier(num_threads)
    probe_count = 0
    probe_lock = threading.Lock()

    def upstream_probe() -> str:
        nonlocal probe_count
        with probe_lock:
            probe_count += 1
        # Hold the probe in flight until every other thread has attempted cb.call().
        all_checked_barrier.wait(timeout=5.0)
        return "probed"

    def worker() -> str:
        start_barrier.wait(timeout=5.0)
        try:
            return cb.call(upstream_probe)
        except CircuitOpenError:
            all_checked_barrier.wait(timeout=5.0)
            return "blocked"

    with ThreadPoolExecutor(max_workers=num_threads) as pool:
        futures = [pool.submit(worker) for _ in range(num_threads)]
        results = [f.result(timeout=5.0) for f in futures]

    assert probe_count == 1
    assert results.count("probed") == 1
    assert results.count("blocked") == num_threads - 1
    assert cb.state == "closed"
    assert cb.failures == 0


def test_thread_safety_concurrent_calls_and_snapshots() -> None:
    cb = CircuitBreaker(name="stress", failure_threshold=4, recovery_timeout=0.005)
    errors: list[BaseException] = []

    def worker(idx: int) -> None:
        try:
            for step in range(40):
                snap = cb.snapshot()
                assert snap["name"] == "stress"
                assert snap["state"] in {"closed", "open", "half_open"}
                assert snap["failures"] >= 0
                assert snap["retry_after"] >= 0
                try:
                    if (idx + step) % 3 == 0:
                        cb.call(lambda: (_ for _ in ()).throw(TimeoutError("boom")))
                    elif (idx + step) % 5 == 0:
                        cb.call(lambda: (_ for _ in ()).throw(ValueError("4xx")))
                    else:
                        cb.call(lambda: "ok")
                except (CircuitOpenError, TimeoutError, ValueError):
                    pass
        except BaseException as exc:
            errors.append(exc)

    with ThreadPoolExecutor(max_workers=12) as pool:
        futures = [pool.submit(worker, i) for i in range(12)]
        for f in futures:
            f.result(timeout=10.0)

    assert errors == []


def test_ask_endpoint_returns_503_with_retry_after_when_provider_circuit_open(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = FakeClock(start=100.0)
    cb = CircuitBreaker(name="ollama", failure_threshold=2, recovery_timeout=45.0, clock=clock)
    cb.record_failure()
    cb.record_failure()
    assert cb.state == "open"

    outbound_calls = 0

    def fail_if_called(*_args, **_kwargs):
        nonlocal outbound_calls
        outbound_calls += 1
        raise AssertionError("httpx.post must not be called while circuit is OPEN")

    monkeypatch.setattr(httpx, "post", fail_if_called)

    settings = Settings(
        llm_provider="ollama",
        require_auth=False,
        rate_limit_enabled=False,
    )
    provider = OllamaProvider(
        "http://127.0.0.1:11434",
        "qwen3.5:4b",
        settings=settings,
        circuit_breaker=cb,
    )
    app = api.create_app(settings)
    client = TestClient(app)
    fake_conn = SimpleNamespace(
        execute=lambda _sql, _params=None: SimpleNamespace(fetchall=lambda: [], fetchone=lambda: None)
    )
    app.state.settings = settings
    app.state.pool = SimpleNamespace(connection=lambda: nullcontext(fake_conn))
    app.state.provider = provider
    app.state.embedder = FixtureEmbedder()
    app.state.originals = SimpleNamespace(put=lambda *a, **k: None, get=lambda *a, **k: b"")

    response = client.post(
        "/api/ask",
        json={"question": "What did we spend this month?", "month": "2026-12"},
    )

    assert response.status_code == 503
    assert response.headers["retry-after"] == "45"
    assert response.json() == {
        "detail": "Upstream AI provider is temporarily unavailable. Please retry shortly."
    }
    assert outbound_calls == 0
