"""Rate-limit buckets, headers, 429 responses and backend fallback."""

from __future__ import annotations

from collections.abc import Callable
from typing import Annotated, Any, cast

import pytest
import redis
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from app.core.rate_limit import (
    InMemoryRateLimiter,
    RedisRateLimiter,
    RedisWithFallbackRateLimiter,
)
from app.core.security import require_roles
from app.db.models import User
from app.db.models.enums import UserRole


def _auth(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


class FakePipeline:
    def __init__(self, store: dict[str, int]) -> None:
        self._store = store
        self._key = ""
        self._ttl: int | None = None

    def incr(self, key: str) -> FakePipeline:
        self._key = key
        return self

    def expire(self, key: str, ttl: int) -> FakePipeline:
        self._ttl = ttl
        return self

    def execute(self) -> list[Any]:
        self._store[self._key] = self._store.get(self._key, 0) + 1
        return [self._store[self._key], True]


class FakeRedis:
    def __init__(self) -> None:
        self.store: dict[str, int] = {}

    def pipeline(self, transaction: bool = True) -> FakePipeline:
        assert transaction is True
        return FakePipeline(self.store)


def test_in_memory_limiter_counts_a_fixed_window() -> None:
    limiter = InMemoryRateLimiter()
    first = limiter.hit("key", limit=2, window_seconds=60)
    second = limiter.hit("key", limit=2, window_seconds=60)
    third = limiter.hit("key", limit=2, window_seconds=60)

    assert first.allowed and second.allowed
    assert not third.allowed
    assert (first.remaining, second.remaining, third.remaining) == (1, 0, 0)
    assert 0 < third.reset_after <= 60


def test_in_memory_limiter_separates_keys() -> None:
    limiter = InMemoryRateLimiter()
    assert limiter.hit("a", limit=1, window_seconds=60).allowed
    assert not limiter.hit("a", limit=1, window_seconds=60).allowed
    assert limiter.hit("b", limit=1, window_seconds=60).allowed


def test_redis_limiter_uses_windowed_counters() -> None:
    fake = FakeRedis()
    limiter = RedisRateLimiter(cast(redis.Redis, fake))

    first = limiter.hit("subject", limit=2, window_seconds=60)
    second = limiter.hit("subject", limit=2, window_seconds=60)
    third = limiter.hit("subject", limit=2, window_seconds=60)

    assert first.allowed and second.allowed
    assert not third.allowed
    assert len(fake.store) == 1
    assert next(iter(fake.store)).startswith("admitiq:ratelimit:subject:")


def test_redis_failure_falls_back_to_memory() -> None:
    unreachable = redis.Redis(
        host="127.0.0.1",
        port=1,
        socket_connect_timeout=0.1,
        socket_timeout=0.1,
    )
    limiter = RedisWithFallbackRateLimiter(unreachable)

    first = limiter.hit("fallback", limit=1, window_seconds=60)
    second = limiter.hit("fallback", limit=1, window_seconds=60)

    assert first.allowed
    assert not second.allowed


def test_public_bucket_returns_429_with_headers(
    client_factory: Callable[..., TestClient],
) -> None:
    client = client_factory(rate_limit_public_requests=2)

    first = client.get("/health")
    second = client.get("/health")
    third = client.get("/health")

    assert first.status_code == second.status_code == 200
    assert first.headers["RateLimit-Limit"] == "2"
    assert first.headers["RateLimit-Remaining"] == "1"
    assert second.headers["RateLimit-Remaining"] == "0"
    assert third.status_code == 429
    assert third.headers["RateLimit-Limit"] == "2"
    assert third.headers["RateLimit-Remaining"] == "0"
    assert int(third.headers["RateLimit-Reset"]) > 0
    assert int(third.headers["Retry-After"]) > 0
    assert third.headers["content-type"] == "application/problem+json"
    body = third.json()
    assert body["type"] == "urn:admitiq:problem:rate-limited"
    assert body["status"] == 429
    assert body["request_id"] == third.headers["X-Request-ID"]


def test_protected_path_without_token_uses_the_auth_bucket(
    client_factory: Callable[..., TestClient],
) -> None:
    client = client_factory(rate_limit_auth_attempts=2, rate_limit_public_requests=100)

    assert client.get("/api/v1/me").status_code == 401
    assert client.get("/api/v1/me").status_code == 401
    third = client.get("/api/v1/me")
    assert third.status_code == 429
    assert third.headers["RateLimit-Limit"] == "2"


def test_admin_path_without_token_uses_the_auth_bucket(
    client_factory: Callable[..., TestClient],
) -> None:
    client = client_factory(rate_limit_auth_attempts=1, rate_limit_admin_requests=100)

    assert client.get("/api/v1/admin/anything").status_code == 404
    assert client.get("/api/v1/admin/anything").status_code == 429


def test_authenticated_requests_use_the_subject_bucket(
    client_factory: Callable[..., TestClient],
    mint_token: Callable[..., str],
) -> None:
    client = client_factory(rate_limit_authenticated_requests=2)
    headers = _auth(mint_token(sub="burst-sub", email="burst@example.test"))

    assert client.get("/api/v1/me", headers=headers).status_code == 200
    assert client.get("/api/v1/me", headers=headers).status_code == 200
    third = client.get("/api/v1/me", headers=headers)
    assert third.status_code == 429
    assert third.headers["RateLimit-Limit"] == "2"


def test_authenticated_buckets_are_per_subject(
    client_factory: Callable[..., TestClient],
    mint_token: Callable[..., str],
) -> None:
    client = client_factory(rate_limit_authenticated_requests=1)
    first_user = _auth(mint_token(sub="subject-a", email="a@example.test"))
    second_user = _auth(mint_token(sub="subject-b", email="b@example.test"))

    assert client.get("/api/v1/me", headers=first_user).status_code == 200
    assert client.get("/api/v1/me", headers=first_user).status_code == 429
    assert client.get("/api/v1/me", headers=second_user).status_code == 200


def test_admin_requests_use_the_subject_bucket(
    app_factory: Callable[..., FastAPI],
    create_user: Callable[..., User],
    mint_token: Callable[..., str],
) -> None:
    app = app_factory(rate_limit_admin_requests=1)

    @app.get("/api/v1/admin/test-only")
    def admin_only(
        user: Annotated[User, Depends(require_roles(UserRole.ADMIN))],
    ) -> dict[str, str]:
        return {"role": user.role.value}

    admin = create_user(email="rl-admin@example.test", role=UserRole.ADMIN, subject="rl-admin-sub")
    headers = _auth(mint_token(sub=admin.external_subject_id, email=admin.email))
    client = TestClient(app)

    assert client.get("/api/v1/admin/test-only", headers=headers).status_code == 200
    second = client.get("/api/v1/admin/test-only", headers=headers)
    assert second.status_code == 429
    assert second.headers["RateLimit-Limit"] == "1"


def test_rate_limit_can_be_disabled(client_factory: Callable[..., TestClient]) -> None:
    client = client_factory(rate_limit_enabled=False, rate_limit_public_requests=1)
    for _ in range(3):
        response = client.get("/health")
        assert response.status_code == 200
        assert "RateLimit-Limit" not in response.headers


def test_token_verification_runs_off_the_event_loop(
    client_factory: Callable[..., TestClient],
    mint_token: Callable[..., str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from starlette.concurrency import run_in_threadpool as original

    from app.core.security import extract_token_subject

    recorded: list[Any] = []

    async def recording(func: Any, *args: Any, **kwargs: Any) -> Any:
        recorded.append(func)
        return await original(func, *args, **kwargs)

    monkeypatch.setattr("app.core.rate_limit.run_in_threadpool", recording)
    client = client_factory()

    assert client.get("/health", headers=_auth(mint_token())).status_code == 200
    assert extract_token_subject in recorded


def _client_with_verifier(verifier: Any) -> TestClient:
    """A client whose app uses ``verifier`` for both middleware and routes."""
    from app.core.rate_limit import InMemoryRateLimiter
    from app.factory import create_app
    from tests.conftest import build_test_settings

    return TestClient(
        create_app(
            build_test_settings(),
            rate_limiter=InMemoryRateLimiter(),
            token_verifier=verifier,
        )
    )


def test_verifier_outage_is_a_503_problem() -> None:
    from app.core.problems import ProblemError

    class UnavailableVerifier:
        def verify(self, token: str) -> Any:
            raise ProblemError(
                "service-unavailable", "Service Unavailable", 503, detail="JWKS down"
            )

    response = _client_with_verifier(UnavailableVerifier()).get(
        "/health", headers=_auth("any-token")
    )

    assert response.status_code == 503
    assert response.json()["type"] == "urn:admitiq:problem:service-unavailable"


def test_invalid_token_still_falls_back_to_the_ip_bucket() -> None:
    from app.core.problems import ProblemError

    class RejectingVerifier:
        def verify(self, token: str) -> Any:
            raise ProblemError("unauthorized", "Unauthorized", 401)

    response = _client_with_verifier(RejectingVerifier()).get(
        "/health", headers=_auth("not-a-token")
    )

    assert response.status_code == 200
