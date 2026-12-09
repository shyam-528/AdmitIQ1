"""OpenAPI contract normalisation: pagination header and component cleanup."""

from __future__ import annotations

from typing import Any

from scripts.export_openapi import normalise_openapi


def _list_operation(parameters: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "parameters": parameters,
        "responses": {
            "200": {
                "description": "ok",
                "content": {
                    "application/json": {"schema": {"type": "array", "items": {"type": "object"}}}
                },
            }
        },
    }


def test_total_count_header_only_on_paginated_list_operations() -> None:
    schema = {
        "paths": {
            "/paginated": {"get": _list_operation([{"name": "limit", "in": "query"}])},
            "/plain-list": {"get": _list_operation([])},
        },
        "components": {"schemas": {}},
    }

    normalised = normalise_openapi(schema)

    paginated = normalised["paths"]["/paginated"]["get"]["responses"]["200"]
    assert "X-Total-Count" in paginated["headers"]
    plain = normalised["paths"]["/plain-list"]["get"]["responses"]["200"]
    assert "headers" not in plain


def test_unused_validation_components_are_removed_together() -> None:
    schema = {
        "paths": {
            "/thing": {
                "get": {
                    "responses": {
                        "422": {
                            "description": "validation",
                            "content": {
                                "application/json": {
                                    "schema": {"$ref": "#/components/schemas/HTTPValidationError"}
                                }
                            },
                        }
                    }
                }
            }
        },
        "components": {
            "schemas": {
                "HTTPValidationError": {
                    "properties": {
                        "detail": {
                            "type": "array",
                            "items": {"$ref": "#/components/schemas/ValidationError"},
                        }
                    }
                },
                "ValidationError": {"type": "object"},
            }
        },
    }

    normalised = normalise_openapi(schema)

    assert "HTTPValidationError" not in normalised["components"]["schemas"]
    assert "ValidationError" not in normalised["components"]["schemas"]
