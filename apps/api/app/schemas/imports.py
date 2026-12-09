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
