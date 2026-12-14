"""Orchestrate one deterministic TNEA prediction.

Steps, each backed by a pure module: load the versioned rules for the
student's year, compute the cutoff and minimum eligibility, retrieve verified
TNEA cutoff-mark records, apply preferences, compare, band and explain.

Only comparable records are ever compared: TNEA system, ``TNEA_CUTOFF_MARK``
metric, the resolved category and one quota per group. The final counselling
round of each year is the highest verified ``round_code`` in
``counselling_rounds``; earlier rounds are returned as reference only. Nothing
here estimates, interpolates or fills a missing value.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from pydantic import ValidationError
from sqlalchemy import exists, func, or_, select
from sqlalchemy.orm import Session, joinedload

from app.core.config import Settings
from app.core.problems import ProblemError
from app.db.models import (
    AdmissionRecord,
    AdmissionSystem,
    Campus,
    CategoryCode,
    College,
    CounsellingRound,
    Course,
    DataSource,
    FeeStructure,
    SourceDocument,
)
from app.db.models.enums import FeeType, MetricType, VerificationStatus
from app.domain.tnea.calculator import (
    InvalidMarksError,
    SubjectMarks,
    calculate_cutoff,
    format_cutoff,
)
from app.domain.tnea.eligibility import check_eligibility
from app.engine.banding import BandingThresholds, assign_band
from app.engine.comparison import compare_to_closing
from app.engine.config import banding_for
from app.engine.explanation import Explanation, build_explanation
from app.engine.rounds import round_sort_key
from app.engine.types import (
    Band,
    ComparableRecord,
    MarginUnit,
    MetricDirection,
    QualityFlag,
)
from app.schemas.predictions import (
    NATIVITY_NOTICE,
    EligibilityInfo,
    FeeInfo,
    NormalisationInfo,
    PredictionCampusSummary,
    PredictionCollegeSummary,
    PredictionCourseSummary,
    PredictionResponse,
    PredictionResult,
    RecordUsed,
    RuleSourceInfo,
    TneaAnswers,
    UnbandedResult,
)
from app.services.rules import (
    InvalidRuleError,
    RuleNotAvailableError,
    TneaRuleSet,
    load_tnea_rules,
)
from app.services.visibility import exclude_synthetic

#: The outcome is the API response itself; the alias names the orchestration result.
PredictionOutcome = PredictionResponse

SYSTEM_CODE = "TNEA"
METRIC_TYPE = MetricType.TNEA_CUTOFF_MARK
VERIFIED_STATUSES = (VerificationStatus.AUTO_VERIFIED, VerificationStatus.APPROVED)

MAX_RESULTS = 200
MAX_NOT_ENOUGH_DATA = 100

DISCLAIMER = (
    "These results are guidance, not admission probabilities. They compare your TNEA "
    "cutoff with verified historical closing values; actual admission depends on the "
    "year's seats, applications and counselling rules. Always check the official TNEA "
    "notification."
)

TRUNCATED_RESULTS_NOTICE = (
    f"Only the first {MAX_RESULTS} results are shown; refine your preferences to see more."
)
TRUNCATED_UNBANDED_NOTICE = (
    f"Only the first {MAX_NOT_ENOUGH_DATA} courses without enough data are listed."
)
NO_RESULTS_NOTICE = "No comparable verified TNEA cutoff records were found for this category yet."
NO_PREFERENCE_MATCH_NOTICE = (
    "No courses match your preferences. Verified TNEA cutoff records exist, but every "
    "course was removed by your branch, district, college-type or budget filters."
)
ALL_HIDDEN_NOTICE = (
    "Every matching TNEA course was beyond the Ambitious limit, so none is shown; "
    "the count is in hidden_count."
)
MISSING_FINAL_ROUND_NOTICE = (
    "No verified final-round record was available for TNEA {years}; "
    "those years are excluded from the comparison."
)

#: The committed methodology document, linked from every response.
METHODOLOGY_URL = "https://github.com/shyam-528/AdmitIQ1/blob/master/docs/METHODOLOGY.md"

_BAND_ORDER: Mapping[Band, int] = {
    Band.LIKELY: 0,
    Band.POSSIBLE: 1,
    Band.AMBITIOUS: 2,
    Band.NOT_ENOUGH_DATA: 3,
    Band.HIDDEN: 4,
}


def _preference_set(values: Sequence[str]) -> frozenset[str]:
    """Case-insensitive preference values, ignoring blanks."""
    return frozenset(value.strip().casefold() for value in values if value.strip())


def _validation_errors(exc: ValidationError) -> list[dict[str, Any]]:
    """Render Pydantic errors like the framework's 422 ``errors`` extension."""
    return [
        {
            "loc": ["body", "answers", *error["loc"]],
            "msg": error["msg"],
            "type": error["type"],
        }
        for error in exc.errors()
    ]


