"""Reusable OpenAPI response documents for problem-details errors."""

from __future__ import annotations

from typing import Any

from app.core.problems import PROBLEM_JSON
from app.schemas.problem import ProblemDetails

_DESCRIPTIONS: dict[int, str] = {
    401: "Missing or invalid bearer token.",
    403: "The account does not have the required role.",
    404: "The requested resource does not exist.",
    409: "The request conflicts with the current state.",
    422: "The request contains invalid or missing fields.",
}


def problem_responses(*statuses: int) -> dict[int | str, dict[str, Any]]:
    """Build the ``responses=`` mapping for the given error statuses."""
    return {
        status: {
            "description": _DESCRIPTIONS.get(status, "Request failed."),
            "content": {PROBLEM_JSON: {"schema": ProblemDetails.model_json_schema()}},
        }
        for status in statuses
    }
