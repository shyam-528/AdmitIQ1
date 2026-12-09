"""College search and detail queries."""

from __future__ import annotations

import uuid

from sqlalchemy import exists, or_, select
from sqlalchemy.orm import Session

from app.api.pagination import PaginationParams, paginate
from app.core.config import Settings
from app.db.models import (
    AdmissionSystem,
    BranchTaxonomy,
    Campus,
    College,
    CollegeAlias,
    Course,
    FeeStructure,
    PlacementStatistics,
)
from app.db.models.enums import FeeType, VerificationStatus
from app.schemas.catalog import (
    CampusRead,
    CollegeDetail,
    CourseRead,
    PlacementStatisticsRead,
)
from app.schemas.sourced import FeePublicRead
from app.services.references import conflict, not_found
from app.services.visibility import exclude_synthetic

VERIFIED_STATUSES = (VerificationStatus.AUTO_VERIFIED, VerificationStatus.APPROVED)
LIKE_ESCAPE = "\\"


def ensure_college_code_available(
    db: Session, code: str, *, exclude_id: uuid.UUID | None = None
) -> None:
    """Raise a 409 problem when another college already uses ``code``."""
    statement = select(College.id).where(College.code == code)
    if exclude_id is not None:
        statement = statement.where(College.id != exclude_id)
    if db.execute(statement).first() is not None:
        conflict(f"College code {code!r} is already in use.")


def escape_like(term: str) -> str:
    """Neutralise LIKE wildcards so user input matches literally."""
    return term.replace(LIKE_ESCAPE, LIKE_ESCAPE * 2).replace("%", "\\%").replace("_", "\\_")


def list_colleges(
    db: Session,
    pagination: PaginationParams,
    *,
    settings: Settings | None = None,
    q: str | None = None,
    state: str | None = None,
    city: str | None = None,
    ownership: str | None = None,
    admission_system: str | None = None,
    branch: str | None = None,
    include_inactive: bool = False,
) -> tuple[list[College], int]:
    """Search colleges by name/alias text and by their campuses and courses.

    ``settings`` is passed by public endpoints so synthetic rows are hidden in
    production; admin endpoints omit it and see everything.
    """
    statement = select(College)
    if settings is not None:
        statement = exclude_synthetic(statement, College.is_synthetic, settings)
    if not include_inactive:
        statement = statement.where(College.is_active.is_(True))
    if q:
        pattern = f"%{escape_like(q)}%"
        alias_match = exists(
            select(CollegeAlias.id).where(
                CollegeAlias.college_id == College.id,
                CollegeAlias.alias.ilike(pattern, escape=LIKE_ESCAPE),
            )
        )
        statement = statement.where(
            or_(
                College.name.ilike(pattern, escape=LIKE_ESCAPE),
                College.short_name.ilike(pattern, escape=LIKE_ESCAPE),
                College.code.ilike(pattern, escape=LIKE_ESCAPE),
                alias_match,
            )
        )
    if state:
        campus_match = select(Campus.id).where(
            Campus.college_id == College.id,
            Campus.state == state,
        )
        if settings is not None:
            campus_match = exclude_synthetic(campus_match, Campus.is_synthetic, settings)
        statement = statement.where(exists(campus_match))
    if city:
        campus_match = select(Campus.id).where(
            Campus.college_id == College.id,
            Campus.city == city,
        )
        if settings is not None:
            campus_match = exclude_synthetic(campus_match, Campus.is_synthetic, settings)
        statement = statement.where(exists(campus_match))
    if ownership:
        statement = statement.where(College.ownership == ownership)
    if admission_system:
        course_match = select(Course.id).where(
            Course.college_id == College.id,
            Course.admission_system_id == AdmissionSystem.id,
            AdmissionSystem.code == admission_system,
        )
        if settings is not None:
            course_match = exclude_synthetic(course_match, Course.is_synthetic, settings)
        statement = statement.where(exists(course_match))
    if branch:
        course_match = select(Course.id).where(
            Course.college_id == College.id,
            Course.branch_id == BranchTaxonomy.id,
            BranchTaxonomy.code == branch,
        )
        if settings is not None:
            course_match = exclude_synthetic(course_match, Course.is_synthetic, settings)
        statement = statement.where(exists(course_match))
    statement = statement.order_by(College.name, College.id)
    return paginate(db, statement, pagination)