def _validate_answers(answers: TneaAnswers | Mapping[str, Any]) -> TneaAnswers:
    """Return validated answers, mapping Pydantic failures to a 422 problem."""
    if isinstance(answers, TneaAnswers):
        return answers
    try:
        return TneaAnswers.model_validate(answers)
    except ValidationError as exc:
        raise ProblemError(
            "validation-error",
            "Unprocessable Entity",
            422,
            detail="The answers contain invalid or missing fields.",
            extensions={"errors": _validation_errors(exc)},
        ) from exc


def _rule_not_available(exc: RuleNotAvailableError) -> ProblemError:
    return ProblemError(
        "tnea-rule-not-available",
        "TNEA rule not available",
        422,
        detail=(
            f"No {exc.rule_code} rule is stored for TNEA {exc.examination_year}. "
            "Only years with official rules can be used."
        ),
        extensions={"examination_year": exc.examination_year, "rule_code": exc.rule_code},
    )


def _rule_invalid(exc: InvalidRuleError) -> ProblemError:
    return ProblemError(
        "tnea-rule-invalid",
        "TNEA rule is invalid",
        422,
        detail=str(exc),
        extensions={"examination_year": exc.examination_year, "rule_code": exc.rule_code},
    )


def _tnea_system(session: Session) -> AdmissionSystem:
    # Case-insensitive match on the code: order and limit keep it deterministic
    # if the table ever holds duplicate case variants (e.g. TNEA and tnea).
    system = session.execute(
        select(AdmissionSystem)
        .where(func.upper(AdmissionSystem.code) == SYSTEM_CODE)
        .order_by(AdmissionSystem.code, AdmissionSystem.id)
        .limit(1)
    ).scalar_one_or_none()
    if system is None:
        raise ProblemError(
            "tnea-not-configured",
            "TNEA is not configured",
            503,
            detail="The TNEA admission system does not exist in this deployment.",
        )
    return system


def _resolve_category(session: Session, system: AdmissionSystem, label: str) -> CategoryCode:
    """Match a category code or alias case-insensitively against stored codes."""
    rows = (
        session.execute(
            select(CategoryCode)
            .where(
                CategoryCode.admission_system_id == system.id,
                CategoryCode.is_active.is_(True),
            )
            .order_by(CategoryCode.code)
        )
        .scalars()
        .all()
    )
    wanted = label.strip().casefold()
    for row in rows:
        if row.code.casefold() == wanted:
            return row
    matches = [
        row for row in rows if any(alias.strip().casefold() == wanted for alias in row.aliases)
    ]
    allowed = [row.code for row in rows]
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        raise ProblemError(
            "ambiguous-category",
            "Ambiguous category",
            422,
            detail=f"Category {label!r} matches more than one TNEA category code.",
            extensions={"field": "category", "matches": [row.code for row in matches]},
        )
    raise ProblemError(
        "unknown-category",
        "Unknown category",
        422,
        detail=f"Category {label!r} is not defined for TNEA.",
        extensions={"field": "category", "allowed": allowed},
    )


def _load_admission_records(
    session: Session, settings: Settings, system: AdmissionSystem, category_code: str
) -> list[AdmissionRecord]:
    """Verified TNEA cutoff-mark records for one category, with their joins."""
    statement = (
        select(AdmissionRecord)
        .join(SourceDocument, AdmissionRecord.source_document_id == SourceDocument.id)
        .join(DataSource, SourceDocument.data_source_id == DataSource.id)
        .where(
            AdmissionRecord.admission_system_id == system.id,
            AdmissionRecord.metric_type == METRIC_TYPE,
            AdmissionRecord.category_code == category_code,
            AdmissionRecord.verification_status.in_(VERIFIED_STATUSES),
            AdmissionRecord.closing_value.is_not(None),
            # Tier 3 sources only suggest leads; an approved row from one must
            # still never reach a student (AGENTS.md section 8). An inactive
            # source is no longer trusted either.
            DataSource.reliability_tier.in_((1, 2)),
            DataSource.is_active.is_(True),
        )
        .options(
            joinedload(AdmissionRecord.college),
            joinedload(AdmissionRecord.campus),
            joinedload(AdmissionRecord.course).joinedload(Course.branch),
            joinedload(AdmissionRecord.source_document),
        )
        .order_by(
            AdmissionRecord.examination_year.desc(),
            AdmissionRecord.round_code,
            AdmissionRecord.id,
        )
    )
    if settings.env.value == "production":
        statement = statement.where(AdmissionRecord.is_synthetic.is_(False))
    return list(session.execute(statement).scalars().all())


