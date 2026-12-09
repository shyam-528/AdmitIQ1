"""Versioned, sourced admission data: records, seats, fees, rules and rounds."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.db.models.enums import (
    ExtractionMethod,
    FeeType,
    MetricType,
    VerificationStatus,
    enum_type,
)
from app.db.models.lookups import (
    AdmissionSystem,
    Campus,
    CategoryCode,
    College,
    Course,
    Examination,
    QuotaCode,
)
from app.db.models.research import SourceDocument
from app.db.models.students import User


class VerificationColumnsMixin:
    """Shared review, provenance and versioning columns for sourced data rows."""

    verification_status: Mapped[VerificationStatus] = mapped_column(
        enum_type(VerificationStatus, name="verification_status"),
        default=VerificationStatus.PENDING_REVIEW,
        nullable=False,
    )
    verified_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
    )
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    raw_row: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb"), nullable=False
    )
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)


class AdmissionRecord(UUIDPrimaryKeyMixin, VerificationColumnsMixin, TimestampMixin, Base):
    """One sourced cutoff/rank/score row, versioned and never overwritten.

    The natural key is (system, examination year, round, quota, category,
    college, course, metric type). ``natural_key_hash`` stores its SHA-256 and
    ``content_hash`` stores the SHA-256 of the key plus the measured values, so
    identical imports can be de-duplicated while conflicting values from
    different sources stay side by side for an admin to resolve.
    """

    __tablename__ = "admission_records"
    __table_args__ = (
        UniqueConstraint(
            "natural_key_hash",
            "content_hash",
            "source_document_id",
            name="uq_admission_records_natural_content_source",
        ),
        Index(
            "ix_admission_records_natural_key",
            "admission_system_id",
            "examination_year",
            "round_code",
            "quota_code",
            "category_code",
            "college_id",
            "course_id",
            "metric_type",
        ),
        Index("ix_admission_records_content_hash", "content_hash"),
        Index("ix_admission_records_verification_status", "verification_status"),
        Index("ix_admission_records_source_document", "source_document_id"),
        Index("ix_admission_records_college_course", "college_id", "course_id"),
        CheckConstraint(
            "confidence IS NULL OR (confidence >= 0 AND confidence <= 1)",
            name="confidence_range",
        ),
        CheckConstraint("seat_count IS NULL OR seat_count >= 0", name="seat_count_non_negative"),
    )

    admission_system_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("admission_systems.id", ondelete="RESTRICT"), nullable=False
    )
    examination_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("examinations.id", ondelete="RESTRICT"), nullable=False
    )
    examination_year: Mapped[int] = mapped_column(Integer, nullable=False)

    college_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("colleges.id", ondelete="RESTRICT"), nullable=False
    )
    campus_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("campuses.id", ondelete="RESTRICT"), nullable=True
    )
    course_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("courses.id", ondelete="RESTRICT"), nullable=False
    )

    counselling_round_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("counselling_rounds.id", ondelete="RESTRICT"), nullable=True
    )
    round_code: Mapped[str] = mapped_column(String(64), nullable=False)
    round_raw_label: Mapped[str | None] = mapped_column(String(255), nullable=True)

    quota_code_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("quota_codes.id", ondelete="RESTRICT"), nullable=True
    )
    quota_code: Mapped[str] = mapped_column(String(64), nullable=False)
    quota_raw_label: Mapped[str] = mapped_column(String(255), nullable=False)

    category_code_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("category_codes.id", ondelete="RESTRICT"), nullable=True
    )
    category_code: Mapped[str] = mapped_column(String(64), nullable=False)
    category_raw_label: Mapped[str] = mapped_column(String(255), nullable=False)

    metric_type: Mapped[MetricType] = mapped_column(
        enum_type(MetricType, name="metric_type"), nullable=False
    )
    opening_value: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    closing_value: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    seat_count: Mapped[int | None] = mapped_column(Integer, nullable=True)

    source_document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("source_documents.id", ondelete="RESTRICT"), nullable=False
    )
    source_page: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source_table_reference: Mapped[str | None] = mapped_column(String(255), nullable=True)

    extraction_method: Mapped[ExtractionMethod] = mapped_column(
        enum_type(ExtractionMethod, name="extraction_method"), nullable=False
    )
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(5, 4), nullable=True)

    supersedes_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("admission_records.id", ondelete="RESTRICT"), nullable=True
    )
    natural_key_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    is_synthetic: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false"), nullable=False
    )
    # Required: every sourced row carries its raw source row, with no empty default.
    raw_row: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)

    admission_system: Mapped[AdmissionSystem] = relationship()
    examination: Mapped[Examination] = relationship()
    college: Mapped[College] = relationship()
    campus: Mapped[Campus | None] = relationship()
    course: Mapped[Course] = relationship()
    category: Mapped[CategoryCode | None] = relationship()
    quota: Mapped[QuotaCode | None] = relationship()
    source_document: Mapped[SourceDocument] = relationship()
    verified_by: Mapped[User | None] = relationship()


class SeatMatrix(UUIDPrimaryKeyMixin, VerificationColumnsMixin, TimestampMixin, Base):
    """Seats offered per system, year, round, quota, category, college and course."""

    __tablename__ = "seat_matrices"
    __table_args__ = (
        Index(
            "ix_seat_matrices_lookup",
            "admission_system_id",
            "examination_year",
            "round_code",
            "quota_code",
            "category_code",
            "college_id",
            "course_id",
        ),
        Index("ix_seat_matrices_verification_status", "verification_status"),
        CheckConstraint("seat_count >= 0", name="seat_count_non_negative"),
    )

    admission_system_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("admission_systems.id", ondelete="RESTRICT"), nullable=False
    )
    examination_year: Mapped[int] = mapped_column(Integer, nullable=False)
    college_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("colleges.id", ondelete="RESTRICT"), nullable=False
    )
    campus_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("campuses.id", ondelete="RESTRICT"), nullable=True
    )
    course_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("courses.id", ondelete="RESTRICT"), nullable=False
    )
    round_code: Mapped[str] = mapped_column(String(64), nullable=False)
    quota_code: Mapped[str] = mapped_column(String(64), nullable=False)
    quota_raw_label: Mapped[str] = mapped_column(String(255), nullable=False)
    category_code: Mapped[str] = mapped_column(String(64), nullable=False)
    category_raw_label: Mapped[str] = mapped_column(String(255), nullable=False)
    seat_count: Mapped[int] = mapped_column(Integer, nullable=False)
    source_document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("source_documents.id", ondelete="RESTRICT"), nullable=False
    )
    source_page: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source_table_reference: Mapped[str | None] = mapped_column(String(255), nullable=True)
    extraction_method: Mapped[ExtractionMethod] = mapped_column(
        enum_type(ExtractionMethod, name="extraction_method"), nullable=False
    )
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(5, 4), nullable=True)
    supersedes_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("seat_matrices.id", ondelete="RESTRICT"), nullable=True
    )
    is_synthetic: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false"), nullable=False
    )


class FeeStructure(UUIDPrimaryKeyMixin, VerificationColumnsMixin, TimestampMixin, Base):
    """A fee amount for a college/course in an academic year, versioned in place."""

    __tablename__ = "fee_structures"
    __table_args__ = (
        Index("ix_fee_structures_college_year", "college_id", "academic_year", "fee_type"),
        Index("ix_fee_structures_verification_status", "verification_status"),
        CheckConstraint("amount >= 0", name="amount_non_negative"),
    )

    college_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("colleges.id", ondelete="RESTRICT"), nullable=False
    )
    campus_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("campuses.id", ondelete="RESTRICT"), nullable=True
    )
    course_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("courses.id", ondelete="RESTRICT"), nullable=True
    )
    admission_system_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("admission_systems.id", ondelete="RESTRICT"), nullable=True
    )
    academic_year: Mapped[int] = mapped_column(Integer, nullable=False)
    fee_type: Mapped[FeeType] = mapped_column(enum_type(FeeType, name="fee_type"), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    currency: Mapped[str] = mapped_column(
        String(3), default="INR", server_default=text("'INR'"), nullable=False
    )
    raw_label: Mapped[str | None] = mapped_column(String(255), nullable=True)
    source_document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("source_documents.id", ondelete="RESTRICT"), nullable=False
    )
    source_page: Mapped[str | None] = mapped_column(String(64), nullable=True)
    extraction_method: Mapped[ExtractionMethod] = mapped_column(
        enum_type(ExtractionMethod, name="extraction_method"), nullable=False
    )
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(5, 4), nullable=True)
    supersedes_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("fee_structures.id", ondelete="RESTRICT"), nullable=True
    )
    is_synthetic: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false"), nullable=False
    )

    source_document: Mapped[SourceDocument] = relationship(lazy="joined")


class EligibilityRule(UUIDPrimaryKeyMixin, VerificationColumnsMixin, TimestampMixin, Base):
    """A versioned eligibility rule from an official notification."""

    __tablename__ = "eligibility_rules"
    __table_args__ = (
        Index(
            "ix_eligibility_rules_system_year",
            "admission_system_id",
            "examination_year",
            "rule_code",
        ),
        Index("ix_eligibility_rules_verification_status", "verification_status"),
    )

    admission_system_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("admission_systems.id", ondelete="RESTRICT"), nullable=False
    )
    examination_year: Mapped[int] = mapped_column(Integer, nullable=False)
    college_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("colleges.id", ondelete="RESTRICT"), nullable=True
    )
    course_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("courses.id", ondelete="RESTRICT"), nullable=True
    )
    rule_code: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    rule_value: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb"), nullable=False
    )
    source_document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("source_documents.id", ondelete="RESTRICT"), nullable=False
    )
    source_page: Mapped[str | None] = mapped_column(String(64), nullable=True)
    extraction_method: Mapped[ExtractionMethod] = mapped_column(
        enum_type(ExtractionMethod, name="extraction_method"), nullable=False
    )
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(5, 4), nullable=True)
    supersedes_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("eligibility_rules.id", ondelete="RESTRICT"), nullable=True
    )
    is_synthetic: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false"), nullable=False
    )

    source_document: Mapped[SourceDocument] = relationship(lazy="joined")


class CounsellingRound(UUIDPrimaryKeyMixin, VerificationColumnsMixin, TimestampMixin, Base):
    """A counselling round with its dates, versioned when official dates change.

    Versions coexist: a corrected round is inserted while the superseded row
    is kept, so the natural key is looked up through
    ``ix_counselling_rounds_system_year`` rather than a unique constraint.
    """

    __tablename__ = "counselling_rounds"
    __table_args__ = (
        Index(
            "ix_counselling_rounds_system_year",
            "admission_system_id",
            "examination_year",
        ),
        Index("ix_counselling_rounds_verification_status", "verification_status"),
    )

    admission_system_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("admission_systems.id", ondelete="RESTRICT"), nullable=False
    )
    examination_year: Mapped[int] = mapped_column(Integer, nullable=False)
    round_code: Mapped[str] = mapped_column(String(64), nullable=False)
    round_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    counselling_authority: Mapped[str | None] = mapped_column(String(255), nullable=True)
    starts_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    details: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb"), nullable=False
    )
    source_document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("source_documents.id", ondelete="RESTRICT"), nullable=False
    )
    supersedes_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("counselling_rounds.id", ondelete="RESTRICT"), nullable=True
    )
    is_synthetic: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false"), nullable=False
    )

    source_document: Mapped[SourceDocument] = relationship(lazy="joined")
