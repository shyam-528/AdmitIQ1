"""FastAPI application factory.

Kept separate from :mod:`app.main` so tooling (the OpenAPI export, tests) can
import ``create_app`` without executing the uvicorn entry point's module-level
app creation.
"""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1.router import api_router
from app.core.config import Settings, get_settings
from app.core.logging import configure_logging
from app.core.middleware import AccessLogMiddleware, RequestIDMiddleware
from app.core.problems import register_problem_handlers
from app.core.rate_limit import RateLimiter, RateLimitMiddleware, RedisWithFallbackRateLimiter
from app.core.security import TokenVerifier, build_token_verifier

EXPOSED_HEADERS = [
    "X-Request-ID",
    "X-Total-Count",
    "RateLimit-Limit",
    "RateLimit-Remaining",
    "RateLimit-Reset",
    "Retry-After",
]


def create_app(
    settings: Settings | None = None,
    *,
    rate_limiter: RateLimiter | None = None,
    token_verifier: TokenVerifier | None = None,
) -> FastAPI:
    """Build the FastAPI application.

    ``rate_limiter`` and ``token_verifier`` let tests inject their own
    implementations; production uses Redis (with an in-memory fallback) and the
    verifier chosen from settings.
    """
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    app = FastAPI(title="AdmitIQ API", version="0.1.0")
    app.state.settings = settings
    verifier = token_verifier or build_token_verifier(settings)
    app.state.token_verifier = verifier
    limiter = rate_limiter or RedisWithFallbackRateLimiter.from_url(settings.redis_url)

    # add_middleware wraps: the last one added runs first. Desired order from
    # outside in: CORS -> Request-ID -> access log -> rate limit -> routes.
    app.add_middleware(
        RateLimitMiddleware,
        limiter=limiter,
        settings=settings,
        verifier=verifier,
    )
    app.add_middleware(AccessLogMiddleware)
    app.add_middleware(RequestIDMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.api_cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=EXPOSED_HEADERS,
    )

    register_problem_handlers(app)
    app.include_router(api_router, prefix="/api/v1")

    @app.get("/health", include_in_schema=False)
    def health() -> dict[str, str]:
        """Liveness probe used by Docker Compose and hosting platforms."""
        return {"status": "ok"}

    return app
