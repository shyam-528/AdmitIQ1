"""RFC 9457 problem-details responses for every error class."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.core.problems import PROBLEM_JSON

PROBLEM_CONTENT_TYPE = PROBLEM_JSON


def test_unknown_route_returns_problem_details(public_client: TestClient) -> None:
    response = public_client.get("/does-not-exist")
    assert response.status_code == 404
    assert response.headers["content-type"] == PROBLEM_CONTENT_TYPE
    body = response.json()
    assert body["type"] == "urn:admitiq:problem:not-found"
    assert body["status"] == 404
    assert body["instance"] == "/does-not-exist"
    assert body["request_id"] == response.headers["X-Request-ID"]


def test_pathway_not_found_is_a_problem(public_client: TestClient) -> None:
    response = public_client.get("/api/v1/pathways/nope/form-schema")
    assert response.status_code == 404
    assert response.headers["content-type"] == PROBLEM_CONTENT_TYPE
    body = response.json()
    assert body["type"] == "urn:admitiq:problem:pathway-not-found"
    assert body["title"] == "Pathway not found"


def test_validation_error_includes_field_errors(app: FastAPI) -> None:
    @app.get("/test/validate")
    def validate(count: int) -> dict[str, int]:
        return {"count": count}

    response = TestClient(app).get("/test/validate", params={"count": "not-a-number"})
    assert response.status_code == 422
    assert response.headers["content-type"] == PROBLEM_CONTENT_TYPE
    body = response.json()
    assert body["type"] == "urn:admitiq:problem:validation-error"
    assert body["status"] == 422
    assert body["instance"] == "/test/validate"
    assert body["errors"]
    error = body["errors"][0]
    assert error["loc"] == ["query", "count"]
    assert set(error) == {"loc", "msg", "type"}


def test_unhandled_exception_is_generic_and_logged(app: FastAPI) -> None:
    @app.get("/test/explode")
    def explode() -> None:
        raise RuntimeError("secret internal detail")

    client = TestClient(app, raise_server_exceptions=False)
    response = client.get("/test/explode", headers={"X-Request-ID": "explode-request"})

    assert response.status_code == 500
    assert response.headers["content-type"] == PROBLEM_CONTENT_TYPE
    body = response.json()
    assert body["type"] == "urn:admitiq:problem:internal-error"
    assert body["title"] == "Internal Server Error"
    assert body["detail"] == "An unexpected error occurred."
    assert body["request_id"] == "explode-request"
    assert "secret internal detail" not in response.text
    assert "RuntimeError" not in response.text
    # The rate-limit headers are still attached to the error response.
    assert response.headers["RateLimit-Limit"]


def test_unauthorized_response_advertises_bearer(client: TestClient) -> None:
    response = client.get("/api/v1/me")
    assert response.status_code == 401
    assert response.headers["content-type"] == PROBLEM_CONTENT_TYPE
    assert response.headers["WWW-Authenticate"] == "Bearer"
    body = response.json()
    assert body["type"] == "urn:admitiq:problem:unauthorized"
    assert body["title"] == "Unauthorized"
