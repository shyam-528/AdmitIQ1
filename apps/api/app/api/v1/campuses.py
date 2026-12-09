"""Public campus listing (no authentication)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Query, Response

from app.api.deps import SettingsDep
from app.api.pagination import Pagination, set_total_count
from app.api.problem_responses import problem_responses
from app.core.security import DbSession
from app.schemas.catalog import CampusRead
from app.services.campuses import list_campuses

router = APIRouter(prefix="/campuses", tags=["campuses"])


@router.get(
    "",
    response_model=list[CampusRead],
    summary="List campuses",
    responses=problem_responses(422),
)
def read_campuses(
    response: Response,
    pagination: Pagination,
    db: DbSession,
    settings: SettingsDep,
    college_id: uuid.UUID | None = None,
    state: str | None = Query(default=None, max_length=128),
    city: str | None = Query(default=None, max_length=128),
) -> list[CampusRead]:
    """Filter campuses by college and location; ordered by name."""
    rows, total = list_campuses(
        db, pagination, settings=settings, college_id=college_id, state=state, city=city
    )
    set_total_count(response, total)
    return [CampusRead.model_validate(row) for row in rows]
