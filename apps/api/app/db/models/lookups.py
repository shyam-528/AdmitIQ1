"""Admission-system, college, campus, course and normalisation lookups."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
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

from app.db.models.base import (
    Base,
    SourceTrackedMixin,
    TimestampMixin,
    UUIDPrimaryKeyMixin,
)


class AdmissionSystem(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """An admission pathway such as TNEA, JEE (JoSAA), SRMJEEE, VITEEE or NEET."""

    __tablename__ = "admission_systems"

    code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    official_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=text("true"), nullable=False
    )

    examinations: Mapped[list[Examination]] = relationship(back_populates="admission_system")


class Examination(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A named entrance examination run by an admission system."""

    __tablename__ = "examinations"
    __table_args__ = (UniqueConstraint("admission_system_id", "code"),)

    admission_system_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("admission_systems.id", ondelete="RESTRICT"), nullable=False
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    conducting_body: Mapped[str | None] = mapped_column(String(255), nullable=True)
    official_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=text("true"), nullable=False
    )

    admission_system: Mapped[AdmissionSystem] = relationship(back_populates="examinations")


class College(UUIDPrimaryKeyMixin, SourceTrackedMixin, TimestampMixin, Base):
    """An institution students can apply to."""

    __tablename__ = "colleges"

    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    short_name: Mapped[str | None] = mapped_column(String(64), nullable=True)
    website: Mapped[str | None] = mapped_column(Text, nullable=True)
    ownership: Mapped[str | None] = mapped_column(String(64), nullable=True)
    accreditation: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=text("true"), nullable=False
    )
    is_synthetic: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false"), nullable=False
    )

    campuses: Mapped[list[Campus]] = relationship(back_populates="college")
    courses: Mapped[list[Course]] = relationship(back_populates="college")
    aliases: Mapped[list[CollegeAlias]] = relationship(back_populates="college")


class Campus(UUIDPrimaryKeyMixin, SourceTrackedMixin, TimestampMixin, Base):
    """A campus of a college, with its own location and facilities.

    ``facilities`` is NULL when not verified and an empty list when verified to
    have none.
    """

    __tablename__ = "campuses"
    __table_args__ = (UniqueConstraint("college_id", "code"),)

    college_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("colleges.id", ondelete="RESTRICT"), nullable=False
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    address_line: Mapped[str | None] = mapped_column(Text, nullable=True)
    city: Mapped[str | None] = mapped_column(String(128), nullable=True)
    district: Mapped[str | None] = mapped_column(String(128), nullable=True)
    state: Mapped[str | None] = mapped_column(String(128), nullable=True)
    pincode: Mapped[str | None] = mapped_column(String(12), nullable=True)
    latitude: Mapped[Decimal | None] = mapped_column(Numeric(9, 6), nullable=True)
    longitude: Mapped[Decimal | None] = mapped_column(Numeric(9, 6), nullable=True)
    hostel_available: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    facilities: Mapped[list[str] | None] = mapped_column(JSONB, nullable=True)
    is_synthetic: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false"), nullable=False
    )

    college: Mapped[College] = relationship(back_populates="campuses")
    courses: Mapped[list[Course]] = relationship(back_populates="campus")


class Course(UUIDPrimaryKeyMixin, SourceTrackedMixin, TimestampMixin, Base):
    """A programme offered by a college campus."""

    __tablename__ = "courses"
    __table_args__ = (UniqueConstraint("college_id", "code"),)

    college_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("colleges.id", ondelete="RESTRICT"), nullable=False
    )
    campus_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("campuses.id", ondelete="RESTRICT"), nullable=True
    )
    branch_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("branch_taxonomy.id", ondelete="RESTRICT"), nullable=True
    )
    admission_system_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("admission_systems.id", ondelete="RESTRICT"), nullable=True
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    degree_level: Mapped[str | None] = mapped_column(String(32), nullable=True)
    duration_years: Mapped[Decimal | None] = mapped_column(Numeric(3, 1), nullable=True)
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=text("true"), nullable=False
    )
    is_synthetic: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false"), nullable=False
    )

    college: Mapped[College] = relationship(back_populates="courses")
    campus: Mapped[Campus | None] = relationship(back_populates="courses")
    branch: Mapped[BranchTaxonomy | None] = relationship()


class BranchTaxonomy(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Canonical branch/programme hierarchy used to normalise raw branch names."""

    __tablename__ = "branch_taxonomy"

    code: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("branch_taxonomy.id", ondelete="RESTRICT"), nullable=True
    )
    level: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"), nullable=False)
    aliases: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb"), nullable=False
    )
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=text("true"), nullable=False
    )


class CategoryCode(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Normalised category code for one admission system, with raw aliases."""

    __tablename__ = "category_codes"
    __table_args__ = (UniqueConstraint("admission_system_id", "code"),)

    admission_system_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("admission_systems.id", ondelete="RESTRICT"), nullable=False
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    canonical_label: Mapped[str] = mapped_column(String(255), nullable=False)
    aliases: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb"), nullable=False
    )
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=text("true"), nullable=False
    )
    # Codes read from an official document stay flagged until the owner confirms
    # them; the source columns record where the code and label came from.
    needs_verification: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=text("true"), nullable=False
    )
    source_document_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("source_documents.id", ondelete="RESTRICT"), nullable=True
    )
    source_page: Mapped[str | None] = mapped_column(String(64), nullable=True)


class QuotaCode(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Normalised quota code for one admission system, with raw aliases."""

    __tablename__ = "quota_codes"
    __table_args__ = (UniqueConstraint("admission_system_id", "code"),)

    admission_system_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("admission_systems.id", ondelete="RESTRICT"), nullable=False
    )
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    canonical_label: Mapped[str] = mapped_column(String(255), nullable=False)
    aliases: Mapped[list[str]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb"), nullable=False
    )
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=text("true"), nullable=False
    )
    needs_verification: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=text("true"), nullable=False
    )
    source_document_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("source_documents.id", ondelete="RESTRICT"), nullable=True
    )
    source_page: Mapped[str | None] = mapped_column(String(64), nullable=True)


class CollegeAlias(UUIDPrimaryKeyMixin, Base):
    """Raw college name seen in a source, mapped to the canonical college."""

    __tablename__ = "college_aliases"
    __table_args__ = (
        UniqueConstraint("college_id", "alias"),
        Index("ix_college_aliases_alias", "alias"),
    )

    college_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("colleges.id", ondelete="CASCADE"), nullable=False
    )
    alias: Mapped[str] = mapped_column(String(255), nullable=False)
    source: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_verified: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false"), nullable=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )

    college: Mapped[College] = relationship(back_populates="aliases")


class PlacementStatistics(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A placement figure as published by the institution, with year and source."""

    __tablename__ = "placement_statistics"
    __table_args__ = (Index("ix_placement_statistics_college_year", "college_id", "year"),)

    college_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("colleges.id", ondelete="RESTRICT"), nullable=False
    )
    course_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("courses.id", ondelete="RESTRICT"), nullable=True
    )
    year: Mapped[int] = mapped_column(Integer, nullable=False)
    statistic: Mapped[str] = mapped_column(String(64), nullable=False)
    value: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    unit: Mapped[str | None] = mapped_column(String(32), nullable=True)
    source_document_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("source_documents.id", ondelete="RESTRICT"), nullable=False
    )
    last_verified_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    is_synthetic: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false"), nullable=False
    )
    extra: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
