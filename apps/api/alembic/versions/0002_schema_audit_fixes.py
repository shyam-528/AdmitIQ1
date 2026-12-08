"""Schema audit fixes: versioned rounds, required provenance, cascade deletes.

Revision ID: 0002_schema_audit_fixes
Revises: 0001_initial_schema
Create Date: 2026-12-08

- Drop the unique constraint on counselling rounds so a corrected round can
  coexist with its superseded version (history is append-only).
- Make ``campuses.facilities`` nullable: NULL means not verified, an empty
  list means verified to have no facilities.
- Drop the empty-object server default from ``admission_records.raw_row``:
  every admission record must carry its raw source row (still NOT NULL).
  Other sourced tables keep the shared mixin default for now.
- Recreate ``students.user_id`` with ON DELETE CASCADE so deleting an account
  removes the student row and, through existing CASCADE keys, its saved
  colleges, saved predictions and tracker items.
- Add check constraints for ``data_conflicts`` and ``research_jobs``.

``downgrade`` reverses each step. Restoring the round unique constraint
assumes no superseded duplicate versions exist, and restoring the NOT NULL
``facilities`` default assumes no NULL values remain.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0002_schema_audit_fixes"
down_revision: str | None = "0001_initial_schema"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint(
        op.f("uq_counselling_rounds_admission_system_id_examination_year_round_code"),
        "counselling_rounds",
        type_="unique",
    )
    op.alter_column(
        "campuses",
        "facilities",
        existing_type=postgresql.JSONB(astext_type=sa.Text()),
        nullable=True,
        server_default=None,
    )
    op.alter_column(
        "admission_records",
        "raw_row",
        existing_type=postgresql.JSONB(astext_type=sa.Text()),
        server_default=None,
    )
    op.drop_constraint(op.f("fk_students_user_id_users"), "students", type_="foreignkey")
    op.create_foreign_key(
        op.f("fk_students_user_id_users"),
        "students",
        "users",
        ["user_id"],
        ["id"],
        ondelete="CASCADE",
    )
    op.create_check_constraint(
        op.f("ck_data_conflicts_records_differ"),
        "data_conflicts",
        "admission_record_id <> conflicting_record_id",
    )
    op.create_check_constraint(
        op.f("ck_research_jobs_max_attempts_positive"),
        "research_jobs",
        "max_attempts > 0",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("ck_research_jobs_max_attempts_positive"),
        "research_jobs",
        type_="check",
    )
    op.drop_constraint(
        op.f("ck_data_conflicts_records_differ"),
        "data_conflicts",
        type_="check",
    )
    op.drop_constraint(op.f("fk_students_user_id_users"), "students", type_="foreignkey")
    op.create_foreign_key(
        op.f("fk_students_user_id_users"),
        "students",
        "users",
        ["user_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.alter_column(
        "admission_records",
        "raw_row",
        existing_type=postgresql.JSONB(astext_type=sa.Text()),
        server_default=sa.text("'{}'::jsonb"),
    )
    op.alter_column(
        "campuses",
        "facilities",
        existing_type=postgresql.JSONB(astext_type=sa.Text()),
        nullable=False,
        server_default=sa.text("'[]'::jsonb"),
    )
    op.create_unique_constraint(
        op.f("uq_counselling_rounds_admission_system_id_examination_year_round_code"),
        "counselling_rounds",
        ["admission_system_id", "examination_year", "round_code"],
    )
