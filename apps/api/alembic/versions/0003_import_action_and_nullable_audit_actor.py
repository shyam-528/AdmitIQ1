"""Import verification action and actor-less audit entries.

Revision ID: 0003_import_action_audit_actor
Revises: 0002_schema_audit_fixes
Create Date: 2026-12-08

- Add the ``import`` value to the ``verification_action`` enum: the CSV/XLSX
  importer writes one verification log entry per imported row with this
  action. The statement uses ``IF NOT EXISTS`` because PostgreSQL cannot
  remove an enum value, so re-running this migration after a downgrade must
  not fail on the value that is already there.
- Make ``admin_audit_logs.actor_id`` nullable: CLI and system actions (for
  example a role change run from the command line) have no authenticated
  actor, but every role change must still be audit-logged.

``downgrade`` restores NOT NULL on ``actor_id`` only when no audit row lacks
an actor; it raises a clear error otherwise. It leaves the ``import`` enum
value in place: PostgreSQL cannot remove a value from an enum type without
recreating the type and every dependent column, and verification log rows
may already reference it.

The revision id is shorter than the file name because
``alembic_version.version_num`` is ``varchar(32)``.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0003_import_action_audit_actor"
down_revision: str | None = "0002_schema_audit_fixes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("ALTER TYPE verification_action ADD VALUE IF NOT EXISTS 'import'")
    op.alter_column(
        "admin_audit_logs",
        "actor_id",
        existing_type=sa.Uuid(),
        nullable=True,
    )


def downgrade() -> None:
    bind = op.get_bind()
    null_actors = bind.execute(
        sa.text("SELECT count(*) FROM admin_audit_logs WHERE actor_id IS NULL")
    ).scalar_one()
    if null_actors:
        raise RuntimeError(
            "Cannot restore NOT NULL on admin_audit_logs.actor_id: "
            f"{null_actors} audit row(s) have no actor. Backfill or remove them first."
        )
    op.alter_column(
        "admin_audit_logs",
        "actor_id",
        existing_type=sa.Uuid(),
        nullable=False,
    )
    # The 'import' verification_action value is intentionally left in place;
    # see the module docstring.
