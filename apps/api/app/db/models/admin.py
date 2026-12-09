"""Admin audit trail, conflicts, coverage gaps and coverage snapshots."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.models.base import Base, CreatedAtMixin, TimestampMixin, UUIDPrimaryKeyMixin
from app.db.models.enums import ConflictStatus, DataGapStatus, enum_type


class AdminAuditLog(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """Append-only record of an action taken in the admin dashboard."""

    __tablename__ = "admin_audit_logs"
    __table_args__ = (
        Index("ix_admin_audit_logs_actor_created", "actor_id", "created_at"),
        Index("ix_admin_audit_logs_entity", "entity_type", "entity_id"),
    )

    actor_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
    )
    action: Mapped[str] = mapped_column(String(128), nullable=False)
    entity_type: Mapped[str | None] = mapped_column(String(64), nullable=True)
    entity_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    before_state: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    after_state: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    request_id: Mapped[str | None] = mapped_column(String(128), nullable=True)


class DataConflict(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Two sourced records with the same natural key but different values."""

    __tablename__ = "data_conflicts"
    __table_args__ = (
        UniqueConstraint("admission_record_id", "conflicting_record_id"),
        CheckConstraint("admission_record_id <> conflicting_record_id", name="records_differ"),
        Index("ix_data_conflicts_natural_key_hash", "natural_key_hash"),
        Index("ix_data_conflicts_status", "status"),
    )

    natural_key_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    admission_record_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("admission_records.id", ondelete="RESTRICT"), nullable=False
    )
    conflicting_record_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("admission_records.id", ondelete="RESTRICT"), nullable=False
    )
    field_summary: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb"), nullable=False
    )
    status: Mapped[ConflictStatus] = mapped_column(
        enum_type(ConflictStatus, name="conflict_status"),
        default=ConflictStatus.OPEN,
        nullable=False,
    )
    resolution_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    resolved_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class DataGap(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Missing or outdated coverage that the research engine should fill."""

    __tablename__ = "data_gaps"
    __table_args__ = (
        Index(
            "ix_data_gaps_system_year_status", "admission_system_id", "examination_year", "status"
        ),
        Index("ix_data_gaps_college_course", "college_id", "course_id"),
    )

    admission_system_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("admission_systems.id", ondelete="RESTRICT"), nullable=True
    )
    examination_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    college_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("colleges.id", ondelete="RESTRICT"), nullable=True
    )
    course_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("courses.id", ondelete="RESTRICT"), nullable=True
    )
    scope: Mapped[str] = mapped_column(String(255), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[DataGapStatus] = mapped_column(
        enum_type(DataGapStatus, name="data_gap_status"),
        default=DataGapStatus.OPEN,
        nullable=False,
    )
    research_job_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("research_jobs.id", ondelete="RESTRICT"), nullable=True
    )
    details: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb"), nullable=False
    )
    detected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class CoverageSnapshot(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """Verified-record count against the expected set for one coverage cell."""

    __tablename__ = "coverage_snapshots"
    __table_args__ = (
        Index("ix_coverage_snapshots_created_at", "created_at"),
        Index(
            "ix_coverage_snapshots_system_year",
            "admission_system_id",
            "examination_year",
        ),
        CheckConstraint("verified_count >= 0", name="verified_count_non_negative"),
        CheckConstraint(
            "expected_count IS NULL OR expected_count >= 0",
            name="expected_count_non_negative",
        ),
        CheckConstraint(
            "coverage_ratio IS NULL OR (coverage_ratio >= 0 AND coverage_ratio <= 1)",
            name="coverage_ratio_range",
        ),
    )

    admission_system_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("admission_systems.id", ondelete="RESTRICT"), nullable=True
    )
    state: Mapped[str | None] = mapped_column(String(128), nullable=True)
    college_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("colleges.id", ondelete="RESTRICT"), nullable=True
    )
    course_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("courses.id", ondelete="RESTRICT"), nullable=True
    )
    examination_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    verified_count: Mapped[int] = mapped_column(Integer, nullable=False)
    expected_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    coverage_ratio: Mapped[Decimal | None] = mapped_column(Numeric(5, 4), nullable=True)
    details: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb"), nullable=False
    )