@dataclass(frozen=True)
class _FinalRound:
    """One year's final verified round: its code and every verified row id.

    ``round_ids`` holds all verified rows carrying the final code (versions of
    the same round), so a record linked by ``counselling_round_id`` matches
    whichever version it references.
    """

    round_code: str
    round_ids: frozenset[uuid.UUID]


def _final_rounds(
    session: Session, settings: Settings, system: AdmissionSystem, years: set[int]
) -> dict[int, _FinalRound]:
    """Highest *verified* round code per year from ``counselling_rounds``.

    Rounds that are pending review, rejected or superseded never define the
    final round: a comparison against an unverified round would be unfounded.
    Synthetic rounds are excluded from public reads when ``ENV=production``.
    """
    if not years:
        return {}
    statement = select(CounsellingRound).where(
        CounsellingRound.admission_system_id == system.id,
        CounsellingRound.examination_year.in_(years),
        CounsellingRound.verification_status.in_(VERIFIED_STATUSES),
    )
    statement = exclude_synthetic(statement, CounsellingRound.is_synthetic, settings)
    rows = session.execute(statement).scalars().all()
    by_year: dict[int, list[tuple[uuid.UUID, str]]] = defaultdict(list)
    for round_row in rows:
        by_year[round_row.examination_year].append((round_row.id, round_row.round_code))
    finals: dict[int, _FinalRound] = {}
    for year, entries in by_year.items():
        final_code = max((round_code for _round_id, round_code in entries), key=round_sort_key)
        finals[year] = _FinalRound(
            round_code=final_code,
            round_ids=frozenset(
                round_id for round_id, round_code in entries if round_code == final_code
            ),
        )
    return finals


@dataclass(frozen=True)
class _FeeLookup:
    """Latest verified tuition fee by (college, course|None, campus|None).

    Lookup prefers the exact course and campus, then the same course
    college-wide, then the campus-level fee, then the college-wide fallback.
    """

    by_key: Mapping[tuple[uuid.UUID, uuid.UUID | None, uuid.UUID | None], FeeStructure]

    def for_group(
        self, college_id: uuid.UUID, course_id: uuid.UUID, campus_id: uuid.UUID | None
    ) -> FeeStructure | None:
        for key in (
            (college_id, course_id, campus_id),
            (college_id, course_id, None),
            (college_id, None, campus_id),
            (college_id, None, None),
        ):
            fee = self.by_key.get(key)
            if fee is not None:
                return fee
        return None


def _latest_tuition_fees(
    session: Session,
    settings: Settings,
    system: AdmissionSystem,
    pairs: set[tuple[uuid.UUID, uuid.UUID]],
) -> _FeeLookup:
    """One query for every fee the groups need, latest year first.

    Only TNEA fees (or fees not tied to a system) are considered, so a fee for
    another admission system never decides a TNEA result.
    """
    if not pairs:
        return _FeeLookup(by_key={})
    college_ids = {college_id for college_id, _course_id in pairs}
    statement = (
        select(FeeStructure)
        .where(
            FeeStructure.college_id.in_(college_ids),
            FeeStructure.fee_type == FeeType.TUITION,
            FeeStructure.verification_status.in_(VERIFIED_STATUSES),
            or_(
                FeeStructure.admission_system_id.is_(None),
                FeeStructure.admission_system_id == system.id,
            ),
        )
        .order_by(
            FeeStructure.academic_year.desc(),
            FeeStructure.created_at.desc(),
            FeeStructure.id,
        )
    )
    if settings.env.value == "production":
        statement = statement.where(FeeStructure.is_synthetic.is_(False))
    by_key: dict[tuple[uuid.UUID, uuid.UUID | None, uuid.UUID | None], FeeStructure] = {}
    for fee in session.execute(statement).scalars():
        by_key.setdefault((fee.college_id, fee.course_id, fee.campus_id), fee)
    return _FeeLookup(by_key=by_key)


def _college_type_matches(ownership: str | None, preferences: Sequence[str]) -> bool:
    """Whether a college's ownership satisfies the government/private preference."""
    if not preferences:
        return True
    if ownership is None:
        return False
    text = ownership.strip().casefold()
    if not text:
        return False
    is_government = "government" in text or "govt" in text
    wanted = _preference_set(preferences)
    if "government" in wanted and is_government:
        return True
    return "private" in wanted and not is_government


def _district_of(record: AdmissionRecord) -> str | None:
    return record.campus.district if record.campus is not None else None


