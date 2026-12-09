"""Admin eligibility-rule management: list, read, create, version and review."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Query, Response

from app.api.pagination import Pagination, set_total_count
from app.api.problem_responses import problem_responses
from app.api.v1.admin.deps import AdminOrReviewer, AdminUser
from app.core.security import DbSession
from app.db.models import EligibilityRule
from app.db.models.enums import VerificationStatus
from app.schemas.sourced import (
    DecisionRequest,
    EligibilityRuleAdminRead,
    EligibilityRuleCreate,
    EligibilityRuleUpdate,
)
from app.services.audit import record_admin_action, row_state
from app.services.references import get_or_404
from app.services.sourced import (
    carried_values,
    compute_content_hash,
    decide_row,
    list_eligibility_rules,
    validate_eligibility_values,
    version_row,
)

router = APIRouter(prefix="/admin/eligibility-rules", tags=["admin: eligibility rules"])


@router.get(
    "",
    response_model=list[EligibilityRuleAdminRead],
    summary="List eligibility rules in every verification status",
    responses=problem_responses(401, 403, 422),
)
def admin_list_eligibility_rules(
    response: Response,
    pagination: Pagination,
    db: DbSession,
    actor: AdminOrReviewer,
    admission_system: str | None = Query(default=None, max_length=32),
    examination_year: int | None = None,
    college_id: uuid.UUID | None = None,
    course_id: uuid.UUID | None = None,
    rule_code: str | None = Query(default=None, max_length=64),
    verification_status: VerificationStatus | None = None,
) -> list[EligibilityRuleAdminRead]:
    """Unlike the public listing this includes pending, rejected and superseded rows."""
    rows, total = list_eligibility_rules(
        db,
        pagination,
        admission_system=admission_system,
        examination_year=examination_year,
        college_id=college_id,
        course_id=course_id,
        rule_code=rule_code,
        verification_status=verification_status,
    )
    set_total_count(response, total)
    return [EligibilityRuleAdminRead.model_validate(row) for row in rows]


@router.get(
    "/{rule_id}",
    response_model=EligibilityRuleAdminRead,
    summary="Get an eligibility rule",
    responses=problem_responses(401, 403, 404),
)
def admin_read_eligibility_rule(
    rule_id: uuid.UUID, db: DbSession, actor: AdminOrReviewer
) -> EligibilityRuleAdminRead:
    """Return one rule row in any verification status."""
    return EligibilityRuleAdminRead.model_validate(
        get_or_404(db, EligibilityRule, rule_id, "Eligibility rule")
    )


@router.post(
    "",
    response_model=EligibilityRuleAdminRead,
    status_code=201,
    summary="Create an eligibility rule",
    responses=problem_responses(401, 403, 422),
)
def admin_create_eligibility_rule(
    payload: EligibilityRuleCreate, db: DbSession, actor: AdminUser
) -> EligibilityRuleAdminRead:
    """Create a sourced rule row; it always starts as ``pending_review``."""
    values = payload.model_dump()
    validate_eligibility_values(db, values)
    rule = EligibilityRule(
        **values,
        verification_status=VerificationStatus.PENDING_REVIEW,
        raw_row=payload.model_dump(mode="json"),
    )
    rule.content_hash = compute_content_hash(rule)
    db.add(rule)
    db.flush()
    record_admin_action(
        db,
        actor=actor,
        action="eligibility_rule.created",
        entity_type="eligibility_rule",
        entity_id=rule.id,
        summary=f"Created eligibility rule {rule.rule_code} for {rule.examination_year}",
        after_state=row_state(rule),
    )
    return EligibilityRuleAdminRead.model_validate(rule)


@router.patch(
    "/{rule_id}",
    response_model=EligibilityRuleAdminRead,
    summary="Version an eligibility rule",
    responses=problem_responses(401, 403, 404, 409, 422),
)
def admin_update_eligibility_rule(
    rule_id: uuid.UUID, payload: EligibilityRuleUpdate, db: DbSession, actor: AdminUser
) -> EligibilityRuleAdminRead:
    """Never overwrites: inserts a new ``pending_review`` version.

    The old row is superseded only when the new version is approved. A rejected
    row cannot be versioned; create a new row instead.
    """
    rule = get_or_404(db, EligibilityRule, rule_id, "Eligibility rule")
    values = carried_values(rule)
    values.update(payload.model_dump(exclude_unset=True))
    validate_eligibility_values(db, values)
    before = row_state(rule)
    new_rule = version_row(db, rule, values)
    record_admin_action(
        db,
        actor=actor,
        action="eligibility_rule.versioned",
        entity_type="eligibility_rule",
        entity_id=new_rule.id,
        summary=f"Versioned eligibility rule {rule_id} as {new_rule.id}",
        before_state=before,
        after_state=row_state(new_rule),
    )
    return EligibilityRuleAdminRead.model_validate(new_rule)


@router.post(
    "/{rule_id}/decision",
    response_model=EligibilityRuleAdminRead,
    summary="Approve or reject an eligibility rule",
    responses=problem_responses(401, 403, 404, 409, 422),
)
def admin_decide_eligibility_rule(
    rule_id: uuid.UUID, payload: DecisionRequest, db: DbSession, actor: AdminOrReviewer
) -> EligibilityRuleAdminRead:
    """Record a review decision and append a verification log entry."""
    rule = get_or_404(db, EligibilityRule, rule_id, "Eligibility rule")
    decide_row(
        db,
        rule,
        actor=actor,
        action=payload.action,
        reason=payload.reason,
        entity_type="eligibility_rule",
        action_prefix="eligibility_rule",
    )
    return EligibilityRuleAdminRead.model_validate(rule)
