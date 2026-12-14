"""Import the official college and course list from an admin-uploaded table.

Each data row describes one course offering and carries the official codes the
catalog must use: ``college_code``, ``course_code`` and ``branch_code``. Codes
are never generated from names and names are never used to match an existing
row, because a code is what admission records point at.

The loader is create-only. Rows whose college, branch and course already exist
unchanged are counted as duplicates. An existing row with a different name, an
inactive row or a course already bound to another branch is reported as a row
error instead of being overwritten; the admin resolves it through the normal
college/course endpoints.

Only a tier 1 or tier 2 source may populate the catalog (AGENTS.md section 8: tier 3
sources only suggest leads). The uploaded file declares its ``source_type``, which
must match the registry; it never supplies the reliability tier. Both come from
``data_sources`` through the shared dot-boundary domain matching policy (ADR 0007).

Every created college and course keeps the import's source document and
verification time (the branch taxonomy has no provenance columns). A dry run
performs every lookup and check but writes nothing, including no source document.
"""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from sqlalchemy import select
from sqlalchemy.exc import DataError, IntegrityError
from sqlalchemy.orm import Session

from app.core.problems import ProblemError
from app.db.models import (
    BranchTaxonomy,
    College,
    Course,
    DataSource,
    SourceDocument,
    User,
)
from app.db.models.enums import SourceDocumentStatus, SourceType
from app.research.imports.reader import read_table
from app.research.imports.source_registry import (
    longest_matching_domain,
    normalize_host,
    source_url_host,
)
from app.schemas.imports import CatalogImportReport, RowError
from app.services.audit import record_admin_action

MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_ROWS = 5000
MAX_CODE_LENGTH = 64
MAX_NAME_LENGTH = 255
MAX_MIME_TYPE_LENGTH = 128
FALLBACK_MIME_TYPE = "application/octet-stream"
PUBLISHABLE_TIERS = (1, 2)

REQUIRED_COLUMNS = (
    "college_code",
    "college_name",
    "course_code",
    "course_name",
    "branch_code",
    "branch_name",
    "source_url",
    "source_type",
)

MIME_TYPES = {
    ".csv": "text/csv",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}


