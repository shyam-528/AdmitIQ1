"""Verification and provenance columns for category and quota codes.

Revision ID: 0004_tnea_groundwork_columns
Revises: 0003_import_action_audit_actor
Create Date: 2026-12-09

- Add ``needs_verification`` (NOT NULL, default true), ``source_document_id``
  (nullable, FK to ``source_documents`` with ON DELETE RESTRICT) and
  ``source_page`` to ``category_codes`` and ``quota_codes``. Codes seeded from
  an official document stay flagged until the owner confirms them, and the
  source columns say where each code and label came from.
- ``eligibility_rules`` deliberately gets no ``needs_verification`` column: its
  ``verification_status`` already stores the same state as ``pending_review``.

``downgrade`` drops the three columns from both tables.

The revision id is shorter than the file name because
``alembic_version.version_num`` is ``varchar(32)``.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "0004_tnea_groundwork_columns"
down_revision: str | None = "0003_import_action_audit_actor"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLES = ("category_codes", "quota_codes")


def upgrade() -> None:
    for table in _TABLES:
        op.add_column(
            table,
            sa.Column(
                "needs_verification",
                sa.Boolean(),
                server_default=sa.text("true"),
                nullable=False,
            ),
        )
        op.add_column(
            table,
            sa.Column("source_document_id", sa.Uuid(), nullable=True),
        )
        op.add_column(
            table,
            sa.Column("source_page", sa.String(length=64), nullable=True),
        )
        op.create_foreign_key(
            op.f(f"fk_{table}_source_document_id_source_documents"),
            table,
            "source_documents",
            ["source_document_id"],
            ["id"],
            ondelete="RESTRICT",
        )


def downgrade() -> None:
    for table in _TABLES:
        op.drop_constraint(
            op.f(f"fk_{table}_source_document_id_source_documents"),
            table,
            type_="foreignkey",
        )
        op.drop_column(table, "source_page")
        op.drop_column(table, "source_document_id")
        op.drop_column(table, "needs_verification")
