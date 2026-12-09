"""The set-role CLI and its audit trail."""

from __future__ import annotations

from collections.abc import Callable

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.cli import CliError, change_user_role, main
from app.db.models import AdminAuditLog, User
from app.db.models.enums import UserRole


def test_change_user_role_updates_the_user_and_writes_an_audit_log(
    db_session: Session, create_user: Callable[..., User]
) -> None:
    user = create_user(email="cli@example.test", role=UserRole.STUDENT)

    result = change_user_role(db_session, email="cli@example.test", role=UserRole.ADMIN)

    assert result.changed is True
    assert result.message == "Role for cli@example.test changed from student to admin."
    db_session.refresh(user)
    assert user.role is UserRole.ADMIN

    audit = db_session.execute(select(AdminAuditLog)).scalar_one()
    assert audit.actor_id is None
    assert audit.action == "user.role_changed"
    assert audit.entity_type == "user"
    assert audit.entity_id == user.id
    assert audit.summary == "student -> admin"
    assert audit.before_state == {"role": "student"}
    assert audit.after_state == {"role": "admin"}
    assert audit.request_id is None


def test_change_user_role_is_a_no_op_for_the_same_role(
    db_session: Session, create_user: Callable[..., User]
) -> None:
    create_user(email="same@example.test", role=UserRole.REVIEWER)

    result = change_user_role(db_session, email="same@example.test", role=UserRole.REVIEWER)

    assert result.changed is False
    assert "already has role reviewer" in result.message
    assert db_session.execute(select(AdminAuditLog)).scalar_one_or_none() is None


def test_change_user_role_rejects_unknown_email(db_session: Session) -> None:
    with pytest.raises(CliError, match="No user found"):
        change_user_role(db_session, email="missing@example.test", role=UserRole.ADMIN)


def test_main_sets_the_role_and_returns_zero(
    monkeypatch: pytest.MonkeyPatch,
    cli_session_factory: sessionmaker[Session],
) -> None:
    monkeypatch.setattr("app.cli.get_session_factory", lambda: cli_session_factory)
    monkeypatch.setattr("app.cli.configure_logging", lambda level="INFO": None)

    with cli_session_factory() as session:
        user = User(
            external_subject_id="cli-main-sub",
            email="cli-main@example.test",
            role=UserRole.STUDENT,
        )
        session.add(user)
        session.commit()
        user_id = user.id

    assert main(["set-role", "--email", "cli-main@example.test", "--role", "reviewer"]) == 0

    with cli_session_factory() as session:
        stored = session.get(User, user_id)
        assert stored is not None
        assert stored.role is UserRole.REVIEWER
        audit = session.execute(select(AdminAuditLog)).scalar_one()
        assert audit.summary == "student -> reviewer"


def test_main_returns_non_zero_for_an_unknown_email(
    monkeypatch: pytest.MonkeyPatch,
    cli_session_factory: sessionmaker[Session],
) -> None:
    monkeypatch.setattr("app.cli.get_session_factory", lambda: cli_session_factory)
    monkeypatch.setattr("app.cli.configure_logging", lambda level="INFO": None)

    assert main(["set-role", "--email", "nobody@example.test", "--role", "admin"]) == 1


def test_main_rejects_an_unknown_role() -> None:
    with pytest.raises(SystemExit) as excinfo:
        main(["set-role", "--email", "x@example.test", "--role", "superuser"])
    assert excinfo.value.code == 2
