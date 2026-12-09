"""X-Request-ID echo, generation and validation."""

from __future__ import annotations

import uuid

from fastapi.testclient import TestClient

from app.core.request_context import MAX_REQUEST_ID_LENGTH, normalise_request_id


def _is_generated(value: str) -> bool:
    assert len(value) == 32
    assert uuid.UUID(hex=value)
    return True


def test_incoming_request_id_is_echoed(public_client: TestClient) -> None:
    response = public_client.get("/health", headers={"X-Request-ID": "proxy-abc.123:xyz"})
    assert response.headers["X-Request-ID"] == "proxy-abc.123:xyz"


def test_request_id_is_generated_when_missing(public_client: TestClient) -> None:
    first = public_client.get("/health")
    second = public_client.get("/health")
    assert _is_generated(first.headers["X-Request-ID"])
    assert _is_generated(second.headers["X-Request-ID"])
    assert first.headers["X-Request-ID"] != second.headers["X-Request-ID"]


def test_unsafe_request_ids_are_replaced(public_client: TestClient) -> None:
    for unsafe in ("bad id", "semi;colon", "<script>", "x" * (MAX_REQUEST_ID_LENGTH + 1), "  "):
        response = public_client.get("/health", headers={"X-Request-ID": unsafe})
        assert response.headers["X-Request-ID"] != unsafe
        assert _is_generated(response.headers["X-Request-ID"])


def test_normalise_keeps_the_maximum_length() -> None:
    value = "a" * MAX_REQUEST_ID_LENGTH
    assert normalise_request_id(value) == value
