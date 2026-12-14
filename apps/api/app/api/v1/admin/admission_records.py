"""Admin review of imported admission records and batch approval."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Query, Response

from app.api.pagination import Pagination, set_total_count
from app.api.problem_responses import problem_responses
from app.api.v1.admin.deps import AdminOrReviewer
from app.core.security import DbSession
from app.db.models.enums import MetricType, VerificationStatus
from app.schemas.admission_records import (
    AdmissionRecordBulkApproveRequest,
    AdmissionRecordBulkApproveResult,
    AdmissionRecordDecisionRequest,
    AdmissionRecordDetailRead,
    AdmissionRecordListRead,
)
from app.services import admission_records

router = APIRouter(prefix="/admin/admission-records", tags=["admin: admission records"])


@router.get(
    "",
    response_model=list[AdmissionRecordListRead],
    summary="List admission records in every verification status",
    responses=problem_responses(401, 403, 422),
)
def admin_list_admission_records(
    response: Response,
    pagination: Pagination,
    db: DbSession,
    actor: AdminOrReviewer,
    admission_system: str | None = Query(default=None, max_length=32),
    examination_year: int | None = Query(default=None, ge=1900, le=2200),
    college: str | None = Query(default=None, max_length=64),
    course: str | None = Query(default=None, max_length=64),
    round_code: str | None = Query(default=None, max_length=64),
    quota_code: str | None = Query(default=None, max_length=64),
    category_code: str | None = Query(default=None, max_length=64),
    metric_type: MetricType | None = None,
    verification_status: VerificationStatus | None = None,
    source_document_id: uuid.UUID | None = None,
    batch_id: uuid.UUID | None = None,
) -> list[AdmissionRecordListRead]:
    """Newest examination year first, then record id; ``X-Total-Count`` is set.

    ``batch_id`` is the import batch id recorded in the import verification
    logs; it is matched through those logs, never stored on the record itself.
    """
    rows, total = admission_records.list_admission_records(
        db,
        pagination,
        admission_system=admission_system,
        examination_year=examination_year,
        college=college,
        course=course,
        round_code=round_code,
        quota_code=quota_code,
        category_code=category_code,
        metric_type=metric_type,
        verification_status=verification_status,
        source_document_id=source_document_id,
        batch_id=batch_id,
    )
    set_total_count(response, total)
    return rows


@router.post(
    "/bulk-approve",
    response_model=AdmissionRecordBulkApproveResult,
    summary="Approve every eligible record in one import batch",
    responses=problem_responses(401, 403, 404, 422),
)
def admin_bulk_approve_admission_records(
    payload: AdmissionRecordBulkApproveRequest, db: DbSession, actor: AdminOrReviewer
) -> AdmissionRecordBulkApproveResult:
    """Dry run by default; only ``dry_run=false`` writes statuses and logs.

    Records are reviewed in deterministic order. Rejected, superseded, already
    approved, auto-verified and tier 3 or inactive-source records are skipped, as
    is any record whose natural key has a competing non-rejected value.
    """
    return admission_records.bulk_approve_admission_records(
        db,
        actor=actor,
        batch_id=payload.batch_id,
        dry_run=payload.dry_run,
        reason=payload.reason,
    )


@router.get(
    "/{record_id}",
    response_model=AdmissionRecordDetailRead,
    summary="Get an admission record with its source and review history",
    responses=problem_responses(401, 403, 404),
)
def admin_read_admission_record(
    record_id: uuid.UUID, db: DbSession, actor: AdminOrReviewer
) -> AdmissionRecordDetailRead:
    """Return the raw row, source document, verification logs and conflicts."""
    return admission_records.read_admission_record(db, record_id)


@router.post(
    "/{record_id}/decision",
    response_model=AdmissionRecordDetailRead,
    summary="Approve or reject an admission record",
    responses=problem_responses(401, 403, 404, 409, 422),
)
def admin_decide_admission_record(
    record_id: uuid.UUID,
    payload: AdmissionRecordDecisionRequest,
    db: DbSession,
    actor: AdminOrReviewer,
) -> AdmissionRecordDetailRead:
    """Record the decision, its verification log and its admin audit entry.

    Rejecting requires a reason and resolves every open conflict that involves
    the record. Approval is refused while a different value for the same
    natural key is pending, auto-verified or approved, and for any record whose
    source is tier 3 or inactive (only active tier 1/2 sources may publish).
    """
    return admission_records.decide_admission_record(
        db,
        record_id,
        actor=actor,
        action=payload.action,
        reason=payload.reason,
    )
