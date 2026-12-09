"""Admin admission-record importer: upload a CSV or XLSX table."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, File, Form, UploadFile

from app.api.problem_responses import problem_responses
from app.api.v1.admin.deps import AdminUser
from app.core.security import DbSession
from app.research.imports import service
from app.schemas.imports import ImportReport

router = APIRouter(prefix="/admin/imports", tags=["admin: imports"])


@router.post(
    "/admission-records",
    response_model=ImportReport,
    summary="Import admission records from a CSV or XLSX file",
    responses=problem_responses(401, 403, 413, 422),
)
def import_admission_records(
    file: Annotated[
        UploadFile,
        File(description="CSV or XLSX file. Maximum 5 MB and 5000 data rows."),
    ],
    db: DbSession,
    actor: AdminUser,
    dry_run: Annotated[
        bool,
        Form(
            description=(
                "Validate and report only; write nothing. Sent as a multipart form "
                "field (not a query parameter)."
            )
        ),
    ] = False,
) -> ImportReport:
    """Import admission records from an uploaded table.

    Required columns: ``source_url``, ``source_type``, ``year``,
    ``admission_system``, ``examination``, ``college``, ``course``,
    ``round_code``, ``quota_code``, ``category_code``, ``metric_type`` and
    ``closing_value``. Optional: ``opening_value``, ``seat_count``,
    ``round_raw_label``, ``quota_raw_label``, ``category_raw_label``,
    ``source_page``, ``source_table_reference`` and ``confidence``.

    Bad rows are reported in the response (row, code, message) without
    stopping the file. Whole-file problems (unsupported extension, oversized
    upload, missing headers, unreadable file) return problem details.
    """
    content = file.file.read(service.MAX_FILE_BYTES + 1)
    return service.import_admission_records(
        db,
        actor=actor,
        filename=file.filename or "",
        content=content,
        content_type=file.content_type,
        dry_run=dry_run,
    )