def _branch_code(record: AdmissionRecord) -> str | None:
    branch = record.course.branch
    return branch.code if branch is not None else None


def _matches_filters(
    answers: TneaAnswers,
    *,
    branch_code: str | None,
    district: str | None,
    ownership: str | None,
    fee: FeeStructure | None,
) -> bool:
    """Apply branch, district, college-type and budget filters to one candidate.

    Shared by banded record groups and uncovered courses so both lists honour
    exactly the same preferences. A missing fee never removes a candidate.
    """
    branches = _preference_set(answers.preferred_branches)
    if branches and (branch_code is None or branch_code.strip().casefold() not in branches):
        return False
    districts = _preference_set(answers.preferred_districts)
    if districts and (district is None or district.strip().casefold() not in districts):
        return False
    if not _college_type_matches(ownership, answers.college_type_preference):
        return False
    return not (
        answers.annual_budget is not None and fee is not None and fee.amount > answers.annual_budget
    )


def _passes_preferences(
    answers: TneaAnswers, record: AdmissionRecord, fee: FeeStructure | None
) -> bool:
    """Apply the shared filters to one admission-record group."""
    return _matches_filters(
        answers,
        branch_code=_branch_code(record),
        district=_district_of(record),
        ownership=record.college.ownership,
        fee=fee,
    )


def _matched_preferences(
    answers: TneaAnswers, record: AdmissionRecord, fee: FeeStructure | None
) -> list[str]:
    """Stable labels of the preferences this group matched."""
    matched: list[str] = []
    branches = _preference_set(answers.preferred_branches)
    code = _branch_code(record)
    if branches and code is not None and code.strip().casefold() in branches:
        matched.append(f"branch:{code}")
    districts = _preference_set(answers.preferred_districts)
    district = _district_of(record)
    if districts and district is not None and district.strip().casefold() in districts:
        matched.append(f"district:{district}")
    if answers.college_type_preference and _college_type_matches(
        record.college.ownership, answers.college_type_preference
    ):
        ownership = (record.college.ownership or "").strip().casefold()
        kind = "government" if ("government" in ownership or "govt" in ownership) else "private"
        matched.append(f"college_type:{kind}")
    if (
        answers.annual_budget is not None
        and fee is not None
        and fee.amount <= answers.annual_budget
    ):
        matched.append("budget:within")
    return matched


@dataclass(frozen=True)
class _RoundSplit:
    """Final-round records versus reference-only records for one group."""

    primary: tuple[AdmissionRecord, ...]
    reference: tuple[AdmissionRecord, ...]
    missing_final_years: tuple[int, ...]


def _is_final_round(record: AdmissionRecord, final: _FinalRound) -> bool:
    """Whether a record belongs to the year's final round.

    A linked ``counselling_round_id`` is authoritative when present (it can
    point at any verified version of the final round); rows without one fall
    back to the round code.
    """
    if record.counselling_round_id is not None:
        return record.counselling_round_id in final.round_ids
    return record.round_code == final.round_code


def _split_rounds(
    records: Sequence[AdmissionRecord], final_rounds: Mapping[int, _FinalRound]
) -> _RoundSplit:
    """Keep only final-round records as comparators; everything else is reference.

    A year whose final round is unknown, or has no record, is reported in
    ``missing_final_years`` instead of being silently dropped.
    """
    by_year: dict[int, list[AdmissionRecord]] = defaultdict(list)
    for record in records:
        by_year[record.examination_year].append(record)

    primary: list[AdmissionRecord] = []
    reference: list[AdmissionRecord] = []
    missing: list[int] = []
    for year in sorted(by_year, reverse=True):
        rows = sorted(by_year[year], key=lambda row: (round_sort_key(row.round_code), str(row.id)))
        final_round = final_rounds.get(year)
        if final_round is None:
            missing.append(year)
            reference.extend(rows)
            continue
        finals = [row for row in rows if _is_final_round(row, final_round)]
        reference.extend(row for row in rows if not _is_final_round(row, final_round))
        if finals:
            primary.extend(sorted(finals, key=lambda row: str(row.id)))
        else:
            missing.append(year)
    return _RoundSplit(
        primary=tuple(primary),
        reference=tuple(reference),
        missing_final_years=tuple(missing),
    )


def _comparable(record: AdmissionRecord) -> ComparableRecord:
    closing = record.closing_value
    assert closing is not None  # retrieval filters null closing values
    return ComparableRecord(
        record_id=str(record.id),
        year=record.examination_year,
        round_code=record.round_code,
        closing_value=closing,
        source_url=record.source_document.url,
        source_page=record.source_page,
        verified_at=record.verified_at,
    )


