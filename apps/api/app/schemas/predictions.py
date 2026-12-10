"""Request and response schemas for the deterministic prediction endpoint.

Only TNEA is supported in Phase 3. Student answers are validated from the
TNEA pathway definition (``app/config/pathways/tnea.json``): required fields
must be present, unknown keys are rejected and only the seven communal
categories are accepted. Every response value is computed from verified
database records - there is no generated text and no estimated number.
"""

from __future__ import annotations

import re
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.problems import ProblemError
from app.engine.types import Band, MarginUnit, QualityFlag
from app.schemas.common import DecimalString

SUPPORTED_PATHWAY_ID = "tnea"
MARKS_MIN = Decimal(0)
MARKS_MAX = Decimal(100)
#: A 12th standard examination year: narrow enough to catch typos, wide enough
#: for recent and upcoming counselling years.
YEAR_GE = 2020
YEAR_LE = 2030
MAX_DISTRICT_PREFERENCES = 100
MAX_BRANCH_PREFERENCES = 100
MAX_COLLEGE_TYPE_PREFERENCES = 2

#: Notice appended when the student says they are not nativity-eligible. The
#: brochure restricts communal reservation to Tamil Nadu natives, but the
#: official nativity rule is unconfirmed, so this is never a hard failure.
NATIVITY_NOTICE = (
    "TNEA communal reservation applies to Tamil Nadu natives. You indicated you are not "
    "nativity-eligible; verify your eligibility in the official TNEA notification."
)

#: Accepted TNEA communal categories, matched by code or alias in the database.
CATEGORY_FIELD = "category"
BOARD_FIELD = "board"

_SPECIAL_RESERVATION_MARKERS: tuple[tuple[str, ...], ...] = (
    # Ex-servicemen
    ("ex servic", "exservicemen", "exs"),
    # Persons with benchmark disabilities
    (
        "benchmark disabilit",
        "persons with disabilit",
        "person with disabilit",
        "disabilit",
        "differently abled",
        "physically handicapped",
        "handicapped",
        "pwd",
        "ph",
    ),
    # Eminent sports persons
    ("eminent sport", "sports person", "sportsperson", "sports quota", "sports"),
)


def _normalised_label(value: str) -> str:
    """Lower-case a label and collapse every run of punctuation to one space."""
    return " ".join(re.sub(r"[^a-z0-9]+", " ", value.casefold()).split())


def _marker_present(normalised: str, padded: str, marker: str) -> bool:
    """Short markers must be whole tokens; longer ones may be prefixes or stems."""
    if len(marker) <= 3:
        return f" {marker} " in padded
    return marker in normalised


def is_special_reservation_category(label: str) -> bool:
    """Whether ``label`` names a special reservation category TNEA also lists.

    The official labels (Ex-servicemen, Persons with benchmark disabilities,
    Eminent sports persons) and common variants are recognised. These
    categories need rules AdmitIQ does not model yet, so they are rejected
    rather than silently treated as a communal category.
    """
    normalised = _normalised_label(label)
    padded = f" {normalised} "
    return any(
        _marker_present(normalised, padded, marker)
        for markers in _SPECIAL_RESERVATION_MARKERS
        for marker in markers
    )


def is_tamil_nadu_state_board(board: str) -> bool:
    """Whether ``board`` is the Tamil Nadu State Board, compared case-insensitively.

    Recognised when the text contains "state board" together with
    "tamil nadu", "tamilnadu" or the standalone token "tn". Nothing else is
    normalised: the cutoff formula is only defined for marks already on the
    Tamil Nadu State Board pattern.
    """
    normalised = _normalised_label(board)
    if "state board" not in normalised:
        return False
    return (
        "tamil nadu" in normalised
        or "tamilnadu" in normalised
        or re.search(r"\btn\b", normalised) is not None
    )


class PredictionRequest(BaseModel):
    """One prediction request: a pathway id and its raw form answers."""

    model_config = ConfigDict(extra="forbid")

    pathway_id: str = Field(min_length=1, max_length=64, description="Pathway id, e.g. tnea.")
    answers: dict[str, object] = Field(
        description="Student input keyed by PathwayField.id, validated per pathway."
    )


