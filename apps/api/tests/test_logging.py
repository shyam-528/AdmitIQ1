"""Structured JSON logging and access-log fields."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from types import TracebackType

from fastapi.testclient import TestClient

from app.core.logging import JsonFormatter, configure_logging
from app.core.request_context import reset_request_id, set_request_id
from app.db.models import User

ExcInfo = tuple[type[BaseException], BaseException, TracebackType | None]


class CaptureHandler(logging.Handler):
    """Collect log records emitted during a test.

    With a formatter attached, records are also rendered at emit time so
    context-dependent fields (like the request id) are captured while the
    originating context is still active.
    """

    def __init__(self, formatter: logging.Formatter | None = None) -> None:
        super().__init__()
        if formatter is not None:
            self.setFormatter(formatter)
        self.records: list[logging.LogRecord] = []
        self.payloads: list[dict[str, object]] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)
        if self.formatter is not None:
            self.payloads.append(json.loads(self.formatter.format(record)))


def _record(
    *,
    msg: object = "hello",
    args: tuple[object, ...] = (),
    exc_info: ExcInfo | None = None,
) -> logging.LogRecord:
    return logging.LogRecord("admitiq.test", logging.INFO, __file__, 1, msg, args, exc_info)


def test_json_formatter_emits_required_fields_and_extras() -> None:
    record = _record(msg="hello %s", args=("world",))
    record.__dict__["custom_field"] = "custom"
    payload = json.loads(JsonFormatter().format(record))

    assert payload["message"] == "hello world"
    assert payload["level"] == "INFO"
    assert payload["logger"] == "admitiq.test"
    assert payload["custom_field"] == "custom"
    assert "timestamp" in payload
    assert "request_id" not in payload


def test_json_formatter_reads_request_id_from_context() -> None:
    token = set_request_id("request-123")
    try:
        payload = json.loads(JsonFormatter().format(_record()))
    finally:
        reset_request_id(token)
    assert payload["request_id"] == "request-123"


def test_json_formatter_includes_exception_text() -> None:
    try:
        raise ValueError("boom")
    except ValueError as error:
        exc_info: ExcInfo = (type(error), error, error.__traceback__)
    payload = json.loads(JsonFormatter().format(_record(exc_info=exc_info)))
    assert "ValueError: boom" in payload["exception"]


def test_configure_logging_is_idempotent_and_json() -> None:
    root = logging.getLogger()
    previous_handlers = list(root.handlers)
    previous_level = root.level
    try:
        configure_logging("DEBUG")
        configure_logging("DEBUG")
        assert len(root.handlers) == 1
        assert isinstance(root.handlers[0].formatter, JsonFormatter)
        assert root.level == logging.DEBUG
    finally:
        for handler in list(root.handlers):
            root.removeHandler(handler)
        for handler in previous_handlers:
            root.addHandler(handler)
        root.setLevel(previous_level)


def test_access_log_emits_one_structured_line(public_client: TestClient) -> None:
    access_logger = logging.getLogger("admitiq.access")
    capture = CaptureHandler(JsonFormatter())
    access_logger.addHandler(capture)
    try:
        response = public_client.get(
            "/api/v1/health", headers={"X-Request-ID": "access-log-request"}
        )
    finally:
        access_logger.removeHandler(capture)

    assert response.status_code == 200
    assert len(capture.records) == 1
    record = capture.records[0]
    assert record.__dict__["method"] == "GET"
    assert record.__dict__["path"] == "/api/v1/health"
    assert record.__dict__["status"] == 200
    assert isinstance(record.__dict__["duration_ms"], float)
    assert record.__dict__["client_ip"]

    payload = capture.payloads[0]
    assert payload["request_id"] == "access-log-request"
    assert "user_id" not in payload


def test_access_log_includes_user_id_when_authenticated(
    client: TestClient,
    create_user: Callable[..., User],
    mint_token: Callable[..., str],
) -> None:
    user = create_user(email="access@example.test", subject="access-sub")
    token = mint_token(sub="access-sub", email="access@example.test")

    access_logger = logging.getLogger("admitiq.access")
    capture = CaptureHandler()
    access_logger.addHandler(capture)
    try:
        response = client.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"})
    finally:
        access_logger.removeHandler(capture)

    assert response.status_code == 200
    record = capture.records[-1]
    assert record.__dict__["user_id"] == str(user.id)