def _record_used(record: AdmissionRecord) -> RecordUsed:
    closing = record.closing_value
    assert closing is not None  # retrieval filters null closing values
    return RecordUsed(
        record_id=record.id,
        year=record.examination_year,
        round=record.round_code,
        quota=record.quota_code,
        category=record.category_code,
        metric_type=record.metric_type.value,
        opening_value=record.opening_value,
        closing_value=closing,
        source_url=record.source_document.url,
        source_page=record.source_page,
        verified_at=record.verified_at,
    )


def _college_summary(college: College, campus: Campus | None) -> PredictionCollegeSummary:
    return PredictionCollegeSummary(
        id=college.id,
        name=college.name,
        short_name=college.short_name,
        city=campus.city if campus is not None else None,
        state=campus.state if campus is not None else None,
        ownership=college.ownership,
        accreditation=college.accreditation,
        website=college.website,
    )


def _campus_summary(campus: Campus | None) -> PredictionCampusSummary | None:
    if campus is None:
        return None
    return PredictionCampusSummary(
        id=campus.id,
        name=campus.name,
        city=campus.city,
        state=campus.state,
        address_line=campus.address_line,
        hostel_available=campus.hostel_available,
        facilities=campus.facilities,
    )


def _course_summary(course: Course) -> PredictionCourseSummary:
    return PredictionCourseSummary(
        id=course.id,
        name=course.name,
        degree=course.degree_level,
        branch=course.branch.name if course.branch is not None else None,
        campus_id=course.campus_id,
        duration_years=course.duration_years,
    )


def _fee_info(fee: FeeStructure | None) -> FeeInfo:
    if fee is None:
        return FeeInfo(note="Fee not available")
    return FeeInfo(
        amount=fee.amount,
        currency=fee.currency,
        academic_year=fee.academic_year,
        note=None,
    )


def _dedupe_flags(flags: Sequence[QualityFlag]) -> list[QualityFlag]:
    seen: list[QualityFlag] = []
    for flag in flags:
        if flag not in seen:
            seen.append(flag)
    return seen


@dataclass(frozen=True)
class _Candidate:
    """A banded result plus the weighted margin used for ordering."""

    item: PredictionResult
    weighted_margin: Decimal


def _result_item(
    record: AdmissionRecord,
    *,
    explanation: Explanation,
    records_used: Sequence[RecordUsed],
    reference_records: Sequence[RecordUsed],
    fee: FeeInfo,
    matched: Sequence[str],
    flags: Sequence[QualityFlag],
) -> PredictionResult:
    margin_unit: MarginUnit | None = explanation.margin_unit
    return PredictionResult(
        college=_college_summary(record.college, record.campus),
        course=_course_summary(record.course),
        campus=_campus_summary(record.campus),
        quota_code=record.quota_code,
        category_code=record.category_code,
        band=explanation.band,
        margin=explanation.margin,
        margin_unit=margin_unit,
        records_used=list(records_used),
        reference_records=list(reference_records),
        fee=fee,
        matched_preferences=list(matched),
        data_quality_flags=_dedupe_flags(flags),
        rule_not_confirmed=explanation.rule_not_confirmed,
        last_verified_at=explanation.last_verified_at,
    )


def _missing_final_reason(
    missing_years: Sequence[int], final_rounds: Mapping[int, _FinalRound]
) -> str:
    years = ", ".join(str(year) for year in sorted(missing_years, reverse=True))
    known = sorted(
        {final_rounds[year].round_code for year in missing_years if year in final_rounds}
    )
    if known:
        return (
            f"Verified records exist for earlier rounds only ({years}); "
            f"the final round ({', '.join(known)}) has no verified record."
        )
    return f"The final counselling round is not known for TNEA {years}."


def _record_context(records: Sequence[AdmissionRecord]) -> dict[str, Any]:
    """Available context for an unbanded entry, from the records that exist."""
    first = records[0]
    return {
        "metric_type": first.metric_type.value,
        "years_found": sorted({row.examination_year for row in records}, reverse=True),
        "rounds_found": sorted(
            {row.round_code for row in records}, key=round_sort_key, reverse=True
        ),
        "source_urls": sorted({row.source_document.url for row in records}),
    }


def _unbanded_for_group(
    records: Sequence[AdmissionRecord],
    missing_years: Sequence[int],
    final_rounds: Mapping[int, _FinalRound],
) -> UnbandedResult:
    record = records[0]
    verified = [row.verified_at for row in records if row.verified_at is not None]
    return UnbandedResult(
        college=_college_summary(record.college, record.campus),
        course=_course_summary(record.course),
        campus=_campus_summary(record.campus),
        quota_code=record.quota_code,
        reason=_missing_final_reason(missing_years, final_rounds),
        reason_code="no_final_round_record",
        last_verified_at=min(verified) if verified else None,
        **_record_context(records),
    )