class TneaAnswers(BaseModel):
    """Validated TNEA answers from the pathway form definition.

    Every field the TNEA pathway marks required is required here too, including
    ``board_marks_12th``. That total is not used by the official cutoff formula
    (only Mathematics, Physics and Chemistry marks feed it), but the form asks
    for it, so a request without it is rejected rather than silently accepted.
    ``nativity_eligibility`` false produces a notice, never an error.
    """

    model_config = ConfigDict(extra="forbid")

    maths_marks: Decimal = Field(
        ge=MARKS_MIN, le=MARKS_MAX, description="Mathematics mark, normalised out of 100."
    )
    physics_marks: Decimal = Field(
        ge=MARKS_MIN, le=MARKS_MAX, description="Physics mark, normalised out of 100."
    )
    chemistry_marks: Decimal = Field(
        ge=MARKS_MIN, le=MARKS_MAX, description="Chemistry mark, normalised out of 100."
    )
    board: str = Field(min_length=1, description="Board that issued the 12th certificate.")
    exam_year: int = Field(ge=YEAR_GE, le=YEAR_LE, description="12th standard examination year.")
    category: str = Field(min_length=1, description="TNEA category code or alias.")
    nativity_eligibility: bool = Field(description="Whether the student meets TNEA nativity.")
    preferred_districts: list[str] = Field(
        default_factory=list, max_length=MAX_DISTRICT_PREFERENCES
    )
    preferred_branches: list[str] = Field(default_factory=list, max_length=MAX_BRANCH_PREFERENCES)
    college_type_preference: list[Literal["government", "private"]] = Field(
        default_factory=list, max_length=MAX_COLLEGE_TYPE_PREFERENCES
    )
    annual_budget: Decimal | None = Field(
        default=None, ge=0, description="Maximum annual tuition the student can pay."
    )
    board_marks_12th: Decimal = Field(
        ge=0,
        description=(
            "Total 12th board marks, required by the form but not used by the TNEA cutoff formula."
        ),
    )

    @field_validator(
        "maths_marks",
        "physics_marks",
        "chemistry_marks",
        "annual_budget",
        "board_marks_12th",
        mode="before",
    )
    @classmethod
    def _reject_booleans(cls, value: object) -> object:
        if isinstance(value, bool):
            raise ValueError("must be a number, not a boolean")
        return value

    @field_validator("board")
    @classmethod
    def _board_must_be_tamil_nadu_state_board(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("board must not be empty")
        if not is_tamil_nadu_state_board(text):
            raise ProblemError(
                "tnea-normalisation-unsupported",
                "TNEA cutoff calculation is not supported for this board",
                422,
                detail=(
                    "Exact TNEA cutoff calculation is not supported for non-Tamil Nadu "
                    "State Board candidates yet."
                ),
                extensions={"field": BOARD_FIELD, "board": text},
            )
        return text

    @field_validator("category")
    @classmethod
    def _reject_special_reservation(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("category must not be empty")
        if is_special_reservation_category(text):
            raise ProblemError(
                "not-supported-yet",
                "Not supported yet",
                422,
                detail=(
                    f"The special reservation category {text!r} is not supported yet. "
                    "Only the communal TNEA categories are accepted."
                ),
                extensions={"field": CATEGORY_FIELD, "category": text},
            )
        return text

    @field_validator("preferred_districts", "preferred_branches")
    @classmethod
    def _clean_text_list(cls, values: list[str]) -> list[str]:
        cleaned: list[str] = []
        for value in values:
            text = value.strip()
            if text and text not in cleaned:
                cleaned.append(text)
        return cleaned

    @field_validator("college_type_preference", mode="before")
    @classmethod
    def _lowercase_college_types(cls, value: object) -> object:
        if isinstance(value, list):
            return [item.strip().casefold() if isinstance(item, str) else item for item in value]
        return value


class PredictionCollegeSummary(BaseModel):
    """The college behind one result, with the campus location when known."""

    id: uuid.UUID
    name: str
    short_name: str | None = None
    city: str | None = None
    state: str | None = None
    ownership: str | None = None
    accreditation: str | None = None
    website: str | None = None


class PredictionCampusSummary(BaseModel):
    """Campus details for one result."""

    id: uuid.UUID
    name: str
    city: str | None = None
    state: str | None = None
    address_line: str | None = None
    hostel_available: bool | None = None
    facilities: list[str] | None = None


class PredictionCourseSummary(BaseModel):
    """Course details for one result."""

    id: uuid.UUID
    name: str
    degree: str | None = None
    branch: str | None = None
    campus_id: uuid.UUID | None = None
    duration_years: DecimalString | None = None


class RecordUsed(BaseModel):
    """One verified admission record that fed a comparison."""

    record_id: uuid.UUID
    year: int
    round: str
    quota: str
    category: str
    metric_type: str
    opening_value: DecimalString | None = None
    closing_value: DecimalString
    source_url: str
    source_page: str | None = None
    verified_at: datetime | None = None


class FeeInfo(BaseModel):
    """The latest verified tuition fee for a result, if one exists."""

    amount: DecimalString | None = None
    currency: str = "INR"
    academic_year: int | None = None
    note: str | None = None


class EligibilityInfo(BaseModel):
    """The minimum-eligibility outcome for the student and category."""

    eligible: bool
    reason: str
    required_minimum: DecimalString | None = None
    pcm_average: DecimalString
    requires_tamil_nadu_native: bool


class PredictionResult(BaseModel):
    """One banded college/course/campus/quota group with its evidence."""

    college: PredictionCollegeSummary
    course: PredictionCourseSummary
    campus: PredictionCampusSummary | None = None
    quota_code: str
    category_code: str
    band: Band
    margin: DecimalString | None = None
    margin_unit: MarginUnit | None = None
    records_used: list[RecordUsed] = Field(default_factory=list)
    reference_records: list[RecordUsed] = Field(
        default_factory=list,
        description="Earlier rounds and duplicate final-round rows: reference only.",
    )
    fee: FeeInfo
    matched_preferences: list[str] = Field(default_factory=list)
    data_quality_flags: list[QualityFlag] = Field(default_factory=list)
    rule_not_confirmed: bool = False
    last_verified_at: datetime | None = None


class UnbandedResult(BaseModel):
    """A course that could not be banded, with a fixed reason code and context.

    The context fields describe what *was* found (metric, years, rounds,
    sources) so "not enough data" is actionable instead of empty. They stay
    empty when no admission record exists at all.
    """

    college: PredictionCollegeSummary
    course: PredictionCourseSummary
    campus: PredictionCampusSummary | None = None
    quota_code: str | None = None
    reason: str
    reason_code: str
    last_verified_at: datetime | None = None
    metric_type: str | None = None
    years_found: list[int] = Field(default_factory=list)
    rounds_found: list[str] = Field(default_factory=list)
    source_urls: list[str] = Field(default_factory=list)


class RuleSourceInfo(BaseModel):
    """The official document, page and verification date behind one rule."""

    rule_code: str
    source_url: str | None = None
    source_page: str | None = None
    verified_at: datetime | None = None
    confirmed: bool


class NormalisationInfo(BaseModel):
    """The stored board-normalisation rule, shown verbatim for transparency."""

    method: str
    details: dict[str, Any] = Field(default_factory=dict)


class PredictionResponse(BaseModel):
    """The deterministic shortlist: bands, not-enough-data list and notices."""

    methodology_version: str
    created_at: datetime
    disclaimer: str
    cutoff: DecimalString
    cutoff_display: str = Field(
        description=(
            "The cutoff rendered with the published aggregate's decimals. Display only: "
            "it never feeds a comparison, and rounding is unconfirmed."
        )
    )
    rounding_confirmed: bool = Field(
        description="Whether the official cutoff rounding rule is confirmed."
    )
    results: list[PredictionResult]
    not_enough_data: list[UnbandedResult]
    notices: list[str]
    eligibility: EligibilityInfo
    rule_not_confirmed: bool = False
    rule_sources: list[RuleSourceInfo] = Field(default_factory=list)
    normalisation: NormalisationInfo | None = None
    methodology_url: str
    hidden_count: int = 0
    coverage_notice: None = Field(
        default=None,
        description="Request-time research hook (Phase 5); always null in Phase 3.",
    )
