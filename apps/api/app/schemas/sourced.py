"""Schemas for sourced, versioned rows: fees, eligibility rules and rounds.

Money, confidence and other ``Decimal`` columns are serialised as JSON strings
(see :mod:`app.schemas.common`), consistently across public and admin views.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal, Self

from pydantic import BaseModel, Field, model_validator

from app.db.models.enums import ExtractionMethod, FeeType, VerificationStatus
from app.schemas.common import DecimalString, FeeAmount, ORMModel, reject_explicit_nulls

YEAR_GE = 1900
YEAR_LE = 2200
CURRENCY_PATTERN = r"^[A-Z]{3}$"


class SourcedPublicRead(ORMModel):
    """A sourced row that also embeds its source document's URL and title.

    ``source_document_id`` alone is not resolvable by a student, so the document
    is joined through the ORM relationship and its URL and title are flattened
    into the response.
    """

    source_url: str | None = Field(
        default=None, description="URL of the source document this row came from."
    )
    source_title: str | None = Field(
        default=None, description="Title of the source document, when recorded."
    )

    @model_validator(mode="before")
    @classmethod
    def _embed_source_document(cls, data: Any) -> Any:
        if isinstance(data, dict):
            return data
        document = getattr(data, "source_document", None)
        if document is None:
            return data
        values = {name: getattr(data, name) for name in cls.model_fields if hasattr(data, name)}
        values["source_url"] = document.url
        values["source_title"] = document.title
        return values


class FeePublicRead(SourcedPublicRead):
    """A verified fee row as shown to students."""

    id: uuid.UUID
    college_id: uuid.UUID
    campus_id: uuid.UUID | None
    course_id: uuid.UUID | None
    admission_system_id: uuid.UUID | None
    academic_year: int
    fee_type: FeeType
    amount: DecimalString
    currency: str
    raw_label: str | None
    source_document_id: uuid.UUID
    source_page: str | None
    extraction_method: ExtractionMethod
    confidence: DecimalString | None
    verification_status: VerificationStatus
    verified_at: datetime | None


class FeeAdminRead(FeePublicRead):
    """Full fee row for the admin dashboard, including versioning metadata."""

    verified_by_id: uuid.UUID | None
    supersedes_id: uuid.UUID | None
    raw_row: dict[str, Any]
    created_at: datetime
    updated_at: datetime


class FeeCreate(BaseModel):
    """A new sourced fee row; it is always created as ``pending_review``."""

    college_id: uuid.UUID
    campus_id: uuid.UUID | None = None
    course_id: uuid.UUID | None = None
    admission_system_id: uuid.UUID | None = None
    academic_year: int = Field(ge=YEAR_GE, le=YEAR_LE)
    fee_type: FeeType
    amount: FeeAmount
    currency: str = Field(default="INR", pattern=CURRENCY_PATTERN)
    raw_label: str | None = Field(default=None, max_length=255)
    source_document_id: uuid.UUID
    source_page: str | None = Field(default=None, max_length=64)
    extraction_method: ExtractionMethod = ExtractionMethod.MANUAL
    confidence: Decimal | None = Field(default=None, ge=0, le=1)


class FeeUpdate(BaseModel):
    """Fields to change; supplying any creates a new version of the row."""

    college_id: uuid.UUID | None = None
    campus_id: uuid.UUID | None = None
    course_id: uuid.UUID | None = None
    admission_system_id: uuid.UUID | None = None
    academic_year: int | None = Field(default=None, ge=YEAR_GE, le=YEAR_LE)
    fee_type: FeeType | None = None
    amount: FeeAmount | None = None
    currency: str | None = Field(default=None, pattern=CURRENCY_PATTERN)
    raw_label: str | None = Field(default=None, max_length=255)
    source_document_id: uuid.UUID | None = None
    source_page: str | None = Field(default=None, max_length=64)
    extraction_method: ExtractionMethod | None = None
    confidence: Decimal | None = Field(default=None, ge=0, le=1)


class EligibilityRulePublicRead(SourcedPublicRead):
    """A verified eligibility rule as shown to students."""

    id: uuid.UUID
    admission_system_id: uuid.UUID
    examination_year: int
    college_id: uuid.UUID | None
    course_id: uuid.UUID | None
    rule_code: str
    description: str | None
    rule_value: dict[str, Any]
    source_document_id: uuid.UUID
    source_page: str | None
    extraction_method: ExtractionMethod
    confidence: DecimalString | None
    verification_status: VerificationStatus
    verified_at: datetime | None


class EligibilityRuleAdminRead(EligibilityRulePublicRead):
    """Full eligibility rule for the admin dashboard."""

    verified_by_id: uuid.UUID | None
    supersedes_id: uuid.UUID | None
    raw_row: dict[str, Any]
    created_at: datetime
    updated_at: datetime


class EligibilityRuleCreate(BaseModel):
    """A new sourced eligibility rule; always created as ``pending_review``."""

    admission_system_id: uuid.UUID
    examination_year: int = Field(ge=YEAR_GE, le=YEAR_LE)
    college_id: uuid.UUID | None = None
    course_id: uuid.UUID | None = None
    rule_code: str = Field(min_length=1, max_length=64)
    description: str | None = None
    rule_value: dict[str, Any] = Field(default_factory=dict)
    source_document_id: uuid.UUID
    source_page: str | None = Field(default=None, max_length=64)
    extraction_method: ExtractionMethod = ExtractionMethod.MANUAL
    confidence: Decimal | None = Field(default=None, ge=0, le=1)


class EligibilityRuleUpdate(BaseModel):
    """Fields to change; supplying any creates a new version of the row."""

    admission_system_id: uuid.UUID | None = None
    examination_year: int | None = Field(default=None, ge=YEAR_GE, le=YEAR_LE)
    college_id: uuid.UUID | None = None
    course_id: uuid.UUID | None = None
    rule_code: str | None = Field(default=None, min_length=1, max_length=64)
    description: str | None = None
    rule_value: dict[str, Any] | None = None
    source_document_id: uuid.UUID | None = None
    source_page: str | None = Field(default=None, max_length=64)
    extraction_method: ExtractionMethod | None = None
    confidence: Decimal | None = Field(default=None, ge=0, le=1)

    @model_validator(mode="after")
    def _reject_null_required_columns(self) -> Self:
        reject_explicit_nulls(
            self,
            (
                "admission_system_id",
                "examination_year",
                "rule_code",
                "rule_value",
                "source_document_id",
                "extraction_method",
            ),
        )
        return self


class CounsellingRoundPublicRead(SourcedPublicRead):
    """A verified counselling round as shown to students."""

    id: uuid.UUID
    admission_system_id: uuid.UUID
    examination_year: int
    round_code: str
    round_name: str | None
    counselling_authority: str | None
    starts_at: datetime | None
    ends_at: datetime | None
    details: dict[str, Any]
    source_document_id: uuid.UUID
    verification_status: VerificationStatus
    verified_at: datetime | None


class CounsellingRoundAdminRead(CounsellingRoundPublicRead):
    """Full counselling round for the admin dashboard."""

    verified_by_id: uuid.UUID | None
    supersedes_id: uuid.UUID | None
    raw_row: dict[str, Any]
    created_at: datetime
    updated_at: datetime


class CounsellingRoundCreate(BaseModel):
    """A new sourced counselling round; always created as ``pending_review``."""

    admission_system_id: uuid.UUID
    examination_year: int = Field(ge=YEAR_GE, le=YEAR_LE)
    round_code: str = Field(min_length=1, max_length=64)
    round_name: str | None = Field(default=None, max_length=255)
    counselling_authority: str | None = Field(default=None, max_length=255)
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    details: dict[str, Any] = Field(default_factory=dict)
    source_document_id: uuid.UUID


class CounsellingRoundUpdate(BaseModel):
    """Fields to change; supplying any creates a new version of the row."""

    admission_system_id: uuid.UUID | None = None
    examination_year: int | None = Field(default=None, ge=YEAR_GE, le=YEAR_LE)
    round_code: str | None = Field(default=None, min_length=1, max_length=64)
    round_name: str | None = Field(default=None, max_length=255)
    counselling_authority: str | None = Field(default=None, max_length=255)
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    details: dict[str, Any] | None = None
    source_document_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def _reject_null_required_columns(self) -> Self:
        reject_explicit_nulls(
            self,
            (
                "admission_system_id",
                "examination_year",
                "round_code",
                "details",
                "source_document_id",
            ),
        )
        return self


class DecisionRequest(BaseModel):
    """Approve or reject one sourced row."""

    action: Literal["approve", "reject"]
    reason: str | None = Field(default=None, max_length=2000)
