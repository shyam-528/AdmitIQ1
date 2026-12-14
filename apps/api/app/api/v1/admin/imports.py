"""Admin importers: admission records and the official college/course list."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, File, Form, UploadFile

from app.api.problem_responses import problem_responses
from app.api.v1.admin.deps import AdminUser
from app.core.security import DbSession
from app.research.imports import catalog, service
from app.schemas.imports import CatalogImportReport, ImportReport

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


@router.post(
    "/colleges-courses",
    response_model=CatalogImportReport,
    summary="Import official colleges, branches and courses from a CSV or XLSX file",
    responses=problem_responses(401, 403, 413, 422),
)
def import_colleges_and_courses(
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
) -> CatalogImportReport:
    """Create official colleges, branches and courses from an uploaded table.

    Required columns: ``college_code``, ``college_name``, ``course_code``,
    ``course_name``, ``branch_code``, ``branch_name``, ``source_url`` and
    ``source_type``. Codes are used verbatim; names never create or match a code.
    An existing college, branch or course with different data is reported as a
    row error rather than overwritten. Only active tier 1 or tier 2 sources in
    ``data_sources`` are accepted. A dry run writes nothing at all.
    """
    content = file.file.read(catalog.MAX_FILE_BYTES + 1)
    return catalog.import_colleges_and_courses(
        db,
        actor=actor,
        filename=file.filename or "",
        content=content,
        content_type=file.content_type,
        dry_run=dry_run,
    )