def _unbanded_for_conflict(
    records: Sequence[AdmissionRecord], conflicting_years: Sequence[int]
) -> UnbandedResult:
    """A group whose final-round records disagree, so no band is trustworthy."""
    record = records[0]
    verified = [row.verified_at for row in records if row.verified_at is not None]
    years = ", ".join(str(year) for year in sorted(conflicting_years, reverse=True))
    return UnbandedResult(
        college=_college_summary(record.college, record.campus),
        course=_course_summary(record.course),
        campus=_campus_summary(record.campus),
        quota_code=record.quota_code,
        reason=(
            f"The final-round records for TNEA {years} disagree on the closing value, "
            "so those years are excluded and no band is assigned."
        ),
        reason_code="data_conflict",
        last_verified_at=min(verified) if verified else None,
        **_record_context(records),
    )


def _courses_without_records(
    session: Session,
    settings: Settings,
    system: AdmissionSystem,
    records: Sequence[AdmissionRecord],
    answers: TneaAnswers,
) -> list[UnbandedResult]:
    """Courses of matching colleges with no verified record for the category.

    The same branch, district, college-type and budget filters as the banded
    groups apply here: a course the student filtered out must not reappear in
    the not-enough-data list.
    """
    if not records:
        return []
    college_ids = {record.college_id for record in records}
    covered = {(record.college_id, record.course_id) for record in records}
    statement = (
        select(Course)
        .options(
            joinedload(Course.college),
            joinedload(Course.campus),
            joinedload(Course.branch),
        )
        .where(
            Course.college_id.in_(college_ids),
            Course.is_active.is_(True),
            or_(
                Course.admission_system_id.is_(None),
                Course.admission_system_id == system.id,
            ),
        )
        .order_by(Course.name, Course.id)
    )
    statement = exclude_synthetic(statement, Course.is_synthetic, settings)
    visible_college = select(College.id).where(College.id == Course.college_id)
    statement = statement.where(
        exists(exclude_synthetic(visible_college, College.is_synthetic, settings))
    )
    visible_campus = select(Campus.id).where(Campus.id == Course.campus_id)
    statement = statement.where(
        or_(
            Course.campus_id.is_(None),
            exists(exclude_synthetic(visible_campus, Campus.is_synthetic, settings)),
        )
    )
    rows = session.execute(statement).scalars().all()
    uncovered = [course for course in rows if (course.college_id, course.id) not in covered]
    fees = _latest_tuition_fees(
        session,
        settings,
        system,
        {(course.college_id, course.id) for course in uncovered},
    )
    entries: list[UnbandedResult] = []
    for course in uncovered:
        fee = fees.for_group(course.college_id, course.id, course.campus_id)
        branch = course.branch.code if course.branch is not None else None
        district = course.campus.district if course.campus is not None else None
        if not _matches_filters(
            answers,
            branch_code=branch,
            district=district,
            ownership=course.college.ownership,
            fee=fee,
        ):
            continue
        entries.append(
            UnbandedResult(
                college=_college_summary(course.college, course.campus),
                course=_course_summary(course),
                campus=_campus_summary(course.campus),
                quota_code=None,
                reason="No verified TNEA cutoff mark record exists for this category.",
                reason_code="no_comparable_records",
                last_verified_at=None,
                metric_type=None,
            )
        )
    return entries


def _sort_unbanded(entries: list[UnbandedResult]) -> None:
    entries.sort(
        key=lambda entry: (
            entry.college.name.casefold(),
            entry.course.name.casefold(),
            entry.quota_code or "",
            entry.reason_code,
        )
    )


def _marks_invalid(exc: InvalidMarksError, examination_year: int) -> ProblemError:
    """A mark outside the stored rule's range is a 422, never a 500."""
    return ProblemError(
        "tnea-marks-invalid",
        "TNEA marks are outside the stored rule",
        422,
        detail=(f"{exc} The stored TNEA rule for {examination_year} defines the accepted range."),
        extensions={"examination_year": examination_year, "fields": list(exc.fields)},
    )


def _record_invalid(exc: ValueError, examination_year: int) -> ProblemError:
    """Stored record data the engine cannot compare is a 422, never a 500."""
    return ProblemError(
        "tnea-record-invalid",
        "TNEA record data is invalid",
        422,
        detail=f"Verified TNEA record data cannot be compared: {exc}",
        extensions={"examination_year": examination_year},
    )


