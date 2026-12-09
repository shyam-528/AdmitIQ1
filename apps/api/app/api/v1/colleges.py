"""Public college search and detail endpoints (no authentication)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Query, Response

from app.api.deps import SettingsDep
from app.api.pagination import Pagination, set_total_count
from app.api.problem_responses import problem_responses
from app.core.security import DbSession
from app.schemas.catalog import CollegeDetail, CollegeSummary
from app.services.colleges import get_college_detail, list_colleges

router = APIRouter(prefix="/colleges", tags=["colleges"])


@router.get(
    "",
    response_model=list[CollegeSummary],
    summary="Search colleges",
    responses=problem_responses(422),
)
def search_colleges(
    response: Response,
    pagination: Pagination,
    db: DbSession,
    settings: SettingsDep,
    q: str | None = Query(
        default=None,
        max_length=200,
        description="Case-insensitive match on name, short name, code or an alias.",
    ),
    state: str | None = Query(default=None, max_length=128),
    city: str | None = Query(default=None, max_length=128),
    ownership: str | None = Query(default=None, max_length=64),
    admission_system: str | None = Query(
        default=None, max_length=32, description="Admission system code, e.g. TNEA."
    ),
    branch: str | None = Query(
        default=None, max_length=64, description="Branch taxonomy code offered by a course."
    ),
) -> list[CollegeSummary]:
    """Search colleges.

    ``q`` is case-insensitive; every other filter is an exact match.
    ``state`` and ``city`` match any campus of the college;
    ``admission_system`` and ``branch`` match any course. Inactive colleges are
    always hidden from students (the admin listing includes them). The total
    number of matches is returned in the ``X-Total-Count`` header.
    """
    rows, total = list_colleges(
        db,
        pagination,
        settings=settings,
        q=q,
        state=state,
        city=city,
        ownership=ownership,
        admission_system=admission_system,
        branch=branch,
    )
    set_total_count(response, total)
    return [CollegeSummary.model_validate(row) for row in rows]


@router.get(
    "/{college_id}",
    response_model=CollegeDetail,
    summary="Get a college",
    responses=problem_responses(404),
)
def read_college(
    college_id: uuid.UUID,
    db: DbSession,
    settings: SettingsDep,
) -> CollegeDetail:
    """Return a college with its campuses, courses, placements and latest fees.

    Inactive courses are always hidden from students (the admin detail view
    includes them). Synthetic fixture rows are hidden when the API runs with
    ``ENV=production``.
    """
    return get_college_detail(db, college_id, settings=settings)
