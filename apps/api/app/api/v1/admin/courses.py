"""Admin course management: list, read, create, update and deactivate."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Query, Response
from sqlalchemy.orm import Session

from app.api.pagination import Pagination, set_total_count
from app.api.problem_responses import problem_responses
from app.api.v1.admin.deps import AdminOrReviewer, AdminUser
from app.core.problems import ProblemError
from app.core.security import DbSession
from app.db.models import Course
from app.schemas.catalog import CourseCreate, CourseRead, CourseUpdate
from app.services.audit import record_admin_action, row_state
from app.services.courses import ensure_course_code_available, list_courses
from app.services.references import (
    get_or_404,
    require_admission_system,
    require_branch,
    require_campus_of_college,
    require_college,
    require_source_document,
)

router = APIRouter(prefix="/admin/courses", tags=["admin: courses"])


@router.get(
    "",
    response_model=list[CourseRead],
    summary="List courses including inactive ones",
    responses=problem_responses(401, 403, 422),
)
def admin_list_courses(
    response: Response,
    pagination: Pagination,
    db: DbSession,
    actor: AdminOrReviewer,
    college_id: uuid.UUID | None = None,
    campus_id: uuid.UUID | None = None,
    admission_system: str | None = Query(default=None, max_length=32),
    branch: str | None = Query(default=None, max_length=64),
    degree_level: str | None = Query(default=None, max_length=32),
) -> list[CourseRead]:
    """Same filters as the public listing; inactive courses are always included."""
    rows, total = list_courses(
        db,
        pagination,
        college_id=college_id,
        campus_id=campus_id,
        admission_system=admission_system,
        branch=branch,
        degree_level=degree_level,
        include_inactive=True,
    )
    set_total_count(response, total)
    return [CourseRead.model_validate(row) for row in rows]


@router.get(
    "/{course_id}",
    response_model=CourseRead,
    summary="Get a course",
    responses=problem_responses(401, 403, 404),
)
def admin_read_course(course_id: uuid.UUID, db: DbSession, actor: AdminOrReviewer) -> CourseRead:
    """Return one course or a 404 problem."""
    return CourseRead.model_validate(get_or_404(db, Course, course_id, "Course"))


def _validate_course_references(
    db: Session,
    *,
    college_id: uuid.UUID,
    campus_id: uuid.UUID | None,
    branch_id: uuid.UUID | None,
    admission_system_id: uuid.UUID | None,
    source_document_id: uuid.UUID | None,
) -> None:
    require_college(db, college_id)
    if campus_id is not None:
        require_campus_of_college(db, campus_id, college_id)
    if branch_id is not None:
        require_branch(db, branch_id)
    if admission_system_id is not None:
        require_admission_system(db, admission_system_id)
    if source_document_id is not None:
        require_source_document(db, source_document_id)


@router.post(
    "",
    response_model=CourseRead,
    status_code=201,
    summary="Create a course",
    responses=problem_responses(401, 403, 409, 422),
)
def admin_create_course(payload: CourseCreate, db: DbSession, actor: AdminUser) -> CourseRead:
    """Create a course under an existing college and campus."""
    _validate_course_references(
        db,
        college_id=payload.college_id,
        campus_id=payload.campus_id,
        branch_id=payload.branch_id,
        admission_system_id=payload.admission_system_id,
        source_document_id=payload.source_document_id,
    )
    ensure_course_code_available(db, payload.college_id, payload.code)
    course = Course(**payload.model_dump())
    db.add(course)
    db.flush()
    record_admin_action(
        db,
        actor=actor,
        action="course.created",
        entity_type="course",
        entity_id=course.id,
        summary=f"Created course {course.code} ({course.name})",
        after_state=row_state(course),
    )
    return CourseRead.model_validate(course)


@router.patch(
    "/{course_id}",
    response_model=CourseRead,
    summary="Update a course",
    responses=problem_responses(401, 403, 404, 409, 422),
)
def admin_update_course(
    course_id: uuid.UUID, payload: CourseUpdate, db: DbSession, actor: AdminUser
) -> CourseRead:
    """Apply a partial update; a course cannot be moved to another college."""
    course = get_or_404(db, Course, course_id, "Course")
    updates = payload.model_dump(exclude_unset=True)
    if "code" in updates and updates["code"] is None:
        raise ProblemError(
            "validation-error", "Unprocessable Entity", 422, detail="'code' cannot be null."
        )
    if "name" in updates and updates["name"] is None:
        raise ProblemError(
            "validation-error", "Unprocessable Entity", 422, detail="'name' cannot be null."
        )
    if "code" in updates and updates["code"] != course.code:
        raise ProblemError(
            "conflict",
            "Conflict",
            409,
            detail=(
                "The course code is part of the admission-record natural key "
                "and cannot change; create a new course instead."
            ),
        )
    _validate_course_references(
        db,
        college_id=course.college_id,
        campus_id=updates.get("campus_id", course.campus_id),
        branch_id=updates.get("branch_id", course.branch_id),
        admission_system_id=updates.get("admission_system_id", course.admission_system_id),
        source_document_id=updates.get("source_document_id", course.source_document_id),
    )
    before = row_state(course)
    for field, value in updates.items():
        setattr(course, field, value)
    db.flush()
    record_admin_action(
        db,
        actor=actor,
        action="course.updated",
        entity_type="course",
        entity_id=course.id,
        summary=f"Updated course {course.code}",
        before_state=before,
        after_state=row_state(course),
    )
    return CourseRead.model_validate(course)


@router.delete(
    "/{course_id}",
    status_code=204,
    summary="Deactivate a course",
    responses=problem_responses(401, 403, 404),
)
def admin_deactivate_course(course_id: uuid.UUID, db: DbSession, actor: AdminUser) -> None:
    """Mark the course inactive (``is_active=false``); courses are never hard-deleted."""
    course = get_or_404(db, Course, course_id, "Course")
    before = row_state(course)
    course.is_active = False
    db.flush()
    record_admin_action(
        db,
        actor=actor,
        action="course.deactivated",
        entity_type="course",
        entity_id=course.id,
        summary=f"Deactivated course {course.code}",
        before_state=before,
        after_state=row_state(course),
    )
