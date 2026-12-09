"""Admin campus management: list, read, create, update and delete."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Query, Response
from sqlalchemy import func, select

from app.api.pagination import Pagination, set_total_count
from app.api.problem_responses import problem_responses
from app.api.v1.admin.deps import AdminOrReviewer, AdminUser
from app.core.problems import ProblemError
from app.core.security import DbSession
from app.db.models import (
    AdmissionRecord,
    Campus,
    Course,
    FeeStructure,
    SavedCollege,
    SeatMatrix,
)
from app.schemas.catalog import CampusCreate, CampusRead, CampusUpdate
from app.services.audit import record_admin_action, row_state
from app.services.campuses import ensure_campus_code_available, list_campuses
from app.services.references import (
    conflict,
    get_or_404,
    require_college,
    require_source_document,
)

router = APIRouter(prefix="/admin/campuses", tags=["admin: campuses"])


@router.get(
    "",
    response_model=list[CampusRead],
    summary="List campuses",
    responses=problem_responses(401, 403, 422),
)
def admin_list_campuses(
    response: Response,
    pagination: Pagination,
    db: DbSession,
    actor: AdminOrReviewer,
    college_id: uuid.UUID | None = None,
    state: str | None = Query(default=None, max_length=128),
    city: str | None = Query(default=None, max_length=128),
) -> list[CampusRead]:
    """Filter campuses by college and location."""
    rows, total = list_campuses(db, pagination, college_id=college_id, state=state, city=city)
    set_total_count(response, total)
    return [CampusRead.model_validate(row) for row in rows]


@router.get(
    "/{campus_id}",
    response_model=CampusRead,
    summary="Get a campus",
    responses=problem_responses(401, 403, 404),
)
def admin_read_campus(campus_id: uuid.UUID, db: DbSession, actor: AdminOrReviewer) -> CampusRead:
    """Return one campus or a 404 problem."""
    return CampusRead.model_validate(get_or_404(db, Campus, campus_id, "Campus"))


@router.post(
    "",
    response_model=CampusRead,
    status_code=201,
    summary="Create a campus",
    responses=problem_responses(401, 403, 409, 422),
)
def admin_create_campus(payload: CampusCreate, db: DbSession, actor: AdminUser) -> CampusRead:
    """Create a campus under an existing college."""
    require_college(db, payload.college_id)
    if payload.source_document_id is not None:
        require_source_document(db, payload.source_document_id)
    ensure_campus_code_available(db, payload.college_id, payload.code)
    campus = Campus(**payload.model_dump())
    db.add(campus)
    db.flush()
    record_admin_action(
        db,
        actor=actor,
        action="campus.created",
        entity_type="campus",
        entity_id=campus.id,
        summary=f"Created campus {campus.code} ({campus.name})",
        after_state=row_state(campus),
    )
    return CampusRead.model_validate(campus)


@router.patch(
    "/{campus_id}",
    response_model=CampusRead,
    summary="Update a campus",
    responses=problem_responses(401, 403, 404, 409, 422),
)
def admin_update_campus(
    campus_id: uuid.UUID, payload: CampusUpdate, db: DbSession, actor: AdminUser
) -> CampusRead:
    """Apply a partial update; a campus cannot be moved to another college."""
    campus = get_or_404(db, Campus, campus_id, "Campus")
    updates = payload.model_dump(exclude_unset=True)
    if "code" in updates and updates["code"] is None:
        raise ProblemError(
            "validation-error", "Unprocessable Entity", 422, detail="'code' cannot be null."
        )
    if "name" in updates and updates["name"] is None:
        raise ProblemError(
            "validation-error", "Unprocessable Entity", 422, detail="'name' cannot be null."
        )
    if updates.get("source_document_id") is not None:
        require_source_document(db, updates["source_document_id"])
    if "code" in updates:
        ensure_campus_code_available(db, campus.college_id, updates["code"], exclude_id=campus.id)
    before = row_state(campus)
    for field, value in updates.items():
        setattr(campus, field, value)
    db.flush()
    record_admin_action(
        db,
        actor=actor,
        action="campus.updated",
        entity_type="campus",
        entity_id=campus.id,
        summary=f"Updated campus {campus.code}",
        before_state=before,
        after_state=row_state(campus),
    )
    return CampusRead.model_validate(campus)


CAMPUS_REFERENCING_MODELS = (Course, FeeStructure, AdmissionRecord, SeatMatrix, SavedCollege)


@router.delete(
    "/{campus_id}",
    status_code=204,
    summary="Delete an unreferenced campus",
    responses=problem_responses(401, 403, 404, 409),
)
def admin_delete_campus(campus_id: uuid.UUID, db: DbSession, actor: AdminUser) -> None:
    """Hard-delete a campus only when no row references it; otherwise a 409 problem."""
    campus = get_or_404(db, Campus, campus_id, "Campus")
    for model in CAMPUS_REFERENCING_MODELS:
        references = db.execute(
            select(func.count()).select_from(model).where(model.campus_id == campus.id)
        ).scalar_one()
        if references:
            conflict(
                f"Campus {campus_id} is referenced by {references} "
                f"{model.__tablename__} row(s) and cannot be deleted."
            )
    before = row_state(campus)
    db.delete(campus)
    db.flush()
    record_admin_action(
        db,
        actor=actor,
        action="campus.deleted",
        entity_type="campus",
        entity_id=campus_id,
        summary=f"Deleted campus {campus.code}",
        before_state=before,
    )
