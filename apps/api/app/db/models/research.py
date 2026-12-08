"""Source registry, raw documents, research jobs and verification audit trail."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.models.base import Base, CreatedAtMixin, TimestampMixin, UUIDPrimaryKeyMixin
from app.db.models.enums import (
    CrawlPolicy,
    FetchMethod,
    ResearchJobStatus,
    ResearchStage,
    RobotsDecision,
    SourceDocumentStatus,
    SourceType,
    VerificationAction,
    VerificationStatus,
    enum_type,
)
from app.db.models.lookups import AdmissionSystem
from app.db.models.students import User


class DataSource(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A website or portal the research engine may read, with its policy."""

    __tablename__ = "data_sources"
    __table_args__ = (
        CheckConstraint("reliability_tier BETWEEN 1 AND 3", name="reliability_tier_range"),
        Index("ix_data_sources_admission_system", "admission_system_id"),
    )

    domain: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    base_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    admission_system_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("admission_systems.id", ondelete="RESTRICT"), nullable=True
    )
    source_type: Mapped[SourceType] = mapped_column(
        enum_type(SourceType, name="source_type"), nullable=False
    )
    reliability_tier: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    crawl_policy: Mapped[CrawlPolicy] = mapped_column(
        enum_type(CrawlPolicy, name="crawl_policy"),
        default=CrawlPolicy.ALLOWED,
        nullable=False,
    )
    fetch_method: Mapped[FetchMethod] = mapped_column(
        enum_type(FetchMethod, name="fetch_method"),
        default=FetchMethod.STATIC,
        nullable=False,
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=text("true"), nullable=False
    )
    last_crawled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    admission_system: Mapped[AdmissionSystem | None] = relationship()


class SourceDocument(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A raw fetched or uploaded document kept privately, with its fetch decision."""

    __tablename__ = "source_documents"
    __table_args__ = (
        Index("ix_source_documents_data_source", "data_source_id"),
        Index("ix_source_documents_content_hash", "content_hash"),
        Index("ix_source_documents_status", "status"),
    )

    data_source_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("data_sources.id", ondelete="RESTRICT"), nullable=False
    )
    url: Mapped[str] = mapped_column(Text, nullable=False)
    content_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    mime_type: Mapped[str | None] = mapped_column(String(128), nullable=True)
    title: Mapped[str | None] = mapped_column(Text, nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    http_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    storage_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    file_size_bytes: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    status: Mapped[SourceDocumentStatus] = mapped_column(
        enum_type(SourceDocumentStatus, name="source_document_status"),
        default=SourceDocumentStatus.PENDING,
        nullable=False,
    )
    robots_decision: Mapped[RobotsDecision] = mapped_column(
        enum_type(RobotsDecision, name="robots_decision"),
        default=RobotsDecision.UNKNOWN,
        nullable=False,
    )
    fetched_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)

    data_source: Mapped[DataSource] = relationship()


class ResearchJob(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A bounded, de-duplicated research run with its budgets and retry state."""

    __tablename__ = "research_jobs"
    __table_args__ = (
        Index("ix_research_jobs_dedupe_key", "dedupe_key"),
        Index(
            "ix_research_jobs_system_year_scope",
            "admission_system_id",
            "examination_year",
            "scope",
        ),
        Index("ix_research_jobs_status", "status"),
        CheckConstraint("max_pages > 0", name="max_pages_positive"),
        CheckConstraint("max_depth >= 0", name="max_depth_non_negative"),
        CheckConstraint("max_runtime_seconds > 0", name="max_runtime_positive"),
        CheckConstraint("max_llm_spend_usd >= 0", name="max_llm_spend_non_negative"),
        CheckConstraint("attempts >= 0", name="attempts_non_negative"),
        CheckConstraint("max_attempts > 0", name="max_attempts_positive"),
    )

    admission_system_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("admission_systems.id", ondelete="RESTRICT"), nullable=True
    )
    examination_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    scope: Mapped[str] = mapped_column(String(255), nullable=False)
    dedupe_key: Mapped[str] = mapped_column(String(512), nullable=False)
    stage: Mapped[ResearchStage | None] = mapped_column(
        enum_type(ResearchStage, name="research_stage"), nullable=True
    )
    status: Mapped[ResearchJobStatus] = mapped_column(
        enum_type(ResearchJobStatus, name="research_job_status"),
        default=ResearchJobStatus.QUEUED,
        nullable=False,
    )
    data_source_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("data_sources.id", ondelete="RESTRICT"), nullable=True
    )
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
    )

    max_pages: Mapped[int] = mapped_column(Integer, nullable=False)
    max_depth: Mapped[int] = mapped_column(Integer, nullable=False)
    max_runtime_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    max_llm_spend_usd: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    attempts: Mapped[int] = mapped_column(
        Integer, default=0, server_default=text("0"), nullable=False
    )
    max_attempts: Mapped[int] = mapped_column(
        Integer, default=3, server_default=text("3"), nullable=False
    )
    cooldown_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    stats: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb"), nullable=False
    )

    admission_system: Mapped[AdmissionSystem | None] = relationship()
    data_source: Mapped[DataSource | None] = relationship()
    created_by: Mapped[User | None] = relationship()


class VerificationLog(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """Append-only record of a verification decision, its reason and its actor."""

    __tablename__ = "verification_logs"
    __table_args__ = (
        Index("ix_verification_logs_admission_record", "admission_record_id", "created_at"),
        Index("ix_verification_logs_research_job", "research_job_id", "created_at"),
        Index("ix_verification_logs_source_document", "source_document_id"),
    )

    research_job_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("research_jobs.id", ondelete="RESTRICT"), nullable=True
    )
    source_document_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("source_documents.id", ondelete="RESTRICT"), nullable=True
    )
    admission_record_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("admission_records.id", ondelete="RESTRICT"), nullable=True
    )
    actor_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), nullable=True
    )
    action: Mapped[VerificationAction] = mapped_column(
        enum_type(VerificationAction, name="verification_action"), nullable=False
    )
    previous_status: Mapped[VerificationStatus | None] = mapped_column(
        enum_type(VerificationStatus, name="verification_status"), nullable=True
    )
    new_status: Mapped[VerificationStatus | None] = mapped_column(
        enum_type(VerificationStatus, name="verification_status"), nullable=True
    )
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    details: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb"), nullable=False
    )

    research_job: Mapped[ResearchJob | None] = relationship()
    source_document: Mapped[SourceDocument | None] = relationship()
    actor: Mapped[User | None] = relationship()


class ApiUsageLog(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """Metered call to a search, LLM or other paid provider."""

    __tablename__ = "api_usage_logs"
    __table_args__ = (
        Index("ix_api_usage_logs_provider_created", "provider", "created_at"),
        Index("ix_api_usage_logs_research_job", "research_job_id"),
        CheckConstraint("cost_usd IS NULL OR cost_usd >= 0", name="cost_non_negative"),
    )

    provider: Mapped[str] = mapped_column(String(64), nullable=False)
    operation: Mapped[str] = mapped_column(String(128), nullable=False)
    model: Mapped[str | None] = mapped_column(String(128), nullable=True)
    research_job_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("research_jobs.id", ondelete="RESTRICT"), nullable=True
    )
    request_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    prompt_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    completion_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    total_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 6), nullable=True)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status_code: Mapped[int | None] = mapped_column(Integer, nullable=True)
