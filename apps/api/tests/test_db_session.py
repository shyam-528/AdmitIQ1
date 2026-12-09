"""get_db commit/rollback/close handling."""

from __future__ import annotations

from collections.abc import Generator
from typing import cast

import pytest
from sqlalchemy.orm import Session

from app.db.session import get_db


class FakeSession:
    def __init__(self) -> None:
        self.commits = 0
        self.rollbacks = 0
        self.closes = 0

    def commit(self) -> None:
        self.commits += 1

    def rollback(self) -> None:
        self.rollbacks += 1

    def close(self) -> None:
        self.closes += 1


def _install_fake_session(monkeypatch: pytest.MonkeyPatch, fake: FakeSession) -> None:
    monkeypatch.setattr("app.db.session.get_session_factory", lambda: lambda: fake)


def test_get_db_commits_and_closes(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeSession()
    _install_fake_session(monkeypatch, fake)

    generator = cast(Generator[Session, None, None], get_db())
    next(generator)
    with pytest.raises(StopIteration):
        next(generator)

    assert (fake.commits, fake.rollbacks, fake.closes) == (1, 0, 1)


def test_get_db_rolls_back_and_closes_on_error(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeSession()
    _install_fake_session(monkeypatch, fake)

    generator = cast(Generator[Session, None, None], get_db())
    next(generator)
    with pytest.raises(RuntimeError, match="boom"):
        generator.throw(RuntimeError("boom"))

    assert (fake.commits, fake.rollbacks, fake.closes) == (0, 1, 1)


def test_require_test_database_refuses_non_test_names() -> None:
    from tests.conftest import require_test_database

    require_test_database("postgresql+psycopg://u:p@localhost:55432/admitiq_test")
    with pytest.raises(pytest.UsageError, match="_test"):
        require_test_database("postgresql+psycopg://u:p@localhost:5432/admitiq")
    require_test_database("postgresql+psycopg://u:p@localhost:5432/admitiq", allow_unsafe=True)
