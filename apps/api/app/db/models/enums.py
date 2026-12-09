"""Enumerations shared by the database models.

Every enum is a PostgreSQL native enum type in the database. The Python member
name may differ from the stored value (``PENDING_REVIEW`` vs ``pending_review``);
``enum_type`` always stores and validates member values.
"""

from __future__ import annotations

from enum import StrEnum

from sqlalchemy import Enum as SAEnum


class MetricType(StrEnum):
    """What an admission number measures, and therefore how it is compared.

    Ranks are lower-is-better. Marks, percentiles and scores are
    higher-is-better. Records are only ever compared when the metric type, the
    admission system, category, quota and round all match.
    """

    TNEA_CUTOFF_MARK = "TNEA_CUTOFF_MARK"
    JEE_MAIN_PERCENTILE = "JEE_MAIN_PERCENTILE"
    JEE_MAIN_RANK = "JEE_MAIN_RANK"
    JEE_ADVANCED_RANK = "JEE_ADVANCED_RANK"
    JOSAA_CLOSING_RANK = "JOSAA_CLOSING_RANK"
    SRMJEEE_RANK = "SRMJEEE_RANK"
    VITEEE_RANK = "VITEEE_RANK"
    NEET_SCORE = "NEET_SCORE"
    NEET_AIR = "NEET_AIR"
    NEET_CATEGORY_RANK = "NEET_CATEGORY_RANK"
    MCC_CLOSING_RANK = "MCC_CLOSING_RANK"
    STATE_COUNSELLING_RANK = "STATE_COUNSELLING_RANK"


class VerificationStatus(StrEnum):
    """Review state of a sourced data row; students only see the verified ones."""

    PENDING_REVIEW = "pending_review"
    AUTO_VERIFIED = "auto_verified"
    APPROVED = "approved"
    REJECTED = "rejected"
    SUPERSEDED = "superseded"


class ExtractionMethod(StrEnum):
    """How a row was read out of its source document."""

    MANUAL = "manual"
    TABLE_PARSER = "table_parser"
    LLM = "llm"


class UserRole(StrEnum):
    """Role attached to an account."""

    STUDENT = "student"
    ADMIN = "admin"
    REVIEWER = "reviewer"


class SourceType(StrEnum):
    """Reliability category of a website in the source registry."""

    OFFICIAL_AUTHORITY = "official_authority"
    INSTITUTION = "institution"
    SECONDARY = "secondary"


class FetchMethod(StrEnum):
    """Allowed way of fetching a source."""

    STATIC = "static"
    PLAYWRIGHT = "playwright"


class CrawlPolicy(StrEnum):
    """Whether automated collection from a source is allowed."""

    ALLOWED = "allowed"
    MANUAL_ONLY = "manual_only"
    BLOCKED = "blocked"


class RobotsDecision(StrEnum):
    """robots.txt outcome recorded for a fetched document."""

    ALLOWED = "allowed"
    DISALLOWED = "disallowed"
    UNKNOWN = "unknown"


class SourceDocumentStatus(StrEnum):
    """Processing state of a raw source document."""

    PENDING = "pending"
    FETCHED = "fetched"
    FAILED = "failed"
    NEEDS_OCR = "needs_ocr"
    SKIPPED = "skipped"


class ResearchJobStatus(StrEnum):
    """Lifecycle of a bounded research job."""

    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ResearchStage(StrEnum):
    """Stages of the research pipeline."""

    DISCOVER = "discover"
    FETCH = "fetch"
    EXTRACT = "extract"
    NORMALISE = "normalise"
    VALIDATE = "validate"
    VERIFY = "verify"
    REVIEW = "review"
    PUBLISH = "publish"


class VerificationAction(StrEnum):
    """Decision recorded in the verification log."""

    APPROVE = "approve"
    REJECT = "reject"
    EDIT_AND_APPROVE = "edit_and_approve"
    AUTO_VERIFY = "auto_verify"
    SUPERSEDE = "supersede"
    FLAG_CONFLICT = "flag_conflict"
    IMPORT = "import"


class ConflictStatus(StrEnum):
    """Workflow state of a data conflict."""

    OPEN = "open"
    RESOLVED = "resolved"
    IGNORED = "ignored"


class DataGapStatus(StrEnum):
    """Workflow state of a known coverage gap."""

    OPEN = "open"
    QUEUED = "queued"
    RESOLVED = "resolved"
    IGNORED = "ignored"


class TrackerItemStatus(StrEnum):
    """Student-managed state of a counselling tracker item."""

    UPCOMING = "upcoming"
    IN_PROGRESS = "in_progress"
    COMPLETED = "completed"
    MISSED = "missed"


class FeeType(StrEnum):
    """Kind of fee stored in a fee structure row."""

    TUITION = "tuition"
    HOSTEL = "hostel"
    OTHER = "other"


def _enum_values(enum_class: type[StrEnum]) -> list[str]:
    return [member.value for member in enum_class]


def enum_type(enum_class: type[StrEnum], *, name: str) -> SAEnum:
    """Build the PostgreSQL enum type used by a column.

    ``name`` is the database type name and must match the one created in the
    Alembic migration.
    """
    return SAEnum(
        enum_class,
        name=name,
        native_enum=True,
        values_callable=_enum_values,
        validate_strings=True,
    )
