"""Public fee listing: verified rows only (no authentication)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Query, Response

from app.api.deps import SettingsDep
from app.api.pagination import Pagination, set_total_count
from app.api.problem_responses import problem_responses
from app.core.security import DbSession
from app.db.models.enums import FeeType
from app.schemas.sourced import FeePublicRead
from app.services.sourced import list_fees

router = APIRouter(prefix="/fees", tags=["fees"])


@router.get(
    "",
    response_model=list[FeePublicRead],
    summary="List verified fees",
    responses=problem_responses(422),
)
def read_fees(
    response: Response,
    pagination: Pagination,
    db: DbSession,
    settings: SettingsDep,
    college_id: uuid.UUID | None = None,
    course_id: uuid.UUID | None = None,
    academic_year: int | None = Query(default=None, ge=1900, le=2200),
    fee_type: FeeType | None = None,
) -> list[FeePublicRead]:
    """Return only ``auto_verified`` and ``approved`` fees, never superseded rows."""
    rows, total = list_fees(
        db,
        pagination,
        settings=settings,
        college_id=college_id,
        course_id=course_id,
        academic_year=academic_year,
        fee_type=fee_type,
        verified_only=True,
    )
    set_total_count(response, total)
    return [FeePublicRead.model_validate(row) for row in rows]
