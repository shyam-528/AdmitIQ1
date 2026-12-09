"""Public eligibility-rule listing: verified rows only (no authentication)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Query, Response

from app.api.deps import SettingsDep
from app.api.pagination import Pagination, set_total_count
from app.api.problem_responses import problem_responses
from app.core.security import DbSession
from app.schemas.sourced import EligibilityRulePublicRead
from app.services.sourced import list_eligibility_rules

router = APIRouter(prefix="/eligibility-rules", tags=["eligibility-rules"])


@router.get(
    "",
    response_model=list[EligibilityRulePublicRead],
    summary="List verified eligibility rules",
    responses=problem_responses(422),
)
def read_eligibility_rules(
    response: Response,
    pagination: Pagination,
    db: DbSession,
    settings: SettingsDep,
    admission_system: str | None = Query(
        default=None, max_length=32, description="Admission system code, e.g. TNEA."
    ),
    examination_year: int | None = Query(default=None, ge=1900, le=2200),
    college_id: uuid.UUID | None = None,
    course_id: uuid.UUID | None = None,
    rule_code: str | None = Query(default=None, max_length=64),
) -> list[EligibilityRulePublicRead]:
    """Return only ``auto_verified`` and ``approved`` rules, never superseded rows."""
    rows, total = list_eligibility_rules(
        db,
        pagination,
        settings=settings,
        admission_system=admission_system,
        examination_year=examination_year,
        college_id=college_id,
        course_id=course_id,
        rule_code=rule_code,
        verified_only=True,
    )
    set_total_count(response, total)
    return [EligibilityRulePublicRead.model_validate(row) for row in rows]
