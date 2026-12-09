"""Request-scoped context values shared by middleware, logging and errors."""

from __future__ import annotations

import re
import uuid
from contextvars import ContextVar, Token

REQUEST_ID_HEADER = "X-Request-ID"
MAX_REQUEST_ID_LENGTH = 128

# Printable ASCII without spaces: letters, digits and the separators commonly
# used by proxies and load balancers.
_REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9._:\-]+$")

_request_id: ContextVar[str | None] = ContextVar("request_id", default=None)


def get_request_id() -> str | None:
    """Return the request id of the current request, if any."""
    return _request_id.get()


def set_request_id(value: str) -> Token[str | None]:
    """Bind a request id to the current context and return the reset token."""
    return _request_id.set(value)


def reset_request_id(token: Token[str | None]) -> None:
    """Restore the previous request id."""
    _request_id.reset(token)


def new_request_id() -> str:
    """Generate a fresh request id (UUID4 without dashes)."""
    return uuid.uuid4().hex


def normalise_request_id(value: str | None) -> str:
    """Keep a safe incoming request id, otherwise generate one."""
    if value is not None:
        candidate = value.strip()
        if (
            candidate
            and len(candidate) <= MAX_REQUEST_ID_LENGTH
            and _REQUEST_ID_PATTERN.fullmatch(candidate)
        ):
            return candidate
    return new_request_id()
