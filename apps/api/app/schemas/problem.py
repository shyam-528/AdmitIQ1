"""RFC 9457 problem-details error body.

The API returns ``application/problem+json`` for errors: a stable ``type`` URI,
a short ``title``, the HTTP ``status`` and optional ``detail`` and ``instance``
members. Extension members are allowed by the RFC and by this model.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class ProblemDetails(BaseModel):
    """Machine-readable error body shared by every API error response."""

    model_config = ConfigDict(extra="allow")

    type: str = "about:blank"
    title: str = Field(min_length=1)
    status: int = Field(ge=400, le=599)
    detail: str | None = None
    instance: str | None = None