class RowFailure(Exception):
    """One row failed validation; the import continues with the next row."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class _CatalogRow:
    """A validated row, resolved to its source and official codes."""

    college_code: str
    college_name: str
    course_code: str
    course_name: str
    branch_code: str
    branch_name: str
    source_url: str
    data_source_id: uuid.UUID


@dataclass
class _SimulatedCatalog:
    """Rows a dry run (or an earlier row of the current run) created."""

    colleges: dict[str, str] = field(default_factory=dict)
    branches: dict[str, str] = field(default_factory=dict)
    courses: dict[tuple[str, str], tuple[str, str]] = field(default_factory=dict)


@dataclass(frozen=True)
class _Resolved:
    """What already exists for a row, and what still has to be created."""

    college: College | None
    branch: BranchTaxonomy | None
    course: Course | None
    needs_college: bool
    needs_branch: bool
    needs_course: bool

    @property
    def is_duplicate(self) -> bool:
        return not (self.needs_college or self.needs_branch or self.needs_course)


class _Registry:
    """The source registry loaded once and matched in memory."""

    def __init__(self, db: Session) -> None:
        self._sources: dict[str, DataSource] = {}
        for source in db.execute(select(DataSource).order_by(DataSource.id)).scalars():
            self._sources.setdefault(normalize_host(source.domain), source)

    def for_host(self, host: str) -> DataSource | None:
        domain = longest_matching_domain(host, self._sources)
        return None if domain is None else self._sources[domain]


def _cell_text(row: Mapping[str, Any], column: str) -> str:
    value = row.get(column)
    if value is None:
        return ""
    return str(value).strip()


def _reject_nul_characters(row: Mapping[str, Any]) -> None:
    for column, value in row.items():
        if isinstance(column, str) and "\x00" in column:
            raise RowFailure("invalid_character", "A column name contains a NUL character.")
        if isinstance(value, str) and "\x00" in value:
            raise RowFailure("invalid_character", f"{column} contains a NUL character.")


def _require_text(row: Mapping[str, Any], column: str, *, max_length: int) -> str:
    value = _cell_text(row, column)
    if not value:
        raise RowFailure("missing_required_value", f"{column} is required.")
    if len(value) > max_length:
        raise RowFailure("value_too_long", f"{column} must be at most {max_length} characters.")
    return value


def _parse_source(row: Mapping[str, Any], registry: _Registry) -> tuple[str, DataSource]:
    source_url = _cell_text(row, "source_url")
    if not source_url:
        raise RowFailure("source_url_required", "source_url is required.")
    parsed_url = urlparse(source_url)
    if parsed_url.scheme not in ("http", "https") or not parsed_url.hostname:
        raise RowFailure("source_url_invalid", "source_url must be an absolute http(s) URL.")
    host = source_url_host(source_url)
    if host is None:
        raise RowFailure(
            "source_url_invalid",
            "source_url must be an absolute http(s) URL without userinfo or backslashes.",
        )

    source_type_text = _cell_text(row, "source_type")
    if not source_type_text:
        raise RowFailure("source_type_required", "source_type is required.")
    try:
        source_type = SourceType(source_type_text)
    except ValueError:
        allowed = ", ".join(member.value for member in SourceType)
        raise RowFailure("source_type_invalid", f"source_type must be one of: {allowed}.") from None

    data_source = registry.for_host(host)
    if data_source is None:
        raise RowFailure(
            "source_domain_unregistered",
            f"Domain '{host}' is not registered in data_sources.",
        )
    if not data_source.is_active:
        raise RowFailure(
            "source_inactive",
            f"Data source '{data_source.domain}' is inactive and cannot accept imports.",
        )
    if data_source.source_type is not source_type:
        raise RowFailure(
            "source_type_mismatch",
            (
                f"source_type '{source_type.value}' does not match the registered type "
                f"'{data_source.source_type.value}' for domain '{data_source.domain}'."
            ),
        )
    if data_source.reliability_tier not in PUBLISHABLE_TIERS:
        raise RowFailure(
            "source_tier_unpublishable",
            (
                f"Data source '{data_source.domain}' is tier "
                f"{data_source.reliability_tier}; only tier 1 and 2 sources can populate "
                "the catalog."
            ),
        )
    return source_url, data_source


def _validate_row(row: Mapping[str, Any], *, registry: _Registry) -> _CatalogRow:
    _reject_nul_characters(row)
    source_url, data_source = _parse_source(row, registry)
    return _CatalogRow(
        college_code=_require_text(row, "college_code", max_length=MAX_CODE_LENGTH),
        college_name=_require_text(row, "college_name", max_length=MAX_NAME_LENGTH),
        course_code=_require_text(row, "course_code", max_length=MAX_CODE_LENGTH),
        course_name=_require_text(row, "course_name", max_length=MAX_NAME_LENGTH),
        branch_code=_require_text(row, "branch_code", max_length=MAX_CODE_LENGTH),
        branch_name=_require_text(row, "branch_name", max_length=MAX_NAME_LENGTH),
        source_url=source_url,
        data_source_id=data_source.id,
    )


def _existing_college(db: Session, code: str) -> College | None:
    return db.execute(select(College).where(College.code == code)).scalar_one_or_none()


def _existing_branch(db: Session, code: str) -> BranchTaxonomy | None:
    return db.execute(
        select(BranchTaxonomy).where(BranchTaxonomy.code == code)
    ).scalar_one_or_none()


def _existing_course(db: Session, college: College | None, code: str) -> Course | None:
    if college is None:
        return None
    return db.execute(
        select(Course).where(Course.college_id == college.id, Course.code == code)
    ).scalar_one_or_none()


def _course_branch_code(db: Session, course: Course) -> str | None:
    if course.branch_id is None:
        return None
    branch = db.get(BranchTaxonomy, course.branch_id)
    return None if branch is None else branch.code


def _check_existing_names(
    db: Session, row: _CatalogRow
) -> tuple[College | None, BranchTaxonomy | None]:
    """Validate the stored college and branch named by the row."""
    college = _existing_college(db, row.college_code)
    if college is not None:
        if college.name != row.college_name:
            raise RowFailure(
                "college_name_mismatch",
                (
                    f"College '{row.college_code}' already exists as '{college.name}'; "
                    f"refusing to rename it to '{row.college_name}'."
                ),
            )
        if not college.is_active:
            raise RowFailure(
                "college_inactive",
                f"College '{row.college_code}' is inactive; reactivate it before importing.",
            )

    branch = _existing_branch(db, row.branch_code)
    if branch is not None:
        if branch.name != row.branch_name:
            raise RowFailure(
                "branch_name_mismatch",
                (
                    f"Branch '{row.branch_code}' already exists as '{branch.name}'; "
                    f"refusing to rename it to '{row.branch_name}'."
                ),
            )
        if not branch.is_active:
            raise RowFailure(
                "branch_inactive",
                f"Branch '{row.branch_code}' is inactive; reactivate it before importing.",
            )
    return college, branch


def _resolve_catalog(
    db: Session,
    row: _CatalogRow,
    *,
    simulated: _SimulatedCatalog,
) -> _Resolved:
    """Check the row against stored and simulated rows."""
    college, branch = _check_existing_names(db, row)

    simulated_college_name = simulated.colleges.get(row.college_code)
    if simulated_college_name is not None and simulated_college_name != row.college_name:
        raise RowFailure(
            "college_name_mismatch",
            (
                f"college_code '{row.college_code}' appears earlier in this file with "
                "a different name."
            ),
        )
    simulated_branch_name = simulated.branches.get(row.branch_code)
    if simulated_branch_name is not None and simulated_branch_name != row.branch_name:
        raise RowFailure(
            "branch_name_mismatch",
            (
                f"branch_code '{row.branch_code}' appears earlier in this file with "
                "a different name."
            ),
        )

    # Check the in-file simulation before the stored course: a real run has
    # already flushed the course created by an earlier row, while a dry run has
    # not. Checking the simulation first makes both reports use the same code
    # for the same in-file conflict.
    simulated_course = simulated.courses.get((row.college_code, row.course_code))
    if simulated_course is not None:
        simulated_name, simulated_branch_code = simulated_course
        if simulated_name != row.course_name or simulated_branch_code != row.branch_code:
            raise RowFailure(
                "conflicting_duplicate",
                (
                    f"Course '{row.course_code}' for college '{row.college_code}' appears "
                    "earlier in this file with different values."
                ),
            )

    course = _existing_course(db, college, row.course_code)
    if course is not None:
        if course.name != row.course_name:
            raise RowFailure(
                "course_name_mismatch",
                (
                    f"Course '{row.course_code}' for college '{row.college_code}' already "
                    f"exists as '{course.name}'; refusing to rename it to '{row.course_name}'."
                ),
            )
        stored_branch_code = _course_branch_code(db, course)
        if stored_branch_code != row.branch_code:
            raise RowFailure(
                "course_branch_mismatch",
                (
                    f"Course '{row.course_code}' for college '{row.college_code}' is bound "
                    f"to branch '{stored_branch_code or 'none'}', not '{row.branch_code}'."
                ),
            )
        if not course.is_active:
            raise RowFailure(
                "course_inactive",
                f"Course '{row.course_code}' for college '{row.college_code}' is inactive.",
            )

    return _Resolved(
        college=college,
        branch=branch,
        course=course,
        needs_college=college is None and simulated_college_name is None,
        needs_branch=branch is None and simulated_branch_name is None,
        needs_course=course is None and simulated_course is None,
    )


def _resolve_document(
    db: Session,
    *,
    data_source_id: uuid.UUID,
    url: str,
    file_hash: str,
    filename: str,
    content: bytes,
    mime_type: str,
) -> SourceDocument:
    document = (
        db.execute(
            select(SourceDocument)
            .where(
                SourceDocument.data_source_id == data_source_id,
                SourceDocument.url == url,
                SourceDocument.content_hash == file_hash,
            )
            .order_by(SourceDocument.created_at.desc(), SourceDocument.id)
        )
        .scalars()
        .first()
    )
    if document is not None:
        return document
    document = SourceDocument(
        data_source_id=data_source_id,
        url=url,
        content_hash=file_hash,
        mime_type=mime_type,
        title=filename,
        file_size_bytes=len(content),
        status=SourceDocumentStatus.PENDING,
    )
    db.add(document)
    db.flush()
    return document


def import_colleges_and_courses(
    db: Session,
    *,
    actor: User,
    filename: str,
    content: bytes,
    content_type: str | None,
    dry_run: bool,
) -> CatalogImportReport:
    """Validate a catalog upload and (unless ``dry_run``) store it."""
    batch_id = uuid.uuid4()
    if len(content) > MAX_FILE_BYTES:
        raise ProblemError(
            "file-too-large",
            "Payload Too Large",
            413,
            detail=f"The upload exceeds the {MAX_FILE_BYTES} byte limit.",
        )
    table = read_table(filename=filename, content=content, max_rows=MAX_ROWS)
    missing = [column for column in REQUIRED_COLUMNS if column not in table.headers]
    if missing:
        raise ProblemError(
            "missing-columns",
            "Unprocessable Entity",
            422,
            detail=f"Missing required columns: {', '.join(missing)}.",
            extensions={"missing_columns": missing},
        )

    registry = _Registry(db)
    file_hash = hashlib.sha256(content).hexdigest()
    mime_type = (content_type or "").strip() or MIME_TYPES.get(
        Path(filename).suffix.lower(), FALLBACK_MIME_TYPE
    )
    if len(mime_type) > MAX_MIME_TYPE_LENGTH:
        mime_type = mime_type[:MAX_MIME_TYPE_LENGTH]
    verified_at = datetime.now(UTC)

    documents: dict[tuple[uuid.UUID, str], SourceDocument] = {}
    simulated = _SimulatedCatalog()
    errors: list[RowError] = []
    created = duplicates = rejected = 0
    colleges_created = branches_created = courses_created = 0

    for table_row in table.rows:
        row_number = table_row.row_number
        try:
            row = _validate_row(table_row.values, registry=registry)
            resolved = _resolve_catalog(db, row, simulated=simulated)
        except RowFailure as failure:
            rejected += 1
            errors.append(RowError(row=row_number, code=failure.code, message=failure.message))
            continue

        if resolved.is_duplicate:
            duplicates += 1
            continue

        document: SourceDocument | None = None
        if not dry_run:
            cache_key = (row.data_source_id, row.source_url)
            if cache_key not in documents:
                documents[cache_key] = _resolve_document(
                    db,
                    data_source_id=row.data_source_id,
                    url=row.source_url,
                    file_hash=file_hash,
                    filename=filename,
                    content=content,
                    mime_type=mime_type,
                )
            document = documents[cache_key]

        created_college = created_branch = created_course = False
        if dry_run:
            created_college = resolved.needs_college
            created_branch = resolved.needs_branch
            created_course = resolved.needs_course
        else:
            assert document is not None
            try:
                # One savepoint per row: a database-level rejection rolls back
                # only this row and the batch continues.
                with db.begin_nested():
                    college = resolved.college
                    branch = resolved.branch
                    if resolved.needs_college:
                        college = College(
                            code=row.college_code,
                            name=row.college_name,
                            source_document_id=document.id,
                            last_verified_at=verified_at,
                        )
                        db.add(college)
                        db.flush()
                        created_college = True
                    if resolved.needs_branch:
                        branch = BranchTaxonomy(code=row.branch_code, name=row.branch_name)
                        db.add(branch)
                        db.flush()
                        created_branch = True
                    if resolved.needs_course:
                        assert college is not None
                        assert branch is not None
                        db.add(
                            Course(
                                college_id=college.id,
                                code=row.course_code,
                                name=row.course_name,
                                branch_id=branch.id,
                                source_document_id=document.id,
                                last_verified_at=verified_at,
                            )
                        )
                        db.flush()
                        created_course = True
            except (DataError, IntegrityError) as exc:
                rejected += 1
                errors.append(
                    RowError(
                        row=row_number,
                        code="database_rejected",
                        message=(
                            "The database rejected this row (value out of range or a "
                            f"constraint violation): {type(exc).__name__}."
                        ),
                    )
                )
                continue

        if created_college:
            simulated.colleges[row.college_code] = row.college_name
            colleges_created += 1
        if created_branch:
            simulated.branches[row.branch_code] = row.branch_name
            branches_created += 1
        if created_course:
            simulated.courses[(row.college_code, row.course_code)] = (
                row.course_name,
                row.branch_code,
            )
            courses_created += 1
        created += 1

    rows_total = len(table.rows)
    if not dry_run:
        record_admin_action(
            db,
            actor=actor,
            action="college_courses.imported",
            entity_type="college_course_import",
            entity_id=batch_id,
            summary=(
                f"Imported colleges and courses from '{filename}': {created} row(s) created "
                f"{colleges_created} college(s), {branches_created} branch(es) and "
                f"{courses_created} course(s); {duplicates} duplicate(s), {rejected} rejected."
            ),
            after_state={
                "batch_id": str(batch_id),
                "file_name": filename,
                "file_sha256": file_hash,
                "rows_total": rows_total,
                "created": created,
                "duplicates": duplicates,
                "rejected": rejected,
                "colleges_created": colleges_created,
                "branches_created": branches_created,
                "courses_created": courses_created,
                "errors": [{"row": error.row, "code": error.code} for error in errors],
            },
        )
    return CatalogImportReport(
        batch_id=batch_id,
        dry_run=dry_run,
        rows_total=rows_total,
        created=created,
        duplicates=duplicates,
        rejected=rejected,
        colleges_created=colleges_created,
        branches_created=branches_created,
        courses_created=courses_created,
        errors=errors,
    )
