"""List, read and review imported admission records.

Only admins and reviewers reach this service. An approval is blocked while a
different value for the same natural key is still pending, auto-verified or
approved, because the import pipeline never picks a winner between conflicting
sources - an admin must reject the competing value first. Rejecting a record
resolves every open ``DataConflict`` that involves it.

Every decision appends a ``VerificationLog``; a single decision also appends an
``AdminAuditLog``, while a bulk approval writes one batch-level audit row.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Literal

from sqlalchemy import Select, or_, select
from sqlalchemy.exc import DataError, IntegrityError
from sqlalchemy.orm import Session, joinedload

from app.api.pagination import PaginationParams, paginate
from app.core.problems import ProblemError
from app.db.models import (
    AdmissionRecord,
    AdmissionSystem,
    College,
    Course,
    DataConflict,
    SourceDocument,
    User,
    VerificationLog,
)
from app.db.models.enums import (
    ConflictStatus,
    MetricType,
    VerificationAction,
    VerificationStatus,
)
from app.schemas.admission_records import (
    AdmissionRecordBulkApproveResult,
    AdmissionRecordBulkSkip,
    AdmissionRecordConflictRead,
    AdmissionRecordDetailRead,
    AdmissionRecordListRead,
    AdmissionRecordVerificationLogRead,
    SkipCode,
)
from app.services.audit import record_admin_action
from app.services.references import not_found

Decision = Literal["approve", "reject"]

#: A record in any of these states holds a competing value.
COMPETING_STATUSES = (
    VerificationStatus.PENDING_REVIEW,
    VerificationStatus.AUTO_VERIFIED,
    VerificationStatus.APPROVED,
)

#: Only tier 1 (authority) and tier 2 (institution) sources may be published;
#: tier 3 sources only suggest leads (AGENTS.md section 8).
PUBLISHABLE_TIERS = (1, 2)


def _record_statement() -> Select[AdmissionRecord]:
    """Select admission records with every label the review schemas need."""
    return select(AdmissionRecord).options(
        joinedload(AdmissionRecord.admission_system),
        joinedload(AdmissionRecord.examination),
        joinedload(AdmissionRecord.college),
        joinedload(AdmissionRecord.course),
        joinedload(AdmissionRecord.source_document).joinedload(SourceDocument.data_source),
    )


def _batch_record_ids(batch_id: uuid.UUID) -> Select[uuid.UUID | None]:
    """The record ids whose import log carries ``batch_id`` in its details."""
    return select(VerificationLog.admission_record_id).where(
        VerificationLog.action == VerificationAction.IMPORT,
        VerificationLog.admission_record_id.is_not(None),
        VerificationLog.details["batch_id"].as_string() == str(batch_id),
    )


def list_admission_records(
    db: Session,
    pagination: PaginationParams,
    *,
    admission_system: str | None = None,
    examination_year: int | None = None,
    college: str | None = None,
    course: str | None = None,
    round_code: str | None = None,
    quota_code: str | None = None,
    category_code: str | None = None,
    metric_type: MetricType | None = None,
    verification_status: VerificationStatus | None = None,
    source_document_id: uuid.UUID | None = None,
    batch_id: uuid.UUID | None = None,
) -> tuple[list[AdmissionRecordListRead], int]:
    """List records in every verification status, newest year first."""
    statement = _record_statement()
    if admission_system:
        statement = statement.join(
            AdmissionSystem, AdmissionRecord.admission_system_id == AdmissionSystem.id
        ).where(AdmissionSystem.code == admission_system)
    if college:
        statement = statement.join(College, AdmissionRecord.college_id == College.id).where(
            College.code == college
        )
    if course:
        statement = statement.join(Course, AdmissionRecord.course_id == Course.id).where(
            Course.code == course
        )
    if examination_year is not None:
        statement = statement.where(AdmissionRecord.examination_year == examination_year)
    if round_code:
        statement = statement.where(AdmissionRecord.round_code == round_code)
    if quota_code:
        statement = statement.where(AdmissionRecord.quota_code == quota_code)
    if category_code:
        statement = statement.where(AdmissionRecord.category_code == category_code)
    if metric_type is not None:
        statement = statement.where(AdmissionRecord.metric_type == metric_type)
    if verification_status is not None:
        statement = statement.where(AdmissionRecord.verification_status == verification_status)
    if source_document_id is not None:
        statement = statement.where(AdmissionRecord.source_document_id == source_document_id)
    if batch_id is not None:
        statement = statement.where(AdmissionRecord.id.in_(_batch_record_ids(batch_id)))
    statement = statement.order_by(AdmissionRecord.examination_year.desc(), AdmissionRecord.id)
    rows, total = paginate(db, statement, pagination)
    return [AdmissionRecordListRead.model_validate(row) for row in rows], total


def _load_record(db: Session, record_id: uuid.UUID) -> AdmissionRecord:
    record = db.execute(
        _record_statement().where(AdmissionRecord.id == record_id)
    ).scalar_one_or_none()
    if record is None:
        not_found(f"Admission record {record_id} was not found.")
    return record


def _verification_logs(
    db: Session, record_id: uuid.UUID
) -> list[AdmissionRecordVerificationLogRead]:
    rows = (
        db.execute(
            select(VerificationLog)
            .where(VerificationLog.admission_record_id == record_id)
            .order_by(VerificationLog.created_at.desc(), VerificationLog.id)
        )
        .scalars()
        .all()
    )
    return [AdmissionRecordVerificationLogRead.model_validate(row) for row in rows]


def _conflicts(db: Session, record_id: uuid.UUID) -> list[AdmissionRecordConflictRead]:
    rows = (
        db.execute(
            select(DataConflict)
            .where(
                or_(
                    DataConflict.admission_record_id == record_id,
                    DataConflict.conflicting_record_id == record_id,
                )
            )
            .order_by(DataConflict.created_at.desc(), DataConflict.id)
        )
        .scalars()
        .all()
    )
    return [AdmissionRecordConflictRead.model_validate(row) for row in rows]


def _detail(db: Session, record: AdmissionRecord) -> AdmissionRecordDetailRead:
    detail = AdmissionRecordDetailRead.model_validate(record)
    detail.verification_logs = _verification_logs(db, record.id)
    detail.conflicts = _conflicts(db, record.id)
    return detail


def read_admission_record(db: Session, record_id: uuid.UUID) -> AdmissionRecordDetailRead:
    """Return one record with its raw row, source document, logs and conflicts."""
    return _detail(db, _load_record(db, record_id))


def _competing_record_ids(db: Session, record: AdmissionRecord) -> list[uuid.UUID]:
    """Ids of other records that hold a different value for the same natural key."""
    rows = (
        db.execute(
            select(AdmissionRecord.id)
            .where(
                AdmissionRecord.natural_key_hash == record.natural_key_hash,
                AdmissionRecord.content_hash != record.content_hash,
                AdmissionRecord.id != record.id,
                AdmissionRecord.verification_status.in_(COMPETING_STATUSES),
            )
            .order_by(AdmissionRecord.id)
        )
        .scalars()
        .all()
    )
    return list(rows)


def _competing_message(record_id: uuid.UUID, competitor_ids: list[uuid.UUID]) -> str:
    named = ", ".join(str(competitor_id) for competitor_id in competitor_ids)
    return (
        f"Admission record {record_id} cannot be approved while a different value for the "
        f"same natural key exists (record(s): {named}). Reject the competing value first."
    )


def _tier_block_message(record: AdmissionRecord) -> str:
    source = record.source_document.data_source
    return (
        f"Admission record {record.id} comes from '{source.domain}', a tier "
        f"{source.reliability_tier} source. Only tier 1 and 2 sources can be approved; "
        "tier 3 sources only suggest leads."
    )


def _source_block_message(record: AdmissionRecord) -> tuple[SkipCode, str] | None:
    """Why this record's source may not publish, or ``None`` when it may."""
    source = record.source_document.data_source
    if source.reliability_tier not in PUBLISHABLE_TIERS:
        return "source_tier_unpublishable", _tier_block_message(record)
    if not source.is_active:
        return (
            "source_inactive",
            (
                f"Admission record {record.id} comes from '{source.domain}', which is "
                "inactive. Reactivate the source before approving its records."
            ),
        )
    return None


