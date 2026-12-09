"""Public counselling-event listing: verified rows only (no authentication)."""

from __future__ import annotations

from fastapi import APIRouter, Query, Response

from app.api.deps import SettingsDep
from app.api.pagination import Pagination, set_total_count
from app.api.problem_responses import problem_responses
from app.core.security import DbSession
from app.schemas.sourced import CounsellingRoundPublicRead
from app.services.sourced import list_counselling_rounds

router = APIRouter(prefix="/counselling-events", tags=["counselling"])


@router.get(
    "",
    response_model=list[CounsellingRoundPublicRead],
    summary="List verified counselling events",
    responses=problem_responses(422),
)
def read_counselling_events(
    response: Response,
    pagination: Pagination,
    db: DbSession,
    settings: SettingsDep,
    admission_system: str | None = Query(
        default=None, max_length=32, description="Admission system code, e.g. TNEA."
    ),
    examination_year: int | None = Query(default=None, ge=1900, le=2200),
    round_code: str | None = Query(default=None, max_length=64),
) -> list[CounsellingRoundPublicRead]:
    """Return only ``auto_verified`` and ``approved`` rounds, never superseded rows."""
    rows, total = list_counselling_rounds(
        db,
        pagination,
        settings=settings,
        admission_system=admission_system,
        examination_year=examination_year,
        round_code=round_code,
        verified_only=True,
    )
    set_total_count(response, total)
    return [CounsellingRoundPublicRead.model_validate(row) for row in rows]