def _rule_source_info(rule_set: TneaRuleSet) -> list[RuleSourceInfo]:
    return [
        RuleSourceInfo(
            rule_code=source.rule_code,
            source_url=source.source_url,
            source_page=source.source_page,
            verified_at=source.verified_at,
            confirmed=source.confirmed,
        )
        for source in rule_set.sources
    ]


def _normalisation_info(rule_set: TneaRuleSet) -> NormalisationInfo:
    return NormalisationInfo(
        method=rule_set.normalisation.method,
        details=dict(rule_set.normalisation.value),
    )


def run_tnea_prediction(
    session: Session,
    answers: TneaAnswers | Mapping[str, Any],
    settings: Settings,
    *,
    now: datetime | None = None,
) -> PredictionOutcome:
    """Run the deterministic TNEA prediction and return the API response."""
    parsed = _validate_answers(answers)
    created_at = now or datetime.now(UTC)
    banding = banding_for(SYSTEM_CODE, METRIC_TYPE.value)
    thresholds: BandingThresholds = banding.thresholds

    system = _tnea_system(session)
    try:
        rule_set: TneaRuleSet = load_tnea_rules(session, parsed.exam_year, settings=settings)
    except RuleNotAvailableError as exc:
        raise _rule_not_available(exc) from exc
    except InvalidRuleError as exc:
        raise _rule_invalid(exc) from exc
    category = _resolve_category(session, system, parsed.category)

    marks = SubjectMarks(
        mathematics=parsed.maths_marks,
        physics=parsed.physics_marks,
        chemistry=parsed.chemistry_marks,
    )
    try:
        cutoff = calculate_cutoff(marks, rule_set.cutoff_formula)
        eligibility = check_eligibility(marks, category.code, rule_set.minimum_eligibility)
    except InvalidMarksError as exc:
        raise _marks_invalid(exc, parsed.exam_year) from exc
    # The published aggregate is displayed with the rule's decimals, but the
    # official rounding rule is not confirmed, so the flag stays until it is.
    rounding_confirmed = cutoff.rounding_confirmed
    rule_not_confirmed = not rule_set.confirmed or not rounding_confirmed
    cutoff_display = format_cutoff(cutoff)

    notices: list[str] = []
    if not parsed.nativity_eligibility:
        notices.append(NATIVITY_NOTICE)

    eligibility_info = EligibilityInfo(
        eligible=eligibility.eligible,
        reason=eligibility.reason,
        required_minimum=eligibility.required_minimum,
        pcm_average=eligibility.pcm_average,
        requires_tamil_nadu_native=eligibility.requires_tamil_nadu_native,
    )

    if not eligibility.eligible:
        return PredictionOutcome(
            methodology_version=banding.methodology_version,
            created_at=created_at,
            disclaimer=DISCLAIMER,
            cutoff=cutoff.value,
            cutoff_display=cutoff_display,
            rounding_confirmed=rounding_confirmed,
            results=[],
            not_enough_data=[],
            notices=notices,
            eligibility=eligibility_info,
            rule_not_confirmed=rule_not_confirmed,
            rule_sources=_rule_source_info(rule_set),
            normalisation=_normalisation_info(rule_set),
            methodology_url=METHODOLOGY_URL,
            hidden_count=0,
        )

    records = _load_admission_records(session, settings, system, category.code)
    final_rounds = _final_rounds(
        session, settings, system, {record.examination_year for record in records}
    )
    fees = _latest_tuition_fees(
        session,
        settings,
        system,
        {(record.college_id, record.course_id) for record in records},
    )

    groups: dict[tuple[uuid.UUID, uuid.UUID, uuid.UUID | None, str, str], list[AdmissionRecord]] = (
        defaultdict(list)
    )
    for record in records:
        groups[
            (
                record.college_id,
                record.course_id,
                record.campus_id,
                record.quota_code,
                record.category_code,
            )
        ].append(record)

    candidates: list[_Candidate] = []
    not_enough_data: list[UnbandedResult] = []
    hidden_count = 0
    missing_final_years: set[int] = set()
    groups_removed_by_preferences = 0

    for key in sorted(groups, key=lambda group_key: tuple(str(part) for part in group_key)):
        rows = groups[key]
        first = rows[0]
        fee = fees.for_group(first.college_id, first.course_id, first.campus_id)
        if not _passes_preferences(parsed, first, fee):
            groups_removed_by_preferences += 1
            continue

        split = _split_rounds(rows, final_rounds)
        missing_final_years.update(split.missing_final_years)
        if not split.primary:
            not_enough_data.append(
                _unbanded_for_group(rows, split.missing_final_years, final_rounds)
            )
            continue

        try:
            comparison = compare_to_closing(
                cutoff.value,
                (_comparable(record) for record in split.primary),
                MetricDirection.HIGHER_IS_BETTER,
                thresholds.recency_weights,
                thresholds.volatility_threshold,
            )
        except ValueError as exc:
            raise _record_invalid(exc, parsed.exam_year) from exc
        decision = assign_band(comparison, thresholds)
        if decision.band is Band.NOT_ENOUGH_DATA:
            # Every comparable year conflicted, so no band can be assigned:
            # surface the conflict instead of dropping the course.
            if comparison is not None:
                not_enough_data.append(_unbanded_for_conflict(rows, comparison.conflicting_years))
            else:
                not_enough_data.append(
                    _unbanded_for_group(rows, split.missing_final_years, final_rounds)
                )
            continue
        weighted_margin = comparison.weighted_margin if comparison is not None else None
        if weighted_margin is None:
            # Unreachable after the band check, but keeps the None case explicit.
            not_enough_data.append(
                _unbanded_for_group(rows, split.missing_final_years, final_rounds)
            )
            continue

        fee_missing = fee is None
        explanation = build_explanation(
            decision,
            comparison,
            rule_not_confirmed=rule_not_confirmed,
        )
        if decision.band is Band.HIDDEN:
            hidden_count += 1
            continue

        by_id = {str(record.id): record for record in rows}
        records_used = [
            _record_used(by_id[comparable.record_id])
            for comparable in explanation.records_used
            if comparable.record_id in by_id
        ]
        # Earlier-round rows plus the duplicate/conflicting final-round rows the
        # comparison moved to reference_rounds, de-duplicated by id.
        reference_rows = {record.id: record for record in split.reference}
        if comparison is not None:
            for comparable in comparison.reference_rounds:
                row = by_id.get(comparable.record_id)
                if row is not None:
                    reference_rows.setdefault(row.id, row)
        reference_records = [
            _record_used(row)
            for row in sorted(
                reference_rows.values(),
                key=lambda row: (
                    row.examination_year,
                    round_sort_key(row.round_code),
                    str(row.id),
                ),
                reverse=True,
            )
        ]
        flags = list(explanation.flags)
        if fee_missing:
            flags.append(QualityFlag.FEE_NOT_AVAILABLE)
        if split.missing_final_years:
            flags.append(QualityFlag.COVERAGE_GAP)
        item = _result_item(
            first,
            explanation=explanation,
            records_used=records_used,
            reference_records=reference_records,
            fee=_fee_info(fee),
            matched=_matched_preferences(parsed, first, fee),
            flags=flags,
        )
        candidates.append(_Candidate(item=item, weighted_margin=weighted_margin))

    if missing_final_years:
        notices.append(
            MISSING_FINAL_ROUND_NOTICE.format(
                years=", ".join(str(year) for year in sorted(missing_final_years, reverse=True))
            )
        )

    candidates.sort(
        key=lambda candidate: (
            _BAND_ORDER[candidate.item.band],
            -candidate.weighted_margin,
            candidate.item.college.name.casefold(),
            candidate.item.course.name.casefold(),
            candidate.item.quota_code,
        )
    )

    truncated = len(candidates) > MAX_RESULTS
    results = [candidate.item for candidate in candidates[:MAX_RESULTS]]
    if truncated:
        notices.append(TRUNCATED_RESULTS_NOTICE)

    not_enough_data.extend(_courses_without_records(session, settings, system, records, parsed))
    _sort_unbanded(not_enough_data)
    if len(not_enough_data) > MAX_NOT_ENOUGH_DATA:
        notices.append(TRUNCATED_UNBANDED_NOTICE)
        not_enough_data = not_enough_data[:MAX_NOT_ENOUGH_DATA]

    if not results and not not_enough_data:
        if hidden_count:
            notices.append(ALL_HIDDEN_NOTICE)
        elif groups_removed_by_preferences and records:
            notices.append(NO_PREFERENCE_MATCH_NOTICE)
        else:
            notices.append(NO_RESULTS_NOTICE)

    return PredictionOutcome(
        methodology_version=banding.methodology_version,
        created_at=created_at,
        disclaimer=DISCLAIMER,
        cutoff=cutoff.value,
        cutoff_display=cutoff_display,
        rounding_confirmed=rounding_confirmed,
        results=results,
        not_enough_data=not_enough_data,
        notices=notices,
        eligibility=eligibility_info,
        rule_not_confirmed=rule_not_confirmed,
        rule_sources=_rule_source_info(rule_set),
        normalisation=_normalisation_info(rule_set),
        methodology_url=METHODOLOGY_URL,
        hidden_count=hidden_count,
    )