def _conflict(detail: str) -> ProblemError:
    return ProblemError("conflict", "Conflict", 409, detail=detail)


def _resolve_open_conflicts(
    db: Session, record: AdmissionRecord, *, actor: User, reason: str | None
) -> None:
    conflicts = (
        db.execute(
            select(DataConflict).where(
                DataConflict.status == ConflictStatus.OPEN,
                or_(
                    DataConflict.admission_record_id == record.id,
                    DataConflict.conflicting_record_id == record.id,
                ),
            )
        )
        .scalars()
        .all()
    )
    resolved_at = datetime.now(UTC)
    note = f"Resolved when admission record {record.id} was rejected."
    if reason:
        note = f"{note} Reason: {reason}"
    for conflict_row in conflicts:
        conflict_row.status = ConflictStatus.RESOLVED
        conflict_row.resolved_by_id = actor.id
        conflict_row.resolved_at = resolved_at
        conflict_row.resolution_note = note


def _apply_decision(
    db: Session,
    record: AdmissionRecord,
    *,
    actor: User,
    action: Decision,
    reason: str | None,
    audit: bool,
) -> None:
    """Set the review outcome, append the verification log and optionally audit it."""
    previous_status = record.verification_status
    if previous_status is VerificationStatus.SUPERSEDED:
        raise _conflict("A superseded admission record cannot be reviewed.")
    new_status = VerificationStatus.APPROVED if action == "approve" else VerificationStatus.REJECTED
    if previous_status is new_status:
        raise _conflict(
            f"Admission record {record.id} is already {new_status.value}; nothing was changed."
        )
    if action == "approve":
        source_block = _source_block_message(record)
        if source_block is not None:
            raise _conflict(source_block[1])
        competing = _competing_record_ids(db, record)
        if competing:
            raise _conflict(_competing_message(record.id, competing))

    verified_at = datetime.now(UTC)
    record.verification_status = new_status
    record.verified_by_id = actor.id
    record.verified_at = verified_at
    db.add(
        VerificationLog(
            source_document_id=record.source_document_id,
            admission_record_id=record.id,
            actor_id=actor.id,
            action=(
                VerificationAction.APPROVE if action == "approve" else VerificationAction.REJECT
            ),
            previous_status=previous_status,
            new_status=new_status,
            reason=reason,
            details={"entity_type": "admission_record", "entity_id": str(record.id)},
        )
    )
    if action == "reject":
        _resolve_open_conflicts(db, record, actor=actor, reason=reason)
    if audit:
        record_admin_action(
            db,
            actor=actor,
            action=f"admission_record.{'approved' if action == 'approve' else 'rejected'}",
            entity_type="admission_record",
            entity_id=record.id,
            summary=f"Admission record {record.id} marked {new_status.value}",
            before_state={"verification_status": previous_status.value},
            after_state={
                "verification_status": new_status.value,
                "verified_by_id": str(actor.id),
                "verified_at": verified_at.isoformat(),
                "reason": reason,
            },
        )


