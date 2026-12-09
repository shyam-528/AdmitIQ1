"""Course list queries."""

from __future__ import annotations

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.pagination import PaginationParams, paginate
from app.core.config import Settings
from app.db.models import AdmissionSystem, BranchTaxonomy, Course
from app.services.references import conflict
from app.services.visibility import exclude_synthetic


def ensure_course_code_available(
    db: Session,
    college_id: uuid.UUID,
    code: str,
    *,
    exclude_id: uuid.UUID | None = None,
) -> None:
    """Raise a 409 problem when the college already has a course with ``code``."""
    statement = select(Course.id).where(Course.college_id == college_id, Course.code == code)
    if exclude_id is not None:
        statement = statement.where(Course.id != exclude_id)
    if db.execute(statement).first() is not None:
        conflict(f"Course code {code!r} is already in use for this college.")


def list_courses(
    db: Session,
    pagination: PaginationParams,
    *,
    settings: Settings | None = None,
    college_id: uuid.UUID | None = None,
    campus_id: uuid.UUID | None = None,
    admission_system: str | None = None,
    branch: str | None = None,
    degree_level: str | None = None,
    include_inactive: bool = False,
) -> tuple[list[Course], int]:
    """Filter courses by owner, system code, branch code and degree level.

    Public endpoints pass ``settings`` so synthetic rows are hidden in
    production; admin endpoints omit it.
    """
    statement = select(Course)
    if settings is not None:
        statement = exclude_synthetic(statement, Course.is_synthetic, settings)
    if not include_inactive:
        statement = statement.where(Course.is_active.is_(True))
    if college_id is not None:
        statement = statement.where(Course.college_id == college_id)
    if campus_id is not None:
        statement = statement.where(Course.campus_id == campus_id)
    if admission_system:
        statement = statement.join(
            AdmissionSystem, Course.admission_system_id == AdmissionSystem.id
        ).where(AdmissionSystem.code == admission_system)
    if branch:
        statement = statement.join(BranchTaxonomy, Course.branch_id == BranchTaxonomy.id).where(
            BranchTaxonomy.code == branch
        )
    if degree_level:
        statement = statement.where(Course.degree_level == degree_level)
    statement = statement.order_by(Course.name, Course.id)
    return paginate(db, statement, pagination)
