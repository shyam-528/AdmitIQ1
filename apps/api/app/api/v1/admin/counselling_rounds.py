"""Admin counselling-round management: list, read, create, version and review."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Query, Response

from app.api.pagination import Pagination, set_total_count
from app.api.problem_responses import problem_responses
from app.api.v1.admin.deps import AdminOrReviewer, AdminUser
from app.core.security import DbSession
from app.db.models import CounsellingRound
from app.db.models.enums import VerificationStatus
from app.schemas.sourced import (
    CounsellingRoundAdminRead,
    CounsellingRoundCreate,
    CounsellingRoundUpdate,
    DecisionRequest,
)
from app.services.audit import record_admin_action, row_state
from app.services.references import get_or_404
from app.services.sourced import (
    carried_values,
    compute_content_hash,
    decide_row,
    list_counselling_rounds,
    validate_counselling_values,
    version_row,
)

router = APIRouter(prefix="/admin/counselling-rounds", tags=["admin: counselling rounds"])


@router.get(
    "",
    response_model=list[CounsellingRoundAdminRead],
    summary="List counselling rounds in every verification status",
    responses=problem_responses(401, 403, 422),
)
def admin_list_counselling_rounds(
    response: Response,
    pagination: Pagination,
    db: DbSession,
    actor: AdminOrReviewer,
    admission_system: str | None = Query(default=None, max_length=32),
    examination_year: int | None = None,
    round_code: str | None = Query(default=None, max_length=64),
    verification_status: VerificationStatus | None = None,
) -> list[CounsellingRoundAdminRead]:
    """Unlike the public listing this includes pending, rejected and superseded rows."""
    rows, total = list_counselling_rounds(
        db,
        pagination,
        admission_system=admission_system,
        examination_year=examination_year,
        round_code=round_code,
        verification_status=verification_status,
    )
    set_total_count(response, total)
    return [CounsellingRoundAdminRead.model_validate(row) for row in rows]


@router.get(
    "/{round_id}",
    response_model=CounsellingRoundAdminRead,
    summary="Get a counselling round",
    responses=problem_responses(401, 403, 404),
)
def admin_read_counselling_round(
    round_id: uuid.UUID, db: DbSession, actor: AdminOrReviewer
) -> CounsellingRoundAdminRead:
    """Return one round row in any verification status."""
    return CounsellingRoundAdminRead.model_validate(
        get_or_404(db, CounsellingRound, round_id, "Counselling round")
    )


@router.post(
    "",
    response_model=CounsellingRoundAdminRead,
    status_code=201,
    summary="Create a counselling round",
    responses=problem_responses(401, 403, 422),
)
def admin_create_counselling_round(
    payload: CounsellingRoundCreate, db: DbSession, actor: AdminUser
) -> CounsellingRoundAdminRead:
    """Create a sourced round row; it always starts as ``pending_review``."""
    values = payload.model_dump()
    validate_counselling_values(db, values)
    round_row = CounsellingRound(
        **values,
        verification_status=VerificationStatus.PENDING_REVIEW,
        raw_row=payload.model_dump(mode="json"),
    )
    round_row.content_hash = compute_content_hash(round_row)
    db.add(round_row)
    db.flush()
    record_admin_action(
        db,
        actor=actor,
        action="counselling_round.created",
        entity_type="counselling_round",
        entity_id=round_row.id,
        summary=(
            f"Created counselling round {round_row.round_code} for {round_row.examination_year}"
        ),
        after_state=row_state(round_row),
    )
    return CounsellingRoundAdminRead.model_validate(round_row)


@router.patch(
    "/{round_id}",
    response_model=CounsellingRoundAdminRead,
    summary="Version a counselling round",
    responses=problem_responses(401, 403, 404, 409, 422),
)
def admin_update_counselling_round(
    round_id: uuid.UUID, payload: CounsellingRoundUpdate, db: DbSession, actor: AdminUser
) -> CounsellingRoundAdminRead:
    """Never overwrites: inserts a new ``pending_review`` version.

    The old row is superseded only when the new version is approved. A rejected
    row cannot be versioned; create a new row instead.
    """
    round_row = get_or_404(db, CounsellingRound, round_id, "Counselling round")
    values = carried_values(round_row)
    values.update(payload.model_dump(exclude_unset=True))
    validate_counselling_values(db, values)
    before = row_state(round_row)
    new_round = version_row(db, round_row, values)
    record_admin_action(
        db,
        actor=actor,
        action="counselling_round.versioned",
        entity_type="counselling_round",
        entity_id=new_round.id,
        summary=f"Versioned counselling round {round_id} as {new_round.id}",
        before_state=before,
        after_state=row_state(new_round),
    )
    return CounsellingRoundAdminRead.model_validate(new_round)


@router.post(
    "/{round_id}/decision",
    response_model=CounsellingRoundAdminRead,
    summary="Approve or reject a counselling round",
    responses=problem_responses(401, 403, 404, 409, 422),
)
def admin_decide_counselling_round(
    round_id: uuid.UUID, payload: DecisionRequest, db: DbSession, actor: AdminOrReviewer
) -> CounsellingRoundAdminRead:
    """Record a review decision and append a verification log entry."""
    round_row = get_or_404(db, CounsellingRound, round_id, "Counselling round")
    decide_row(
        db,
        round_row,
        actor=actor,
        action=payload.action,
        reason=payload.reason,
        entity_type="counselling_round",
        action_prefix="counselling_round",
    )
    return CounsellingRoundAdminRead.model_validate(round_row)
