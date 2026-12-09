"""RFC 9457 problem-details errors and the FastAPI exception handlers.

Every error response uses ``application/problem+json`` with a stable
``urn:admitiq:problem:<slug>`` type, the HTTP title/status, the request path as
``instance`` and the current request id as an extension member.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from http import HTTPStatus
from typing import Any, NoReturn

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.request_context import get_request_id
from app.schemas.problem import ProblemDetails

PROBLEM_JSON = "application/problem+json"
PROBLEM_TYPE_PREFIX = "urn:admitiq:problem:"

logger = logging.getLogger(__name__)

_HTTP_STATUS_SLUGS: dict[int, str] = {
    400: "bad-request",
    401: "unauthorized",
    403: "forbidden",
    404: "not-found",
    405: "method-not-allowed",
    406: "not-acceptable",
    409: "conflict",
    415: "unsupported-media-type",
    422: "validation-error",
    429: "rate-limited",
    500: "internal-error",
    503: "service-unavailable",
}


class ProblemError(Exception):
    """An error that renders as an RFC 9457 problem-details response."""

    def __init__(
        self,
        slug: str,
        title: str,
        status: int,
        detail: str | None = None,
        *,
        headers: Mapping[str, str] | None = None,
        extensions: Mapping[str, Any] | None = None,
    ) -> None:
        super().__init__(detail or title)
        self.slug = slug
        self.title = title
        self.status = status
        self.detail = detail
        self.headers = dict(headers or {})
        self.extensions = dict(extensions or {})


def unauthorized(detail: str = "Invalid or expired authentication token.") -> NoReturn:
    """Raise a 401 problem; the handler adds ``WWW-Authenticate: Bearer``."""
    raise ProblemError("unauthorized", "Unauthorized", 401, detail=detail)


def forbidden(detail: str = "You do not have permission to perform this action.") -> NoReturn:
    """Raise a 403 problem."""
    raise ProblemError("forbidden", "Forbidden", 403, detail=detail)


def service_unavailable(
    detail: str = "Authentication verification is temporarily unavailable.",
) -> NoReturn:
    """Raise a 503 problem when a dependency (for example the JWKS endpoint) is down."""
    raise ProblemError("service-unavailable", "Service Unavailable", 503, detail=detail)


def auth_not_configured() -> NoReturn:
    """Raise a 503 problem when no token verification method is configured."""
    raise ProblemError(
        "auth-not-configured",
        "Authentication is not configured",
        503,
        detail=(
            "Set SUPABASE_URL (JWKS verification) or SUPABASE_JWT_SECRET "
            "(development and test only) to enable authentication."
        ),
    )


def _request_id(request: Request) -> str | None:
    request_id = get_request_id()
    if request_id is not None:
        return request_id
    # The request-id contextvar is reset before ServerErrorMiddleware handles
    # an unhandled exception, so fall back to the value stored on the scope.
    return getattr(request.state, "request_id", None)


def problem_response(
    request: Request,
    *,
    slug: str,
    title: str,
    status: int,
    detail: str | None = None,
    headers: Mapping[str, str] | None = None,
    extensions: Mapping[str, Any] | None = None,
) -> JSONResponse:
    """Build a problem-details response for the current request."""
    body = ProblemDetails(
        type=f"{PROBLEM_TYPE_PREFIX}{slug}",
        title=title,
        status=status,
        detail=detail,
        instance=request.url.path,
    ).model_dump(exclude_none=True)
    if extensions:
        body.update(extensions)
    request_id = _request_id(request)
    if request_id is not None:
        body["request_id"] = request_id

    response_headers = dict(headers or {})
    if status == 401:
        response_headers.setdefault("WWW-Authenticate", "Bearer")
    return JSONResponse(
        status_code=status,
        content=body,
        media_type=PROBLEM_JSON,
        headers=response_headers,
    )


async def problem_error_handler(request: Request, exc: Exception) -> JSONResponse:
    """Render :class:`ProblemError`."""
    if not isinstance(exc, ProblemError):
        raise exc
    return problem_response(
        request,
        slug=exc.slug,
        title=exc.title,
        status=exc.status,
        detail=exc.detail,
        headers=exc.headers,
        extensions=exc.extensions,
    )


async def http_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Render Starlette/FastAPI ``HTTPException`` as problem details."""
    if not isinstance(exc, StarletteHTTPException):
        raise exc
    slug = _HTTP_STATUS_SLUGS.get(exc.status_code, f"http-{exc.status_code}")
    try:
        title = HTTPStatus(exc.status_code).phrase
    except ValueError:
        title = "Error"
    detail = exc.detail if isinstance(exc.detail, str) else None
    return problem_response(
        request,
        slug=slug,
        title=title,
        status=exc.status_code,
        detail=detail,
        headers=exc.headers,
    )


async def validation_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Render request validation failures with a per-field ``errors`` extension."""
    if not isinstance(exc, RequestValidationError):
        raise exc
    errors = [
        {
            "loc": list(error.get("loc", ())),
            "msg": error.get("msg", ""),
            "type": error.get("type", ""),
        }
        for error in exc.errors()
    ]
    return problem_response(
        request,
        slug="validation-error",
        title="Unprocessable Entity",
        status=422,
        detail="The request contains invalid or missing fields.",
        extensions={"errors": errors},
    )


async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Log the traceback and return a generic 500 without leaking internals."""
    request_id = _request_id(request)
    logger.error(
        "Unhandled exception (request_id=%s)",
        request_id,
        exc_info=exc,
    )
    headers = getattr(request.state, "rate_limit_headers", None)
    return problem_response(
        request,
        slug="internal-error",
        title="Internal Server Error",
        status=500,
        detail="An unexpected error occurred.",
        headers=headers,
    )


def register_problem_handlers(app: FastAPI) -> None:
    """Attach the problem-details handlers to an application."""
    app.add_exception_handler(ProblemError, problem_error_handler)
    app.add_exception_handler(StarletteHTTPException, http_exception_handler)
    app.add_exception_handler(RequestValidationError, validation_exception_handler)
    app.add_exception_handler(Exception, unhandled_exception_handler)
