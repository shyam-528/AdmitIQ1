"""Fixed-window rate limiting with a Redis backend and in-memory fallback.

Buckets are chosen per request:

* ``admin`` - paths under ``/api/v1/admin``, keyed by the verified token
  subject when one is present, otherwise by client IP (``auth`` bucket);
* ``auth`` - protected paths (``/api/v1/admin``, ``/api/v1/me``) without a
  valid token, keyed by client IP;
* ``authenticated`` - any other request with a valid token, keyed by subject;
* ``public`` - everything else, keyed by client IP.

The client IP is ``request.client.host``: the peer address of the ASGI server.
Behind a reverse proxy or load balancer, configure a trusted proxy that
forwards the real client address; otherwise every request appears to come
from the proxy. Token verification for bucketing is signature/claims only and
never touches the database.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass
from typing import Protocol

import redis
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import MutableHeaders
from starlette.requests import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.config import Settings
from app.core.problems import ProblemError, problem_response
from app.core.security import TokenVerifier, extract_token_subject

logger = logging.getLogger(__name__)

ADMIN_PATH_PREFIX = "/api/v1/admin"
ME_PATH = "/api/v1/me"
REDIS_KEY_PREFIX = "admitiq:ratelimit"
REDIS_RETRY_SECONDS = 30.0


@dataclass(frozen=True)
class RateLimitResult:
    """Outcome of one rate-limit hit."""

    limit: int
    remaining: int
    reset_after: int
    allowed: bool


class RateLimiter(Protocol):
    """Counts hits for a key inside a fixed window."""

    def hit(self, key: str, *, limit: int, window_seconds: int) -> RateLimitResult: ...


class InMemoryRateLimiter:
    """Thread-safe fixed-window limiter for tests and Redis outages."""

    def __init__(self) -> None:
        self._entries: dict[str, tuple[int, float]] = {}
        self._lock = threading.Lock()

    def hit(self, key: str, *, limit: int, window_seconds: int) -> RateLimitResult:
        now = time.time()
        window_index = int(now) // window_seconds
        reset_after = window_seconds - int(now) % window_seconds
        bucket = f"{key}:{window_index}"
        with self._lock:
            self._prune(now)
            count = self._entries.get(bucket, (0, now + reset_after))[0] + 1
            self._entries[bucket] = (count, now + reset_after)
        return RateLimitResult(
            limit=limit,
            remaining=max(0, limit - count),
            reset_after=reset_after,
            allowed=count <= limit,
        )

    def _prune(self, now: float) -> None:
        expired = [bucket for bucket, (_, expires_at) in self._entries.items() if expires_at <= now]
        for bucket in expired:
            del self._entries[bucket]


class RedisRateLimiter:
    """Fixed-window limiter backed by a Redis counter (atomic INCR + EXPIRE)."""

    def __init__(self, client: redis.Redis) -> None:
        self._client = client

    def hit(self, key: str, *, limit: int, window_seconds: int) -> RateLimitResult:
        now = int(time.time())
        window_index = now // window_seconds
        reset_after = window_seconds - now % window_seconds
        bucket = f"{REDIS_KEY_PREFIX}:{key}:{window_index}"
        pipeline = self._client.pipeline(transaction=True)
        pipeline.incr(bucket)
        pipeline.expire(bucket, window_seconds + 1)
        count = int(pipeline.execute()[0])
        return RateLimitResult(
            limit=limit,
            remaining=max(0, limit - count),
            reset_after=reset_after,
            allowed=count <= limit,
        )


class RedisWithFallbackRateLimiter:
    """Use Redis when reachable, otherwise count in memory.

    After a Redis failure the in-memory backend is used for a cooldown period
    so a down Redis does not add a connection timeout to every request. Counts
    made during the outage are not shared with other processes and the window
    restarts when Redis comes back.
    """

    def __init__(
        self,
        client: redis.Redis | None,
        *,
        fallback: InMemoryRateLimiter | None = None,
        retry_seconds: float = REDIS_RETRY_SECONDS,
    ) -> None:
        self._redis = RedisRateLimiter(client) if client is not None else None
        self._fallback = fallback or InMemoryRateLimiter()
        self._retry_seconds = retry_seconds
        self._redis_down_until = 0.0

    @classmethod
    def from_url(cls, redis_url: str) -> RedisWithFallbackRateLimiter:
        """Build a limiter from ``REDIS_URL`` (no connection is opened yet)."""
        client = redis.Redis.from_url(
            redis_url,
            socket_connect_timeout=0.5,
            socket_timeout=0.5,
            decode_responses=True,
        )
        return cls(client)

    def hit(self, key: str, *, limit: int, window_seconds: int) -> RateLimitResult:
        if self._redis is not None and time.monotonic() >= self._redis_down_until:
            try:
                return self._redis.hit(key, limit=limit, window_seconds=window_seconds)
            except redis.RedisError:
                self._redis_down_until = time.monotonic() + self._retry_seconds
                logger.warning("Redis unavailable for rate limiting; using in-memory fallback")
        return self._fallback.hit(key, limit=limit, window_seconds=window_seconds)


class RateLimitMiddleware:
    """Apply one rate-limit bucket per request and add the RateLimit headers."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        limiter: RateLimiter,
        settings: Settings,
        verifier: TokenVerifier,
    ) -> None:
        self.app = app
        self._limiter = limiter
        self._settings = settings
        self._verifier = verifier

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] != "http"
            or not self._settings.rate_limit_enabled
            or scope.get("method") == "OPTIONS"
        ):
            await self.app(scope, receive, send)
            return

        request = Request(scope)
        client_ip = request.client.host if request.client else "unknown"
        authorization = request.headers.get("authorization")
        try:
            # JWKS resolution may perform network I/O: never block the event loop.
            subject = await run_in_threadpool(extract_token_subject, authorization, self._verifier)
        except ProblemError as exc:
            if exc.slug == "service-unavailable":
                response = problem_response(
                    request,
                    slug=exc.slug,
                    title=exc.title,
                    status=exc.status,
                    detail=exc.detail,
                )
                await response(scope, receive, send)
                return
            subject = None
        scope_name, limit, bucket_key = self._bucket(request.url.path, subject, client_ip)
        window_seconds = self._settings.rate_limit_window_seconds

        result = await run_in_threadpool(
            self._limiter.hit,
            f"{scope_name}:{bucket_key}",
            limit=limit,
            window_seconds=window_seconds,
        )
        headers = {
            "RateLimit-Limit": str(result.limit),
            "RateLimit-Remaining": str(result.remaining),
            "RateLimit-Reset": str(result.reset_after),
        }
        scope.setdefault("state", {})["rate_limit_headers"] = headers

        if not result.allowed:
            headers["Retry-After"] = str(result.reset_after)
            response = problem_response(
                request,
                slug="rate-limited",
                title="Too Many Requests",
                status=429,
                detail=f"Rate limit exceeded; retry after {result.reset_after} seconds.",
                headers=headers,
            )
            await response(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                MutableHeaders(scope=message).update(headers)
            await send(message)

        await self.app(scope, receive, send_with_headers)

    def _bucket(self, path: str, subject: str | None, client_ip: str) -> tuple[str, int, str]:
        is_admin = path == ADMIN_PATH_PREFIX or path.startswith(f"{ADMIN_PATH_PREFIX}/")
        is_me = path == ME_PATH or path.startswith(f"{ME_PATH}/")
        if is_admin:
            if subject is not None:
                return "admin", self._settings.rate_limit_admin_requests, subject
            return "auth", self._settings.rate_limit_auth_attempts, client_ip
        if is_me and subject is None:
            return "auth", self._settings.rate_limit_auth_attempts, client_ip
        if subject is not None:
            return "authenticated", self._settings.rate_limit_authenticated_requests, subject
        return "public", self._settings.rate_limit_public_requests, client_ip