def _normalise_reason(action: Decision, reason: str | None) -> str | None:
    text = reason.strip() if reason is not None else None
    if action == "reject" and not text:
        raise ProblemError(
            "validation-error",
            "Unprocessable Entity",
            422,
            detail="A reason is required when rejecting an admission record.",
        )
    return text or None


def decide_admission_record(
    db: Session,
    record_id: uuid.UUID,
    *,
    actor: User,
    action: Decision,
    reason: str | None,
) -> AdmissionRecordDetailRead:
    """Approve or reject one record; the raw URL, logs and conflicts come back."""
    record = _load_record(db, record_id)
    _apply_decision(
        db,
        record,
        actor=actor,
        action=action,
        reason=_normalise_reason(action, reason),
        audit=True,
    )
    db.flush()
    return _detail(db, record)


def _skip(record_id: uuid.UUID, code: SkipCode, message: str) -> AdmissionRecordBulkSkip:
    return AdmissionRecordBulkSkip(record_id=record_id, code=code, message=message)


def bulk_approve_admission_records(
    db: Session,
    *,
    actor: User,
    batch_id: uuid.UUID,
    dry_run: bool,
    reason: str | None,
) -> AdmissionRecordBulkApproveResult:
    """Approve every eligible record of one import batch, in deterministic order.

    A dry run writes nothing at all. A real run approves each eligible record in
    its own savepoint, so one database failure skips only that record, then
    writes one batch-level audit row.
    """
    records = (
        db.execute(
            _record_statement()
            .where(AdmissionRecord.id.in_(_batch_record_ids(batch_id)))
            .order_by(AdmissionRecord.examination_year.desc(), AdmissionRecord.id)
        )
        .scalars()
        .all()
    )
    if not records:
        not_found(f"Import batch {batch_id} has no admission records.")

    reason_text = _normalise_reason("approve", reason)
    skipped: list[AdmissionRecordBulkSkip] = []
    approvable = approved = already_approved = 0
    approved_record_ids: list[uuid.UUID] = []
    # Dry runs never write, so remember which values this run would have approved
    # to keep the simulation identical to a real run.
    simulated: dict[str, set[str]] = {}

    for record in records:
        record_id = record.id
        status = record.verification_status
        if status in (VerificationStatus.REJECTED, VerificationStatus.SUPERSEDED):
            skipped.append(
                _skip(record_id, "status_not_reviewable", f"Record status is {status.value}.")
            )
            continue
        if status is VerificationStatus.APPROVED:
            already_approved += 1
            skipped.append(_skip(record_id, "already_approved", "Record is already approved."))
            continue
        if status is VerificationStatus.AUTO_VERIFIED:
            skipped.append(
                _skip(
                    record_id,
                    "already_verified",
                    "Record is auto-verified and does not need approval.",
                )
            )
            continue
        source_block = _source_block_message(record)
        if source_block is not None:
            skipped.append(_skip(record_id, *source_block))
            continue
        competing = _competing_record_ids(db, record)
        simulated_competitors = {
            content_hash
            for content_hash in simulated.get(record.natural_key_hash, set())
            if content_hash != record.content_hash
        }
        if competing or simulated_competitors:
            message = (
                _competing_message(record_id, competing)
                if competing
                else (
                    "Another value for the same natural key was already approved in this run; "
                    "reject the competing value first."
                )
            )
            skipped.append(_skip(record_id, "competing_value", message))
            continue

        approvable += 1
        if dry_run:
            simulated.setdefault(record.natural_key_hash, set()).add(record.content_hash)
            continue
        try:
            # One savepoint per record: a database-level rejection rolls back
            # only this approval and the batch continues.
            with db.begin_nested():
                _apply_decision(
                    db,
                    record,
                    actor=actor,
                    action="approve",
                    reason=reason_text,
                    audit=False,
                )
        except ProblemError as exc:
            skipped.append(
                _skip(
                    record_id,
                    "review_conflict",
                    exc.detail or "The review state changed while the batch was running.",
                )
            )
            continue
        except (DataError, IntegrityError) as exc:
            skipped.append(
                _skip(
                    record_id,
                    "database_rejected",
                    (
                        "The database rejected this approval (value out of range or a "
                        f"constraint violation): {type(exc).__name__}."
                    ),
                )
            )
            continue
        approved += 1
        approved_record_ids.append(record_id)
        simulated.setdefault(record.natural_key_hash, set()).add(record.content_hash)

    if not dry_run:
        record_admin_action(
            db,
            actor=actor,
            action="admission_record.batch_approved",
            entity_type="admission_record_import",
            entity_id=batch_id,
            summary=(
                f"Bulk approval for import batch {batch_id}: {approved} approved, "
                f"{approvable - approved} eligible but not approved, "
                f"{already_approved} already approved, {len(skipped)} skipped."
            ),
            after_state={
                "batch_id": str(batch_id),
                "rows_total": len(records),
                "approvable": approvable,
                "approved": approved,
                "approved_record_ids": [str(record_id) for record_id in approved_record_ids],
                "already_approved": already_approved,
                "skipped": [
                    {"record_id": str(item.record_id), "code": item.code} for item in skipped
                ],
                "reason": reason_text,
            },
        )

    return AdmissionRecordBulkApproveResult(
        batch_id=batch_id,
        dry_run=dry_run,
        rows_total=len(records),
        approvable=approvable,
        approved=approved,
        already_approved=already_approved,
        skipped=skipped,
    )
