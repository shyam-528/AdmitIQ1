"""Export the FastAPI OpenAPI schema as YAML, normalised to the real contract.

Usage, from ``apps/api``::

    python scripts/export_openapi.py [output_path]

The default output is ``docs/api/openapi.generated.yaml`` at the repository
root. ``docs/api/openapi.yaml`` is the hand-written, forward-looking draft and
is never touched by this script.

Normalisation applied on top of ``app.openapi()``:

* the bearer security scheme and per-operation security requirements come from
  the ``HTTPBearer`` dependency in the auth dependencies;
* every operation documents the 429 problem response with the ``RateLimit-*``
  headers and ``Retry-After``;
* paginated list operations (200 with a JSON array and ``limit``/``offset``
  query parameters) document ``X-Total-Count``;
* FastAPI's automatic 422 ``HTTPValidationError`` (``application/json``) is
  replaced by the ``ProblemDetails`` schema (``application/problem+json``),
  which is what the app actually returns.

The app is built from :mod:`app.factory` (never ``app.main``, which creates an
app at import) with deterministic development settings that ignore ``.env`` and
an in-memory limiter, so the export needs no database, Redis or Supabase
configuration and no running service.
"""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path
from typing import Any

import yaml  # type: ignore[import-untyped]

from app.core.config import Environment, Settings
from app.core.problems import PROBLEM_JSON
from app.core.rate_limit import InMemoryRateLimiter
from app.factory import create_app
from app.schemas.problem import ProblemDetails

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_OUTPUT = REPO_ROOT / "docs" / "api" / "openapi.generated.yaml"

PROBLEM_SCHEMA_REF = "#/components/schemas/ProblemDetails"
PROBLEM_CONTENT: dict[str, Any] = {PROBLEM_JSON: {"schema": {"$ref": PROBLEM_SCHEMA_REF}}}

RATE_LIMIT_HEADERS: dict[str, Any] = {
    "RateLimit-Limit": {
        "description": "Maximum requests allowed in the current window.",
        "schema": {"type": "integer"},
    },
    "RateLimit-Remaining": {
        "description": "Requests remaining in the current window.",
        "schema": {"type": "integer"},
    },
    "RateLimit-Reset": {
        "description": "Seconds until the current window resets.",
        "schema": {"type": "integer"},
    },
    "Retry-After": {
        "description": "Seconds to wait before retrying (sent with a 429).",
        "schema": {"type": "integer"},
    },
}

TOTAL_COUNT_HEADER: dict[str, Any] = {
    "X-Total-Count": {
        "description": "Total number of rows matching the filters, across all pages.",
        "schema": {"type": "integer"},
    }
}


def _is_list_response(response: dict[str, Any]) -> bool:
    schema = (response.get("content") or {}).get("application/json", {}).get("schema", {})
    return bool(schema.get("type") == "array")


def _has_pagination_parameters(operation: dict[str, Any]) -> bool:
    return bool(
        any(
            isinstance(parameter, dict)
            and parameter.get("in") == "query"
            and parameter.get("name") in {"limit", "offset"}
            for parameter in operation.get("parameters", [])
        )
    )


def _normalise_operation(operation: dict[str, Any]) -> None:
    responses = operation.setdefault("responses", {})
    # Copies keep the YAML plain (no anchors/aliases for shared objects).
    responses["429"] = {
        "description": "Rate limit exceeded.",
        "content": copy.deepcopy(PROBLEM_CONTENT),
        "headers": copy.deepcopy(RATE_LIMIT_HEADERS),
    }
    if "422" in responses:
        responses["422"] = {
            "description": "The request contains invalid or missing fields.",
            "content": copy.deepcopy(PROBLEM_CONTENT),
        }
    success = responses.get("200")
    if (
        isinstance(success, dict)
        and _is_list_response(success)
        and _has_pagination_parameters(operation)
    ):
        success.setdefault("headers", {}).update(copy.deepcopy(TOTAL_COUNT_HEADER))


def normalise_openapi(schema: dict[str, Any]) -> dict[str, Any]:
    """Apply the contract normalisation described in the module docstring."""
    components = schema.setdefault("components", {})
    schemas = components.setdefault("schemas", {})
    schemas["ProblemDetails"] = ProblemDetails.model_json_schema()

    for path_item in schema.get("paths", {}).values():
        for operation in path_item.values():
            if isinstance(operation, dict) and "responses" in operation:
                _normalise_operation(operation)

    # Drop the now-unused auto-validation components, if nothing still points at
    # them. Re-serialise after each pop: ValidationError is only referenced from
    # HTTPValidationError itself, so checking the original snapshot would keep it.
    for name in ("HTTPValidationError", "ValidationError"):
        if f"#/components/schemas/{name}" not in json.dumps(schema):
            schemas.pop(name, None)
    return schema


def export_openapi(output: Path) -> Path:
    """Write the current OpenAPI schema to ``output`` and return the path."""
    settings = Settings(
        _env_file=None,
        env=Environment.DEVELOPMENT,
        rate_limit_enabled=False,
    )
    application = create_app(settings, rate_limiter=InMemoryRateLimiter())
    schema = normalise_openapi(application.openapi())
    output.parent.mkdir(parents=True, exist_ok=True)
    # newline="\n" keeps the committed file identical on Windows and Linux.
    output.write_text(
        yaml.safe_dump(schema, sort_keys=False, allow_unicode=True),
        encoding="utf-8",
        newline="\n",
    )
    return output


def main(argv: list[str] | None = None) -> int:
    """Entry point: optional output path argument, default repo-root docs."""
    args = sys.argv[1:] if argv is None else argv
    if len(args) > 1:
        print("usage: python scripts/export_openapi.py [output_path]", file=sys.stderr)
        return 2
    output = Path(args[0]) if args else DEFAULT_OUTPUT
    written = export_openapi(output)
    print(f"Wrote OpenAPI schema to {written}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
