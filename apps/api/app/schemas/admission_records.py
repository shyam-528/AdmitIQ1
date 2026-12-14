"""Schemas for reviewing imported admission records.

Every value is a stored column of an ``admission_records`` row: the natural-key
codes with their original raw labels, the measured values, the verification
state and its provenance. Decimals are serialised as JSON strings like every
other sourced row (see :mod:`app.schemas.common`).
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal, Self

from pydantic import BaseModel, Field, model_validator

from app.db.models.enums import (
    ConflictStatus,
    ExtractionMethod,
    MetricType,
    SourceDocumentStatus,
    VerificationAction,
    VerificationStatus,
)
from app.schemas.common import DecimalString, ORMModel

#: Why a record in an import batch was not approved.
SkipCode = Literal[
    "status_not_reviewable",
    "already_approved",
    "already_verified",
    "source_tier_unpublishable",
    "source_inactive",
    "competing_value",
    "review_conflict",
    "database_rejected",
]


class AdmissionRecordListRead(ORMModel):
    """One admission record with its natural-key labels and provenance."""

    id: uuid.UUID
    admission_system_id: uuid.UUID
    admission_system_code: str = Field(description="Natural-key admission system code.")
    examination_id: uuid.UUID
    examination_code: str = Field(description="Natural-key examination code.")
    examination_year: int
    college_id: uuid.UUID
    college_code: str = Field(description="Natural-key college code.")
    course_id: uuid.UUID
    course_code: str = Field(description="Natural-key course code.")
    round_code: str
    round_raw_label: str | None
    quota_code: str
    quota_raw_label: str
    category_code: str
    category_raw_label: str
    metric_type: MetricType
    opening_value: DecimalString | None
    closing_value: DecimalString | None
    seat_count: int | None
    extraction_method: ExtractionMethod
    confidence: DecimalString | None
    verification_status: VerificationStatus
    verified_by_id: uuid.UUID | None
    verified_at: datetime | None
    source_document_id: uuid.UUID
    source_url: str = Field(description="URL of the source document this record came from.")
    source_title: str | None = Field(description="Title of the source document, when recorded.")
    source_page: str | None
    source_table_reference: str | None
    natural_key_hash: str
    content_hash: str
    supersedes_id: uuid.UUID | None
    is_synthetic: bool
    created_at: datetime
    updated_at: datetime

    @model_validator(mode="before")
    @classmethod
    def _embed_labels(cls, data: Any) -> Any:
        """Flatten the related codes and the source document into the response."""
        if isinstance(data, dict):
            return data
        document = getattr(data, "source_document", None)
        system = getattr(data, "admission_system", None)
        examination = getattr(data, "examination", None)
        college = getattr(data, "college", None)
        course = getattr(data, "course", None)
        values = {name: getattr(data, name) for name in cls.model_fields if hasattr(data, name)}
        if document is not None:
            values["source_url"] = document.url
            values["source_title"] = document.title
        if system is not None:
            values["admission_system_code"] = system.code
        if examination is not None:
            values["examination_code"] = examination.code
        if college is not None:
            values["college_code"] = college.code
        if course is not None:
            values["course_code"] = course.code
        return values


class AdmissionRecordSourceDocumentRead(ORMModel):
    """The private source document behind a record."""

    id: uuid.UUID
    data_source_id: uuid.UUID
    url: str
    title: str | None
    mime_type: str | None
    content_hash: str | None
    status: SourceDocumentStatus
    fetched_at: datetime | None
    created_at: datetime


class AdmissionRecordVerificationLogRead(ORMModel):
    """One append-only verification decision for a record."""

    id: uuid.UUID
    action: VerificationAction
    previous_status: VerificationStatus | None
    new_status: VerificationStatus | None
    reason: str | None
    actor_id: uuid.UUID | None
    source_document_id: uuid.UUID | None
    details: dict[str, Any]
    created_at: datetime


class AdmissionRecordConflictRead(ORMModel):
    """A data conflict that involves the record."""

    id: uuid.UUID
    natural_key_hash: str
    admission_record_id: uuid.UUID
    conflicting_record_id: uuid.UUID
    status: ConflictStatus
    field_summary: dict[str, Any]
    resolution_note: str | None
    resolved_by_id: uuid.UUID | None
    resolved_at: datetime | None
    created_at: datetime
    updated_at: datetime


class AdmissionRecordDetailRead(AdmissionRecordListRead):
    """Full record for the review screen: raw row, document, logs and conflicts."""

    raw_row: dict[str, Any]
    source_document: AdmissionRecordSourceDocumentRead
    verification_logs: list[AdmissionRecordVerificationLogRead] = Field(
        default_factory=list,
        description="Verification decisions for this record, newest first.",
    )
    conflicts: list[AdmissionRecordConflictRead] = Field(
        default_factory=list,
        description="Data conflicts that involve this record, newest first.",
    )


class AdmissionRecordDecisionRequest(BaseModel):
    """Approve or reject one admission record."""

    action: Literal["approve", "reject"]
    reason: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def _reject_requires_reason(self) -> Self:
        if self.action == "reject" and not (self.reason or "").strip():
            raise ValueError("A reason is required when rejecting an admission record.")
        return self


class AdmissionRecordBulkApproveRequest(BaseModel):
    """Approve every eligible record in one import batch.

    ``dry_run`` defaults to true: a caller must opt in to writing anything.
    """

    batch_id: uuid.UUID = Field(description="batch_id returned by the import endpoint.")
    dry_run: bool = Field(
        default=True,
        description="Report the outcome without writing anything. Must be false to approve.",
    )
    reason: str | None = Field(default=None, max_length=2000)


class AdmissionRecordBulkSkip(BaseModel):
    """One record that a bulk approval did not (or would not) approve."""

    record_id: uuid.UUID
    code: SkipCode
    message: str


class AdmissionRecordBulkApproveResult(BaseModel):
    """Outcome of a bulk approval run over one import batch."""

    batch_id: uuid.UUID
    dry_run: bool
    rows_total: int = Field(description="Records selected through the batch's import logs.")
    approvable: int = Field(description="Records that passed every approval rule.")
    approved: int = Field(description="Records actually approved (0 on a dry run).")
    already_approved: int = Field(description="Selected records that were already approved.")
    skipped: list[AdmissionRecordBulkSkip] = Field(
        description="Every non-approved record with its stable skip code."
    )
