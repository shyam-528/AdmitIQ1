"""Administrative command line interface.

Run it from ``apps/api`` as ``python -m app.cli <command>``. Currently:
``set-role --email <email> --role <student|admin|reviewer>`` changes a user's
role and records the change in ``admin_audit_logs`` (actor is ``None``: the
action is not tied to an authenticated admin session).
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.db.models import AdminAuditLog, User
from app.db.models.enums import UserRole
from app.db.session import get_session_factory

ROLE_CHANGED_ACTION = "user.role_changed"


class CliError(Exception):
    """A user-facing CLI failure that maps to a non-zero exit code."""


@dataclass(frozen=True)
class RoleChange:
    """Outcome of a ``set-role`` command."""

    email: str
    previous_role: UserRole
    new_role: UserRole
    changed: bool

    @property
    def message(self) -> str:
        if not self.changed:
            return f"User {self.email} already has role {self.new_role.value}; nothing changed."
        return (
            f"Role for {self.email} changed from "
            f"{self.previous_role.value} to {self.new_role.value}."
        )


def change_user_role(session: Session, *, email: str, role: UserRole) -> RoleChange:
    """Update a user's role and append an audit entry (caller commits)."""
    user = session.execute(select(User).where(User.email == email)).scalar_one_or_none()
    if user is None:
        raise CliError(f"No user found with email {email!r}.")
    previous = user.role
    if previous == role:
        return RoleChange(email=email, previous_role=previous, new_role=role, changed=False)

    user.role = role
    session.add(
        AdminAuditLog(
            actor_id=None,
            action=ROLE_CHANGED_ACTION,
            entity_type="user",
            entity_id=user.id,
            summary=f"{previous.value} -> {role.value}",
            before_state={"role": previous.value},
            after_state={"role": role.value},
            request_id=None,
        )
    )
    session.flush()
    return RoleChange(email=email, previous_role=previous, new_role=role, changed=True)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.cli",
        description="AdmitIQ administrative commands.",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    set_role = commands.add_parser("set-role", help="Change a user's role and audit it.")
    set_role.add_argument("--email", required=True, help="Email of the account to update.")
    set_role.add_argument(
        "--role",
        required=True,
        choices=[role.value for role in UserRole],
        help="New role.",
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run one CLI command; returns the process exit code."""
    args = _build_parser().parse_args(argv)
    configure_logging(get_settings().log_level)

    try:
        with get_session_factory()() as session:
            if args.command == "set-role":
                result = change_user_role(session, email=args.email, role=UserRole(args.role))
                session.commit()
            else:  # pragma: no cover - argparse restricts the choices
                raise CliError(f"Unknown command {args.command!r}.")
    except CliError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    print(result.message)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
