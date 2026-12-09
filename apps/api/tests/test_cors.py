"""CORS exposure of the operational response headers the browser client needs."""

from __future__ import annotations

from fastapi.testclient import TestClient

EXPOSED = {
    "x-request-id",
    "x-total-count",
    "ratelimit-limit",
    "ratelimit-remaining",
    "ratelimit-reset",
    "retry-after",
}


def test_cors_exposes_operational_headers(public_client: TestClient) -> None:
    response = public_client.get("/health", headers={"Origin": "http://localhost:3000"})

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:3000"
    exposed = {
        header.strip().lower()
        for header in response.headers["access-control-expose-headers"].split(",")
    }
    assert exposed >= EXPOSED


def test_cors_preflight_allows_the_configured_origin(public_client: TestClient) -> None:
    response = public_client.options(
        "/api/v1/colleges",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "GET",
        },
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:3000"
