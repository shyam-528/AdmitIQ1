"""Public course listing (no authentication)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Query, Response

from app.api.deps import SettingsDep
from app.api.pagination import Pagination, set_total_count
from app.api.problem_responses import problem_responses
from app.core.security import DbSession
from app.schemas.catalog import CourseRead
from app.services.courses import list_courses

router = APIRouter(prefix="/courses", tags=["courses"])


@router.get(
    "",
    response_model=list[CourseRead],
    summary="List courses",
    responses=problem_responses(422),
)
def read_courses(
    response: Response,
    pagination: Pagination,
    db: DbSession,
    settings: SettingsDep,
    college_id: uuid.UUID | None = None,
    campus_id: uuid.UUID | None = None,
    admission_system: str | None = Query(
        default=None, max_length=32, description="Admission system code, e.g. TNEA."
    ),
    branch: str | None = Query(default=None, max_length=64, description="Branch taxonomy code."),
    degree_level: str | None = Query(default=None, max_length=32),
) -> list[CourseRead]:
    """Filter courses by owner, system code, branch code and degree level.

    Codes are matched exactly; inactive courses are always hidden from students
    (the admin listing includes them).
    """
    rows, total = list_courses(
        db,
        pagination,
        settings=settings,
        college_id=college_id,
        campus_id=campus_id,
        admission_system=admission_system,
        branch=branch,
        degree_level=degree_level,
    )
    set_total_count(response, total)
    return [CourseRead.model_validate(row) for row in rows]
