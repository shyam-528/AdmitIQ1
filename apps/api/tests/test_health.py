"""Smoke tests for the health endpoints."""

from fastapi.testclient import TestClient


def test_root_health(public_client: TestClient) -> None:
    response = public_client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_v1_health(public_client: TestClient) -> None:
    response = public_client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
