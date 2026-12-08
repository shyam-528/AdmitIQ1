"""Accounts, student profiles, saved colleges/predictions and counselling tracker."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin
from app.db.models.enums import TrackerItemStatus, UserRole, enum_type
from app.db.models.lookups import College


class User(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """An account identified by an external subject id from the auth provider.

    Supabase Auth (email + password) is the chosen provider, but nothing here is
    Supabase-specific: an adapter maps a verified provider subject to
    ``external_subject_id``.
    """

    __tablename__ = "users"

    external_subject_id: Mapped[str] = mapped_column(String(255), unique=True, nullable=False)
    email: Mapped[str | None] = mapped_column(String(320), unique=True, nullable=True)
    role: Mapped[UserRole] = mapped_column(
        enum_type(UserRole, name="user_role"),
        default=UserRole.STUDENT,
        nullable=False,
    )
    display_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_active: Mapped[bool] = mapped_column(
        Boolean, default=True, server_default=text("true"), nullable=False
    )
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    student: Mapped[Student | None] = relationship(back_populates="user")


class Student(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Minimal student identity; guests have no user row.

    Deleting a user account deletes the student row and, through the existing
    CASCADE foreign keys, its saved colleges, saved predictions and tracker
    items.
    """

    __tablename__ = "students"

    user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=True
    )
    last_active_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    user: Mapped[User | None] = relationship(back_populates="student")
    saved_colleges: Mapped[list[SavedCollege]] = relationship(back_populates="student")
    saved_predictions: Mapped[list[SavedPrediction]] = relationship(back_populates="student")
    tracker_items: Mapped[list[TrackerItem]] = relationship(back_populates="student")


class SavedCollege(UUIDPrimaryKeyMixin, Base):
    """A college (optionally a campus/course) a student bookmarked."""

    __tablename__ = "saved_colleges"
    __table_args__ = (Index("ix_saved_colleges_student", "student_id"),)

    student_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("students.id", ondelete="CASCADE"), nullable=False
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
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )

    student: Mapped[Student] = relationship(back_populates="saved_colleges")
    college: Mapped[College] = relationship()


class SavedPrediction(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A saved shortlist with its inputs, methodology version and data snapshot."""

    __tablename__ = "saved_predictions"
    __table_args__ = (Index("ix_saved_predictions_student_created", "student_id", "created_at"),)

    student_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("students.id", ondelete="CASCADE"), nullable=False
    )
    admission_system_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("admission_systems.id", ondelete="RESTRICT"), nullable=False
    )
    pathway_code: Mapped[str] = mapped_column(String(64), nullable=False)
    examination_year: Mapped[int | None] = mapped_column(Integer, nullable=True)
    input_payload: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb"), nullable=False
    )
    result_payload: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb"), nullable=False
    )
    methodology_version: Mapped[str] = mapped_column(String(64), nullable=False)
    data_snapshot_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    has_newer_data: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false"), nullable=False
    )

    student: Mapped[Student] = relationship(back_populates="saved_predictions")


class TrackerItem(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A counselling deadline or task a student tracks."""

    __tablename__ = "tracker_items"
    __table_args__ = (Index("ix_tracker_items_student_due", "student_id", "due_at"),)

    student_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("students.id", ondelete="CASCADE"), nullable=False
    )
    admission_system_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("admission_systems.id", ondelete="RESTRICT"), nullable=True
    )
    counselling_round_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("counselling_rounds.id", ondelete="RESTRICT"), nullable=True
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[TrackerItemStatus] = mapped_column(
        enum_type(TrackerItemStatus, name="tracker_item_status"),
        default=TrackerItemStatus.UPCOMING,
        nullable=False,
    )
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    student: Mapped[Student] = relationship(back_populates="tracker_items")
