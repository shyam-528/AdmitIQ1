"""Schemas for the admin admission-record importer.

Counts partition the accepted rows: ``imported + duplicates + conflicts +
rejected == rows_total`` (blank rows are not counted). A row with conflicting
values is counted under ``conflicts`` even though its record is inserted.
"""

from __future__ import annotations

import uuid

from pydantic import BaseModel, Field


class RowError(BaseModel):
    """Why one data row was rejected; the other rows still import."""

    row: int = Field(description="1-based row number in the uploaded file (the header is row 1).")
    code: str = Field(description="Stable machine-readable rejection code.")
    message: str = Field(description="Human-readable explanation.")


class CatalogImportReport(BaseModel):
    """Outcome of one official college/course import attempt.

    One data row describes one course offering and may create its college,
    branch and course. Each row is counted once: as created (it added at least
    one catalog row), duplicate (every row it names already existed unchanged)
    or rejected, so ``created + duplicates + rejected == rows_total``.
    """

    batch_id: uuid.UUID = Field(description="Identifier recorded in this attempt's audit log.")
    dry_run: bool = Field(description="True when nothing was written.")
    rows_total: int = Field(description="Data rows read from the file (blank rows excluded).")
    created: int = Field(description="Rows that created at least one catalog row.")
    duplicates: int = Field(description="Rows whose college, branch and course already existed.")
    rejected: int = Field(description="Rows that failed validation and were not written.")
    colleges_created: int = Field(description="New colleges created by this run.")
    branches_created: int = Field(description="New branch-taxonomy rows created by this run.")
    courses_created: int = Field(description="New courses created by this run.")
    errors: list[RowError] = Field(description="One entry per rejected row.")


class ImportReport(BaseModel):
    """Outcome of one admission-record import attempt."""

    batch_id: uuid.UUID = Field(description="Identifier shared by this attempt's logs.")
    dry_run: bool = Field(description="True when nothing was written.")
    rows_total: int = Field(description="Data rows read from the file (blank rows excluded).")
    imported: int = Field(description="Rows inserted without conflicting values.")
    duplicates: int = Field(
        description="Rows skipped: same natural key, content and source document already stored."
    )
    conflicts: int = Field(
        description=(
            "Rows inserted whose values differ from an existing record for the same "
            "natural key; an open DataConflict was recorded."
        )
    )
    rejected: int = Field(description="Rows that failed validation and were not inserted.")
    errors: list[RowError] = Field(description="One entry per rejected row.")
