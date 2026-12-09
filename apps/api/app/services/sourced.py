"""Versioning, review decisions and list queries for sourced data rows.

Fees, eligibility rules and counselling rounds are append-only: editing a row
inserts a new version (``pending_review``); the old version is marked
``superseded`` only once the new one is approved, and keeps its status when the
new one is rejected. Students only ever see ``auto_verified`` and ``approved``
rows; the admin views show every status.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any, Literal, cast

from sqlalchemy import inspect as sa_inspect
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.pagination import PaginationParams, paginate
from app.core.config import Settings
from app.core.problems import ProblemError
from app.db.models import (
    AdmissionSystem,
    CounsellingRound,
    EligibilityRule,
    FeeStructure,
    User,
    VerificationLog,
)
from app.db.models.base import Base
from app.db.models.enums import (
    FeeType,
    VerificationAction,
    VerificationStatus,
)
from app.services.audit import json_safe, record_admin_action
from app.services.references import (
    require_admission_system,
    require_campus_of_college,
    require_college,
    require_course,
    require_course_of_college,
    require_source_document,
)
from app.services.visibility import exclude_synthetic

VERIFIED_STATUSES = (VerificationStatus.AUTO_VERIFIED, VerificationStatus.APPROVED)

SourcedRow = FeeStructure | EligibilityRule | CounsellingRound

# Fields that describe the review/version lifecycle rather than the data, so
# they are neither hashed nor copied into the next version.
VERSION_EXCLUDED_COLUMNS = frozenset(
    {
        "id",
        "created_at",
        "updated_at",
        "verification_status",
        "verified_by_id",
        "verified_at",
        "supersedes_id",
        "content_hash",
    }
)


def compute_content_hash(row: Base) -> str:
    """SHA-256 of the row's data columns, stable across versions."""
    mapper = sa_inspect(type(row))
    payload = {
        attribute.key: json_safe(getattr(row, attribute.key))
        for attribute in mapper.column_attrs
        if attribute.key not in VERSION_EXCLUDED_COLUMNS
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def carried_values(row: Base) -> dict[str, Any]:
    """Every data column of ``row``, ready to seed the next version."""
    mapper = sa_inspect(type(row))
    return {
        attribute.key: getattr(row, attribute.key)
        for attribute in mapper.column_attrs
        if attribute.key not in VERSION_EXCLUDED_COLUMNS
    }


def version_row[T: (FeeStructure, EligibilityRule, CounsellingRound)](
    db: Session, row: T, values: Mapping[str, Any]
) -> T:
    """Insert the next version of ``row`` without superseding it yet.

    The predecessor stays in its current status (and remains visible to the
    admin) until the successor is approved; a rejected successor leaves it
    untouched. A superseded row cannot be edited, and a rejected row cannot be
    versioned either - create a new row instead. ``values`` must be the
    complete data columns of the new version.
    """
    if row.verification_status is VerificationStatus.SUPERSEDED:
        raise ProblemError(
            "conflict",
            "Conflict",
            409,
            detail="A superseded row cannot be edited; edit its newest version instead.",
        )
    if row.verification_status is VerificationStatus.REJECTED:
        raise ProblemError(
            "conflict",
            "Conflict",
            409,
            detail="A rejected row cannot be versioned; create a new row instead.",
        )
    model = cast(Any, type(row))
    has_successor = (
        db.execute(select(model.id).where(model.supersedes_id == row.id).limit(1)).first()
        is not None
    )
    if has_successor:
        raise ProblemError(
            "conflict",
            "Conflict",
            409,
            detail="This row already has a newer version; edit that version instead.",
        )
    new_row = cast(T, cast(Any, type(row))(**values))
    new_row.supersedes_id = row.id
    new_row.verification_status = VerificationStatus.PENDING_REVIEW
    new_row.verified_by_id = None
    new_row.verified_at = None
    new_row.content_hash = compute_content_hash(new_row)
    db.add(new_row)
    db.flush()
    return new_row


def _supersede_ancestors[T: (FeeStructure, EligibilityRule, CounsellingRound)](
    db: Session, row: T, *, actor: User, entity_type: str
) -> None:
    """Mark every ancestor of an approved version superseded and log each change.

    The whole ``supersedes`` chain is walked, not just the direct predecessor:
    a rejected or pending version in the middle must not leave an older
    approved ancestor visible to students. Already-superseded ancestors are
    skipped but the walk continues past them. A ``seen`` set guards against a
    malformed cyclic chain.
    """
    seen = {row.id}
    ancestor_id = row.supersedes_id
    while ancestor_id is not None and ancestor_id not in seen:
        seen.add(ancestor_id)
        ancestor = db.get(cast(Any, type(row)), ancestor_id)
        if ancestor is None:
            return
        if ancestor.verification_status is not VerificationStatus.SUPERSEDED:
            previous_status = ancestor.verification_status
            ancestor.verification_status = VerificationStatus.SUPERSEDED
            db.add(
                VerificationLog(
                    source_document_id=ancestor.source_document_id,
                    actor_id=actor.id,
                    action=VerificationAction.SUPERSEDE,
                    previous_status=previous_status,
                    new_status=VerificationStatus.SUPERSEDED,
                    reason=f"Superseded by approved version {row.id}.",
                    details={
                        "entity_type": entity_type,
                        "entity_id": str(ancestor.id),
                        "superseded_by": str(row.id),
                    },
                )
            )
        ancestor_id = ancestor.supersedes_id


def decide_row[T: (FeeStructure, EligibilityRule, CounsellingRound)](
    db: Session,
    row: T,
    *,
    actor: User,
    action: Literal["approve", "reject"],
    reason: str | None,
    entity_type: str,
    action_prefix: str,
) -> T:
    """Set the review outcome, log the decision and audit the mutation."""
    if row.verification_status is VerificationStatus.SUPERSEDED:
        raise ProblemError(
            "conflict",
            "Conflict",
            409,
            detail="A superseded row cannot be reviewed.",
        )
    previous_status = row.verification_status
    new_status = VerificationStatus.APPROVED if action == "approve" else VerificationStatus.REJECTED
    verified_at = datetime.now(UTC)
    row.verification_status = new_status
    row.verified_by_id = actor.id
    row.verified_at = verified_at
    db.add(
        VerificationLog(
            source_document_id=row.source_document_id,
            actor_id=actor.id,
            action=(
                VerificationAction.APPROVE if action == "approve" else VerificationAction.REJECT
            ),
            previous_status=previous_status,
            new_status=new_status,
            reason=reason,
            details={"entity_type": entity_type, "entity_id": str(row.id)},
        )
    )
    if action == "approve" and row.supersedes_id is not None:
        _supersede_ancestors(db, row, actor=actor, entity_type=entity_type)
    record_admin_action(
        db,
        actor=actor,
        action=f"{action_prefix}.{'approved' if action == 'approve' else 'rejected'}",
        entity_type=entity_type,
        entity_id=row.id,
        summary=f"{entity_type} {row.id} marked {new_status.value}",
        before_state={"verification_status": previous_status.value},
        after_state={
            "verification_status": new_status.value,
            "verified_by_id": str(actor.id),
            "verified_at": verified_at.isoformat(),
            "reason": reason,
        },
    )
    db.flush()
    return row


def require_not_null(values: Mapping[str, Any], fields: tuple[str, ...]) -> None:
    """Reject an update that would null a required column."""
    missing = [field for field in fields if values.get(field) is None]
    if missing:
        raise ProblemError(
            "validation-error",
            "Unprocessable Entity",
            422,
            detail=f"Fields cannot be null: {', '.join(missing)}.",
        )


def required_uuid(values: Mapping[str, Any], field: str) -> uuid.UUID:
    value = values.get(field)
    if not isinstance(value, uuid.UUID):
        raise ProblemError(
            "validation-error",
            "Unprocessable Entity",
            422,
            detail=f"'{field}' is required.",
        )
    return value


def optional_uuid(values: Mapping[str, Any], field: str) -> uuid.UUID | None:
    value = values.get(field)
    if value is None:
        return None
    if not isinstance(value, uuid.UUID):
        raise ProblemError(
            "validation-error",
            "Unprocessable Entity",
            422,
            detail=f"'{field}' must be a UUID or null.",
        )
    return value


def validate_fee_values(db: Session, values: Mapping[str, Any]) -> None:
    """Validate required fields and every referenced row for a fee version."""
    require_not_null(
        values,
        (
            "college_id",
            "academic_year",
            "fee_type",
            "amount",
            "currency",
            "source_document_id",
            "extraction_method",
        ),
    )
    college_id = required_uuid(values, "college_id")
    require_college(db, college_id)
    campus_id = optional_uuid(values, "campus_id")
    if campus_id is not None:
        require_campus_of_college(db, campus_id, college_id)
    course_id = optional_uuid(values, "course_id")
    if course_id is not None:
        require_course_of_college(db, course_id, college_id)
    admission_system_id = optional_uuid(values, "admission_system_id")
    if admission_system_id is not None:
        require_admission_system(db, admission_system_id)
    require_source_document(db, required_uuid(values, "source_document_id"))


def validate_eligibility_values(db: Session, values: Mapping[str, Any]) -> None:
    """Validate required fields and every referenced row for a rule version."""
    require_not_null(
        values,
        (
            "admission_system_id",
            "examination_year",
            "rule_code",
            "source_document_id",
            "extraction_method",
        ),
    )
    require_admission_system(db, required_uuid(values, "admission_system_id"))
    college_id = optional_uuid(values, "college_id")
    if college_id is not None:
        require_college(db, college_id)
    course_id = optional_uuid(values, "course_id")
    if course_id is not None:
        if college_id is not None:
            require_course_of_college(db, course_id, college_id)
        else:
            require_course(db, course_id)
    require_source_document(db, required_uuid(values, "source_document_id"))


def validate_counselling_values(db: Session, values: Mapping[str, Any]) -> None:
    """Validate required fields and every referenced row for a round version."""
    require_not_null(
        values,
        (
            "admission_system_id",
            "examination_year",
            "round_code",
            "source_document_id",
        ),
    )
    require_admission_system(db, required_uuid(values, "admission_system_id"))
    require_source_document(db, required_uuid(values, "source_document_id"))


def list_fees(
    db: Session,
    pagination: PaginationParams,
    *,
    settings: Settings | None = None,
    college_id: uuid.UUID | None = None,
    course_id: uuid.UUID | None = None,
    academic_year: int | None = None,
    fee_type: FeeType | None = None,
    verification_status: VerificationStatus | None = None,
    verified_only: bool = False,
) -> tuple[list[FeeStructure], int]:
    """List fee rows; ``verified_only`` is the student-facing view.

    Public endpoints pass ``settings`` so synthetic rows are hidden in
    production; admin endpoints omit it.
    """
    statement = select(FeeStructure)
    if settings is not None:
        statement = exclude_synthetic(statement, FeeStructure.is_synthetic, settings)
    if verified_only:
        # Status superseded is never in this set, so old versions stay hidden.
        statement = statement.where(FeeStructure.verification_status.in_(VERIFIED_STATUSES))
    elif verification_status is not None:
        statement = statement.where(FeeStructure.verification_status == verification_status)
    if college_id is not None:
        statement = statement.where(FeeStructure.college_id == college_id)
    if course_id is not None:
        statement = statement.where(FeeStructure.course_id == course_id)
    if academic_year is not None:
        statement = statement.where(FeeStructure.academic_year == academic_year)
    if fee_type is not None:
        statement = statement.where(FeeStructure.fee_type == fee_type)
    statement = statement.order_by(
        FeeStructure.academic_year.desc(), FeeStructure.fee_type, FeeStructure.id
    )
    return paginate(db, statement, pagination)


def list_eligibility_rules(
    db: Session,
    pagination: PaginationParams,
    *,
    settings: Settings | None = None,
    admission_system: str | None = None,
    examination_year: int | None = None,
    college_id: uuid.UUID | None = None,
    course_id: uuid.UUID | None = None,
    rule_code: str | None = None,
    verification_status: VerificationStatus | None = None,
    verified_only: bool = False,
) -> tuple[list[EligibilityRule], int]:
    """List eligibility rules, filtered by system code and year."""
    statement = select(EligibilityRule)
    if settings is not None:
        statement = exclude_synthetic(statement, EligibilityRule.is_synthetic, settings)
    if verified_only:
        statement = statement.where(EligibilityRule.verification_status.in_(VERIFIED_STATUSES))
    elif verification_status is not None:
        statement = statement.where(EligibilityRule.verification_status == verification_status)
    if admission_system:
        statement = statement.join(
            AdmissionSystem, EligibilityRule.admission_system_id == AdmissionSystem.id
        ).where(AdmissionSystem.code == admission_system)
    if examination_year is not None:
        statement = statement.where(EligibilityRule.examination_year == examination_year)
    if college_id is not None:
        statement = statement.where(EligibilityRule.college_id == college_id)
    if course_id is not None:
        statement = statement.where(EligibilityRule.course_id == course_id)
    if rule_code:
        statement = statement.where(EligibilityRule.rule_code == rule_code)
    statement = statement.order_by(
        EligibilityRule.examination_year.desc(),
        EligibilityRule.rule_code,
        EligibilityRule.id,
    )
    return paginate(db, statement, pagination)


def list_counselling_rounds(
    db: Session,
    pagination: PaginationParams,
    *,
    settings: Settings | None = None,
    admission_system: str | None = None,
    examination_year: int | None = None,
    round_code: str | None = None,
    verification_status: VerificationStatus | None = None,
    verified_only: bool = False,
) -> tuple[list[CounsellingRound], int]:
    """List counselling rounds, filtered by system code, year and round."""
    statement = select(CounsellingRound)
    if settings is not None:
        statement = exclude_synthetic(statement, CounsellingRound.is_synthetic, settings)
    if verified_only:
        statement = statement.where(CounsellingRound.verification_status.in_(VERIFIED_STATUSES))
    elif verification_status is not None:
        statement = statement.where(CounsellingRound.verification_status == verification_status)
    if admission_system:
        statement = statement.join(
            AdmissionSystem, CounsellingRound.admission_system_id == AdmissionSystem.id
        ).where(AdmissionSystem.code == admission_system)
    if examination_year is not None:
        statement = statement.where(CounsellingRound.examination_year == examination_year)
    if round_code:
        statement = statement.where(CounsellingRound.round_code == round_code)
    statement = statement.order_by(
        CounsellingRound.examination_year.desc(),
        CounsellingRound.round_code,
        CounsellingRound.id,
    )
    return paginate(db, statement, pagination)
