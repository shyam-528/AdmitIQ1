"""Admin fee management: list, read, create, version and review."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Response

from app.api.pagination import Pagination, set_total_count
from app.api.problem_responses import problem_responses
from app.api.v1.admin.deps import AdminOrReviewer, AdminUser
from app.core.security import DbSession
from app.db.models import FeeStructure
from app.db.models.enums import FeeType, VerificationStatus
from app.schemas.sourced import DecisionRequest, FeeAdminRead, FeeCreate, FeeUpdate
from app.services.audit import record_admin_action, row_state
from app.services.references import get_or_404
from app.services.sourced import (
    carried_values,
    compute_content_hash,
    decide_row,
    list_fees,
    validate_fee_values,
    version_row,
)

router = APIRouter(prefix="/admin/fees", tags=["admin: fees"])


@router.get(
    "",
    response_model=list[FeeAdminRead],
    summary="List fees in every verification status",
    responses=problem_responses(401, 403, 422),
)
def admin_list_fees(
    response: Response,
    pagination: Pagination,
    db: DbSession,
    actor: AdminOrReviewer,
    college_id: uuid.UUID | None = None,
    course_id: uuid.UUID | None = None,
    academic_year: int | None = None,
    fee_type: FeeType | None = None,
    verification_status: VerificationStatus | None = None,
) -> list[FeeAdminRead]:
    """Unlike the public listing this includes pending, rejected and superseded rows."""
    rows, total = list_fees(
        db,
        pagination,
        college_id=college_id,
        course_id=course_id,
        academic_year=academic_year,
        fee_type=fee_type,
        verification_status=verification_status,
    )
    set_total_count(response, total)
    return [FeeAdminRead.model_validate(row) for row in rows]


@router.get(
    "/{fee_id}",
    response_model=FeeAdminRead,
    summary="Get a fee",
    responses=problem_responses(401, 403, 404),
)
def admin_read_fee(fee_id: uuid.UUID, db: DbSession, actor: AdminOrReviewer) -> FeeAdminRead:
    """Return one fee row in any verification status."""
    return FeeAdminRead.model_validate(get_or_404(db, FeeStructure, fee_id, "Fee"))


@router.post(
    "",
    response_model=FeeAdminRead,
    status_code=201,
    summary="Create a fee",
    responses=problem_responses(401, 403, 422),
)
def admin_create_fee(payload: FeeCreate, db: DbSession, actor: AdminUser) -> FeeAdminRead:
    """Create a sourced fee row; it always starts as ``pending_review``."""
    values = payload.model_dump()
    validate_fee_values(db, values)
    fee = FeeStructure(
        **values,
        verification_status=VerificationStatus.PENDING_REVIEW,
        raw_row=payload.model_dump(mode="json"),
    )
    fee.content_hash = compute_content_hash(fee)
    db.add(fee)
    db.flush()
    record_admin_action(
        db,
        actor=actor,
        action="fee.created",
        entity_type="fee",
        entity_id=fee.id,
        summary=f"Created fee {fee.fee_type.value} {fee.amount} for {fee.academic_year}",
        after_state=row_state(fee),
    )
    return FeeAdminRead.model_validate(fee)


@router.patch(
    "/{fee_id}",
    response_model=FeeAdminRead,
    summary="Version a fee",
    responses=problem_responses(401, 403, 404, 409, 422),
)
def admin_update_fee(
    fee_id: uuid.UUID, payload: FeeUpdate, db: DbSession, actor: AdminUser
) -> FeeAdminRead:
    """Never overwrites: inserts a new ``pending_review`` version.

    The old row is superseded only when the new version is approved. A rejected
    row cannot be versioned; create a new row instead.
    """
    fee = get_or_404(db, FeeStructure, fee_id, "Fee")
    values = carried_values(fee)
    values.update(payload.model_dump(exclude_unset=True))
    validate_fee_values(db, values)
    before = row_state(fee)
    new_fee = version_row(db, fee, values)
    record_admin_action(
        db,
        actor=actor,
        action="fee.versioned",
        entity_type="fee",
        entity_id=new_fee.id,
        summary=f"Versioned fee {fee_id} as {new_fee.id}",
        before_state=before,
        after_state=row_state(new_fee),
    )
    return FeeAdminRead.model_validate(new_fee)


@router.post(
    "/{fee_id}/decision",
    response_model=FeeAdminRead,
    summary="Approve or reject a fee",
    responses=problem_responses(401, 403, 404, 409, 422),
)
def admin_decide_fee(
    fee_id: uuid.UUID, payload: DecisionRequest, db: DbSession, actor: AdminOrReviewer
) -> FeeAdminRead:
    """Record a review decision and append a verification log entry."""
    fee = get_or_404(db, FeeStructure, fee_id, "Fee")
    decide_row(
        db,
        fee,
        actor=actor,
        action=payload.action,
        reason=payload.reason,
        entity_type="fee",
        action_prefix="fee",
    )
    return FeeAdminRead.model_validate(fee)
