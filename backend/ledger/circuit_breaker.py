"""Thread-safe circuit breaker for isolating failing upstream providers."""

from __future__ import annotations

import math
import threading
import time
from collections.abc import Callable
from typing import Any, Literal, TypeVar

import httpx

CircuitState = Literal["closed", "open", "half_open"]

T = TypeVar("T")

_TRANSIENT_HTTP_STATUS_CODES = frozenset({408, 429})
_TRANSIENT_SDK_ERROR_NAMES = frozenset({"APIConnectionError", "APITimeoutError"})


class CircuitOpenError(RuntimeError):
    """Raised when a circuit breaker blocks a call while open or probing."""

    def __init__(
        self,
        provider: str,
        retry_after: int,
        message: str | None = None,
    ) -> None:
        self.provider = provider
        self.retry_after = max(1, int(retry_after))
        detail = (
            message
            or f"Circuit breaker for provider '{provider}' is open; retry after {self.retry_after}s."
        )
        super().__init__(detail)


def _extract_status_code(exc: BaseException) -> int | None:
    status_code = getattr(exc, "status_code", None)
    if isinstance(status_code, int) and not isinstance(status_code, bool):
        return status_code
    response = getattr(exc, "response", None)
    if response is not None:
        resp_status = getattr(response, "status_code", None)
        if isinstance(resp_status, int) and not isinstance(resp_status, bool):
            return resp_status
    return None


def default_is_transient(exc: BaseException) -> bool:
    """Classify whether an exception represents a transient upstream failure.

    Upstream 5xx responses, 408/429 responses, timeouts, and connection/transport
    errors are treated as transient. Client/validation errors (such as 400, 401,
    403, 404, 422, ValueError, TypeError) return False so they do not trip the
    circuit breaker.
    """
    if isinstance(exc, CircuitOpenError):
        return False
    if isinstance(exc, (TimeoutError, ConnectionError, httpx.TransportError)):
        return True

    status_code = _extract_status_code(exc)
    if status_code is not None:
        return status_code >= 500 or status_code in _TRANSIENT_HTTP_STATUS_CODES

    cause = exc.__cause__
    if cause is not None and cause is not exc:
        if isinstance(cause, (TimeoutError, ConnectionError, httpx.TransportError)):
            return True

    if type(exc).__name__ in _TRANSIENT_SDK_ERROR_NAMES:
        return True

    return False


class CircuitBreaker:
    """Thread-safe Closed -> Open -> Half-Open circuit breaker state machine."""

    def __init__(
        self,
        name: str,
        failure_threshold: int = 4,
        recovery_timeout: float = 45.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if not name or not name.strip():
            raise ValueError("CircuitBreaker name must be a non-empty string.")
        if failure_threshold < 1:
            raise ValueError("failure_threshold must be >= 1.")
        if recovery_timeout < 0:
            raise ValueError("recovery_timeout must be >= 0.")

        self.name = name
        self.failure_threshold = failure_threshold
        self.recovery_timeout = float(recovery_timeout)
        self._clock = clock

        self._lock = threading.Lock()
        self._state: CircuitState = "closed"
        self._failures: int = 0
        self._opened_at: float | None = None
        self._probe_in_flight: bool = False
        self._probe_owner: int | None = None

    @property
    def state(self) -> CircuitState:
        """Current circuit breaker state."""
        with self._lock:
            return self._state

    @property
    def failures(self) -> int:
        """Current consecutive transient failure count."""
        with self._lock:
            return self._failures

    def before_call(self) -> None:
        """Gate an upstream call, transitioning OPEN -> HALF_OPEN after recovery_timeout."""
        with self._lock:
            if self._state == "closed":
                return

            if self._state == "open":
                now = self._clock()
                opened_at = self._opened_at if self._opened_at is not None else now
                elapsed = max(0.0, now - opened_at)
                if elapsed < self.recovery_timeout:
                    remaining = self.recovery_timeout - elapsed
                    retry_after = max(1, math.ceil(remaining))
                    raise CircuitOpenError(provider=self.name, retry_after=retry_after)

                self._state = "half_open"
                self._probe_in_flight = True
                self._probe_owner = threading.get_ident()
                return

            # State is "half_open": allow only a single probe in flight at a time.
            if self._probe_in_flight:
                raise CircuitOpenError(provider=self.name, retry_after=1)

            self._probe_in_flight = True
            self._probe_owner = threading.get_ident()

    def record_success(self) -> None:
        """Reset consecutive failures and close the circuit."""
        with self._lock:
            self._failures = 0
            self._state = "closed"
            self._opened_at = None
            self._probe_in_flight = False
            self._probe_owner = None

    def record_failure(self) -> None:
        """Record a transient failure and open the circuit if threshold or half-open."""
        with self._lock:
            self._failures += 1
            if self._state == "half_open" or self._failures >= self.failure_threshold:
                self._state = "open"
                self._opened_at = self._clock()
                self._probe_in_flight = False
                self._probe_owner = None

    def _release_probe_if_owned(self) -> None:
        """Release the half-open probe slot if this thread owns it after a non-transient exit."""
        ident = threading.get_ident()
        with self._lock:
            if (
                self._state == "half_open"
                and self._probe_in_flight
                and self._probe_owner == ident
            ):
                self._probe_in_flight = False
                self._probe_owner = None

    def snapshot(self) -> dict[str, Any]:
        """Return a point-in-time diagnostic snapshot of the breaker state."""
        with self._lock:
            retry_after = 0
            if self._state == "open":
                now = self._clock()
                opened_at = self._opened_at if self._opened_at is not None else now
                elapsed = max(0.0, now - opened_at)
                if elapsed < self.recovery_timeout:
                    retry_after = max(1, math.ceil(self.recovery_timeout - elapsed))
            elif self._state == "half_open" and self._probe_in_flight:
                retry_after = 1

            return {
                "name": self.name,
                "state": self._state,
                "failures": self._failures,
                "retry_after": retry_after,
            }

    def call(
        self,
        fn: Callable[..., T],
        *args: Any,
        is_transient: Callable[[BaseException], bool] | None = None,
        **kwargs: Any,
    ) -> T:
        """Execute ``fn`` guarded by this circuit breaker.

        Calls ``before_call()``, records success on normal return, and records a
        failure only when ``is_transient(exc)`` evaluates to True. Always re-raises
        exceptions raised by ``fn``.
        """
        predicate = default_is_transient if is_transient is None else is_transient
        self.before_call()
        try:
            result = fn(*args, **kwargs)
        except Exception as exc:
            if predicate(exc):
                self.record_failure()
            else:
                self._release_probe_if_owned()
            raise
        except BaseException:
            self._release_probe_if_owned()
            raise
        self.record_success()
        return result
