"""Admin college management: list, read, create, update and deactivate."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Query, Response

from app.api.pagination import Pagination, set_total_count
from app.api.problem_responses import problem_responses
from app.api.v1.admin.deps import AdminOrReviewer, AdminUser
from app.core.problems import ProblemError
from app.core.security import DbSession
from app.db.models import College
from app.schemas.catalog import CollegeCreate, CollegeDetail, CollegeSummary, CollegeUpdate
from app.services.audit import record_admin_action, row_state
from app.services.colleges import (
    ensure_college_code_available,
    get_college_detail,
    list_colleges,
)
from app.services.references import get_or_404, require_source_document

router = APIRouter(prefix="/admin/colleges", tags=["admin: colleges"])


@router.get(
    "",
    response_model=list[CollegeSummary],
    summary="List colleges including inactive ones",
    responses=problem_responses(401, 403, 422),
)
def admin_list_colleges(
    response: Response,
    pagination: Pagination,
    db: DbSession,
    actor: AdminOrReviewer,
    q: str | None = Query(default=None, max_length=200),
    state: str | None = Query(default=None, max_length=128),
    city: str | None = Query(default=None, max_length=128),
    ownership: str | None = Query(default=None, max_length=64),
    admission_system: str | None = Query(default=None, max_length=32),
    branch: str | None = Query(default=None, max_length=64),
) -> list[CollegeSummary]:
    """Same filters as the public search, but inactive colleges are included."""
    rows, total = list_colleges(
        db,
        pagination,
        q=q,
        state=state,
        city=city,
        ownership=ownership,
        admission_system=admission_system,
        branch=branch,
        include_inactive=True,
    )
    set_total_count(response, total)
    return [CollegeSummary.model_validate(row) for row in rows]


@router.get(
    "/{college_id}",
    response_model=CollegeDetail,
    summary="Get a college including inactive data",
    responses=problem_responses(401, 403, 404),
)
def admin_read_college(
    college_id: uuid.UUID, db: DbSession, actor: AdminOrReviewer
) -> CollegeDetail:
    """Return the college detail view regardless of active state."""
    return get_college_detail(db, college_id, include_inactive_courses=True)


@router.post(
    "",
    response_model=CollegeSummary,
    status_code=201,
    summary="Create a college",
    responses=problem_responses(401, 403, 409, 422),
)
def admin_create_college(payload: CollegeCreate, db: DbSession, actor: AdminUser) -> CollegeSummary:
    """Create a college. The code must be unique."""
    if payload.source_document_id is not None:
        require_source_document(db, payload.source_document_id)
    ensure_college_code_available(db, payload.code)
    college = College(**payload.model_dump())
    db.add(college)
    db.flush()
    record_admin_action(
        db,
        actor=actor,
        action="college.created",
        entity_type="college",
        entity_id=college.id,
        summary=f"Created college {college.code} ({college.name})",
        after_state=row_state(college),
    )
    return CollegeSummary.model_validate(college)


@router.patch(
    "/{college_id}",
    response_model=CollegeSummary,
    summary="Update a college",
    responses=problem_responses(401, 403, 404, 409, 422),
)
def admin_update_college(
    college_id: uuid.UUID, payload: CollegeUpdate, db: DbSession, actor: AdminUser
) -> CollegeSummary:
    """Apply a partial update; ``code`` and ``name`` cannot be nulled."""
    college = get_or_404(db, College, college_id, "College")
    updates = payload.model_dump(exclude_unset=True)
    if "code" in updates and updates["code"] is None:
        raise ProblemError(
            "validation-error", "Unprocessable Entity", 422, detail="'code' cannot be null."
        )
    if "name" in updates and updates["name"] is None:
        raise ProblemError(
            "validation-error", "Unprocessable Entity", 422, detail="'name' cannot be null."
        )
    if "code" in updates and updates["code"] != college.code:
        raise ProblemError(
            "conflict",
            "Conflict",
            409,
            detail=(
                "The college code is part of the admission-record natural key "
                "and cannot change; create a new college instead."
            ),
        )
    if updates.get("source_document_id") is not None:
        require_source_document(db, updates["source_document_id"])
    before = row_state(college)
    for field, value in updates.items():
        setattr(college, field, value)
    db.flush()
    record_admin_action(
        db,
        actor=actor,
        action="college.updated",
        entity_type="college",
        entity_id=college.id,
        summary=f"Updated college {college.code}",
        before_state=before,
        after_state=row_state(college),
    )
    return CollegeSummary.model_validate(college)


@router.delete(
    "/{college_id}",
    status_code=204,
    summary="Deactivate a college",
    responses=problem_responses(401, 403, 404),
)
def admin_deactivate_college(college_id: uuid.UUID, db: DbSession, actor: AdminUser) -> None:
    """Mark the college inactive (``is_active=false``); colleges are never hard-deleted."""
    college = get_or_404(db, College, college_id, "College")
    before = row_state(college)
    college.is_active = False
    db.flush()
    record_admin_action(
        db,
        actor=actor,
        action="college.deactivated",
        entity_type="college",
        entity_id=college.id,
        summary=f"Deactivated college {college.code}",
        before_state=before,
        after_state=row_state(college),
    )
