"""Schemas for colleges, campuses, courses and placement statistics."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Self

from pydantic import BaseModel, Field, model_validator

from app.schemas.common import (
    DecimalString,
    DurationYears,
    Latitude,
    Longitude,
    ORMModel,
    reject_explicit_nulls,
)
from app.schemas.sourced import FeePublicRead


class CampusRead(ORMModel):
    """A campus with its location and facilities."""

    id: uuid.UUID
    college_id: uuid.UUID
    code: str
    name: str
    address_line: str | None
    city: str | None
    district: str | None
    state: str | None
    pincode: str | None
    latitude: DecimalString | None
    longitude: DecimalString | None
    hostel_available: bool | None
    facilities: list[str] | None
    source_document_id: uuid.UUID | None
    last_verified_at: datetime | None


class CourseRead(ORMModel):
    """A programme offered by a college campus."""

    id: uuid.UUID
    college_id: uuid.UUID
    campus_id: uuid.UUID | None
    branch_id: uuid.UUID | None
    admission_system_id: uuid.UUID | None
    code: str
    name: str
    degree_level: str | None
    duration_years: DecimalString | None
    is_active: bool
    source_document_id: uuid.UUID | None
    last_verified_at: datetime | None


class PlacementStatisticsRead(ORMModel):
    """A placement figure as published by the institution."""

    id: uuid.UUID
    college_id: uuid.UUID
    course_id: uuid.UUID | None
    year: int
    statistic: str
    value: DecimalString
    unit: str | None
    source_document_id: uuid.UUID
    last_verified_at: datetime | None


class CollegeSummary(ORMModel):
    """List-row view of a college."""

    id: uuid.UUID
    code: str
    name: str
    short_name: str | None
    ownership: str | None
    website: str | None
    accreditation: str | None
    is_active: bool


class CollegeDetail(CollegeSummary):
    """A college with its campuses, courses, placements and newest verified fees.

    ``latest_fees`` holds at most one row per (fee type, course, campus): the
    verified, non-superseded fee with the highest academic year.
    """

    campuses: list[CampusRead]
    courses: list[CourseRead]
    placement_statistics: list[PlacementStatisticsRead]
    latest_fees: list[FeePublicRead]


class CollegeCreate(BaseModel):
    """Fields an admin supplies when creating a college."""

    code: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=255)
    short_name: str | None = Field(default=None, max_length=64)
    website: str | None = None
    ownership: str | None = Field(default=None, max_length=64)
    accreditation: str | None = Field(default=None, max_length=255)
    source_document_id: uuid.UUID | None = None
    last_verified_at: datetime | None = None


class CollegeUpdate(BaseModel):
    """Partial update; omitted fields stay unchanged."""

    code: str | None = Field(default=None, min_length=1, max_length=64)
    name: str | None = Field(default=None, min_length=1, max_length=255)
    short_name: str | None = Field(default=None, max_length=64)
    website: str | None = None
    ownership: str | None = Field(default=None, max_length=64)
    accreditation: str | None = Field(default=None, max_length=255)
    source_document_id: uuid.UUID | None = None
    last_verified_at: datetime | None = None
    is_active: bool | None = None

    @model_validator(mode="after")
    def _reject_null_required_columns(self) -> Self:
        reject_explicit_nulls(self, ("code", "name", "is_active"))
        return self


class CampusCreate(BaseModel):
    """Fields an admin supplies when creating a campus."""

    college_id: uuid.UUID
    code: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=255)
    address_line: str | None = None
    city: str | None = Field(default=None, max_length=128)
    district: str | None = Field(default=None, max_length=128)
    state: str | None = Field(default=None, max_length=128)
    pincode: str | None = Field(default=None, max_length=12)
    latitude: Latitude | None = None
    longitude: Longitude | None = None
    hostel_available: bool | None = None
    facilities: list[str] | None = None
    source_document_id: uuid.UUID | None = None
    last_verified_at: datetime | None = None


class CampusUpdate(BaseModel):
    """Partial update; a campus cannot be moved to another college."""

    code: str | None = Field(default=None, min_length=1, max_length=64)
    name: str | None = Field(default=None, min_length=1, max_length=255)
    address_line: str | None = None
    city: str | None = Field(default=None, max_length=128)
    district: str | None = Field(default=None, max_length=128)
    state: str | None = Field(default=None, max_length=128)
    pincode: str | None = Field(default=None, max_length=12)
    latitude: Latitude | None = None
    longitude: Longitude | None = None
    hostel_available: bool | None = None
    facilities: list[str] | None = None
    source_document_id: uuid.UUID | None = None
    last_verified_at: datetime | None = None


class CourseCreate(BaseModel):
    """Fields an admin supplies when creating a course."""

    college_id: uuid.UUID
    campus_id: uuid.UUID | None = None
    branch_id: uuid.UUID | None = None
    admission_system_id: uuid.UUID | None = None
    code: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=255)
    degree_level: str | None = Field(default=None, max_length=32)
    duration_years: DurationYears | None = None
    source_document_id: uuid.UUID | None = None
    last_verified_at: datetime | None = None


class CourseUpdate(BaseModel):
    """Partial update; a course cannot be moved to another college."""

    campus_id: uuid.UUID | None = None
    branch_id: uuid.UUID | None = None
    admission_system_id: uuid.UUID | None = None
    code: str | None = Field(default=None, min_length=1, max_length=64)
    name: str | None = Field(default=None, min_length=1, max_length=255)
    degree_level: str | None = Field(default=None, max_length=32)
    duration_years: DurationYears | None = None
    source_document_id: uuid.UUID | None = None
    last_verified_at: datetime | None = None
    is_active: bool | None = None

    @model_validator(mode="after")
    def _reject_null_required_columns(self) -> Self:
        reject_explicit_nulls(self, ("code", "name", "is_active"))
        return self