def _latest_verified_fees(
    db: Session, college_id: uuid.UUID, settings: Settings | None
) -> list[FeePublicRead]:
    """Newest verified fee per (fee type, course, campus).

    A course-specific or campus-specific fee is therefore never collapsed into
    the college-wide row for the same fee type. Superseded rows are excluded.
    """
    statement = select(FeeStructure).where(
        FeeStructure.college_id == college_id,
        FeeStructure.verification_status.in_(VERIFIED_STATUSES),
    )
    if settings is not None:
        statement = exclude_synthetic(statement, FeeStructure.is_synthetic, settings)
    rows = (
        db.execute(
            statement.order_by(
                FeeStructure.fee_type,
                FeeStructure.course_id,
                FeeStructure.campus_id,
                FeeStructure.academic_year.desc(),
                FeeStructure.updated_at.desc(),
                FeeStructure.id,
            )
        )
        .scalars()
        .all()
    )
    latest: dict[tuple[FeeType, uuid.UUID | None, uuid.UUID | None], FeeStructure] = {}
    for row in rows:
        latest.setdefault((row.fee_type, row.course_id, row.campus_id), row)
    return [FeePublicRead.model_validate(row) for row in latest.values()]


def get_college_detail(
    db: Session,
    college_id: uuid.UUID,
    *,
    settings: Settings | None = None,
    include_inactive_courses: bool = False,
) -> CollegeDetail:
    """Return a college with everything a detail page shows, or raise 404.

    Public callers pass ``settings`` so synthetic rows are hidden in
    production; the admin view omits it and includes inactive courses.
    """
    college_statement = select(College).where(College.id == college_id)
    if settings is not None:
        college_statement = exclude_synthetic(college_statement, College.is_synthetic, settings)
    college = db.execute(college_statement).scalar_one_or_none()
    if college is None:
        not_found(f"College {college_id} was not found.")

    campus_statement = select(Campus).where(Campus.college_id == college_id)
    if settings is not None:
        campus_statement = exclude_synthetic(campus_statement, Campus.is_synthetic, settings)
    campuses = db.execute(campus_statement.order_by(Campus.name, Campus.id)).scalars().all()

    course_statement = select(Course).where(Course.college_id == college_id)
    if settings is not None:
        course_statement = exclude_synthetic(course_statement, Course.is_synthetic, settings)
    if not include_inactive_courses:
        course_statement = course_statement.where(Course.is_active.is_(True))
    courses = db.execute(course_statement.order_by(Course.name, Course.id)).scalars().all()

    placement_statement = select(PlacementStatistics).where(
        PlacementStatistics.college_id == college_id
    )
    if settings is not None:
        placement_statement = exclude_synthetic(
            placement_statement, PlacementStatistics.is_synthetic, settings
        )
    placements = (
        db.execute(
            placement_statement.order_by(
                PlacementStatistics.year.desc(),
                PlacementStatistics.statistic,
                PlacementStatistics.id,
            )
        )
        .scalars()
        .all()
    )
    return CollegeDetail(
        id=college.id,
        code=college.code,
        name=college.name,
        short_name=college.short_name,
        ownership=college.ownership,
        website=college.website,
        accreditation=college.accreditation,
        is_active=college.is_active,
        campuses=[CampusRead.model_validate(row) for row in campuses],
        courses=[CourseRead.model_validate(row) for row in courses],
        placement_statistics=[PlacementStatisticsRead.model_validate(row) for row in placements],
        latest_fees=_latest_verified_fees(db, college_id, settings),
    )
