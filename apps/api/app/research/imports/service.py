"""Import admission records from an admin-uploaded CSV/XLSX table.

Each data row is validated and handled independently: a bad row is reported and
skipped while the rest of the file continues. Every inserted record is
``pending_review`` with ``extraction_method=manual`` regardless of source tier
(owner decision), and keeps the original row in ``raw_row``.

The authoritative source tier/type comes from the ``data_sources`` registry,
never from the uploaded file. A row whose URL host is not the registered domain
or one of its dot-boundary subdomains, or whose ``source_type`` disagrees with
the registry, is rejected. See :mod:`app.research.imports.source_registry` for
the matching policy (ADR 0007).

De-duplication and history:

* same natural key, content and source document -> skip (duplicate);
* same natural key but different content -> insert the new record and open a
  ``DataConflict`` between the two records (history stays append-only).

A dry run performs every lookup and check but writes nothing at all.
"""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, cast
from urllib.parse import urlparse

from sqlalchemy import select
from sqlalchemy.exc import DataError, IntegrityError
from sqlalchemy.orm import Session

from app.core.problems import ProblemError
from app.db.models import (
    AdmissionRecord,
    AdmissionSystem,
    College,
    Course,
    DataConflict,
    DataSource,
    Examination,
    SourceDocument,
    User,
    VerificationLog,
)
from app.db.models.enums import (
    ConflictStatus,
    ExtractionMethod,
    MetricType,
    SourceDocumentStatus,
    SourceType,
    VerificationAction,
    VerificationStatus,
)
from app.research.imports.hashing import (
    AdmissionRecordKey,
    canonical_decimal,
    content_hash,
    natural_key_hash,
)
from app.research.imports.reader import read_table
from app.research.imports.source_registry import (
    longest_matching_domain,
    normalize_host,
    source_url_host,
)
from app.schemas.imports import ImportReport, RowError
from app.services.audit import json_safe, record_admin_action

MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_ROWS = 5000
MIN_YEAR = 2000

# Column limits: admission_records.opening/closing_value are Numeric(14, 4),
# seat_count is a 32-bit Integer and source_documents.mime_type is String(128).
MEASURED_DECIMAL_PLACES = 4
MAX_MEASURED_VALUE = Decimal("9999999999.9999")
MAX_SEAT_COUNT = 2_147_483_647
MAX_MIME_TYPE_LENGTH = 128
FALLBACK_MIME_TYPE = "application/octet-stream"

REQUIRED_COLUMNS = (
    "source_url",
    "source_type",
    "year",
    "admission_system",
    "examination",
    "college",
    "course",
    "round_code",
    "quota_code",
    "category_code",
    "metric_type",
    "closing_value",
)
OPTIONAL_COLUMNS = (
    "opening_value",
    "seat_count",
    "round_raw_label",
    "quota_raw_label",
    "category_raw_label",
    "source_page",
    "source_table_reference",
    "confidence",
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
class _RecordSnapshot:
    """The comparable parts of an existing admission record."""

    id: uuid.UUID | None
    content_hash: str
    source_document_id: uuid.UUID | None
    opening_value: Decimal | None
    closing_value: Decimal | None
    seat_count: int | None


@dataclass(frozen=True)
class _ParsedRow:
    """A validated row, resolved to database ids."""

    key: AdmissionRecordKey
    admission_system_id: uuid.UUID
    examination_id: uuid.UUID
    college_id: uuid.UUID
    course_id: uuid.UUID
    metric_type: MetricType
    examination_year: int
    round_code: str
    round_raw_label: str | None
    quota_code: str
    quota_raw_label: str
    category_code: str
    category_raw_label: str
    opening_value: Decimal | None
    closing_value: Decimal | None
    seat_count: int | None
    confidence: Decimal | None
    source_url: str
    source_page: str | None
    source_table_reference: str | None
    data_source_id: uuid.UUID


class _Lookups:
    """Per-import caches for reference rows referenced by every data row."""

    def __init__(self, db: Session) -> None:
        self._db = db
        self._systems: dict[str, AdmissionSystem | None] = {}
        self._examinations: dict[tuple[uuid.UUID, str], Examination | None] = {}
        self._colleges: dict[str, College | None] = {}
        self._courses: dict[tuple[uuid.UUID, str], Course | None] = {}
        # The registry is small: load it once, then match every host in memory.
        self._registry: dict[str, DataSource] | None = None
        self._data_sources: dict[str, DataSource | None] = {}

    def admission_system(self, code: str) -> AdmissionSystem | None:
        if code not in self._systems:
            self._systems[code] = self._db.execute(
                select(AdmissionSystem).where(AdmissionSystem.code == code)
            ).scalar_one_or_none()
        return self._systems[code]

    def examination(self, system_id: uuid.UUID, code: str) -> Examination | None:
        cache_key = (system_id, code)
        if cache_key not in self._examinations:
            self._examinations[cache_key] = self._db.execute(
                select(Examination).where(
                    Examination.admission_system_id == system_id,
                    Examination.code == code,
                )
            ).scalar_one_or_none()
        return self._examinations[cache_key]

    def college(self, code: str) -> College | None:
        if code not in self._colleges:
            self._colleges[code] = self._db.execute(
                select(College).where(College.code == code)
            ).scalar_one_or_none()
        return self._colleges[code]

    def course(self, college_id: uuid.UUID, code: str) -> Course | None:
        cache_key = (college_id, code)
        if cache_key not in self._courses:
            self._courses[cache_key] = self._db.execute(
                select(Course).where(Course.college_id == college_id, Course.code == code)
            ).scalar_one_or_none()
        return self._courses[cache_key]

    def _registry_by_domain(self) -> dict[str, DataSource]:
        """Every registered data source, keyed by its normalized domain.

        Loaded once per import. Domains are unique in the database but only
        case-sensitively, so a case-only duplicate would normalize to the same
        key; the lowest id wins deterministically.
        """
        if self._registry is None:
            registry: dict[str, DataSource] = {}
            sources = self._db.execute(select(DataSource).order_by(DataSource.id)).scalars()
            for source in sources:
                registry.setdefault(normalize_host(source.domain), source)
            self._registry = registry
        return self._registry

    def data_source(self, host: str) -> DataSource | None:
        """The registered source whose domain is the longest match for ``host``."""
        if host not in self._data_sources:
            registry = self._registry_by_domain()
            domain = longest_matching_domain(host, registry)
            self._data_sources[host] = None if domain is None else registry[domain]
        return self._data_sources[host]


def _cell_text(row: Mapping[str, Any], column: str) -> str:
    value = row.get(column)
    if value is None:
        return ""
    return str(value).strip()


def _empty_cell(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _parse_int(value: Any) -> int:
    """Parse an integer from a CSV string or a spreadsheet number."""
    if isinstance(value, bool):
        raise ValueError("boolean is not an integer")
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if not value.is_integer():
            raise ValueError("not integral")
        return int(value)
    text = str(value).strip()
    if not text:
        raise ValueError("empty")
    try:
        return int(text)
    except ValueError:
        number = float(text)
        if not number.is_integer():
            raise
        return int(number)


def _parse_decimal(value: Any) -> Decimal | None:
    """Parse a finite decimal from a CSV string or a spreadsheet number."""
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError("boolean is not a number")
    text = str(value).strip()
    if not text:
        return None
    number = Decimal(text)
    if not number.is_finite():
        raise ValueError("non-finite")
    return number


def _quantise_decimal(
    value: Decimal | None, *, column: str, places: int, maximum: Decimal
) -> Decimal | None:
    """Round to the column's scale and reject values the column cannot hold."""
    if value is None:
        return None
    if abs(value) > maximum:
        raise RowFailure("value_out_of_range", f"{column} must be between 0 and {maximum}.")
    try:
        return value.quantize(Decimal(1).scaleb(-places))
    except InvalidOperation:
        raise RowFailure(
            "value_out_of_range", f"{column} must be between 0 and {maximum}."
        ) from None


def _reject_nul_characters(row: Mapping[str, Any]) -> None:
    """PostgreSQL text columns and JSONB cannot store NUL; reject the row early."""
    for column, value in row.items():
        if isinstance(column, str) and "\x00" in column:
            raise RowFailure("invalid_character", "A column name contains a NUL character.")
        if isinstance(value, str) and "\x00" in value:
            raise RowFailure("invalid_character", f"{column} contains a NUL character.")


def _require_code(row: Mapping[str, Any], column: str) -> str:
    value = _cell_text(row, column)
    if not value:
        raise RowFailure("missing_required_value", f"{column} is required.")
    if len(value) > 64:
        raise RowFailure("value_too_long", f"{column} must be at most 64 characters.")
    return value


def _optional_text(row: Mapping[str, Any], column: str, *, max_length: int) -> str | None:
    value = _cell_text(row, column)
    if not value:
        return None
    if len(value) > max_length:
        raise RowFailure("value_too_long", f"{column} must be at most {max_length} characters.")
    return value


def _raw_label(row: Mapping[str, Any], column: str, code: str) -> str:
    label = _optional_text(row, column, max_length=255)
    return label if label is not None else code


def _validate_row(row: Mapping[str, Any], *, lookups: _Lookups, max_year: int) -> _ParsedRow:
    _reject_nul_characters(row)
    source_url = _cell_text(row, "source_url")
    if not source_url:
        raise RowFailure("source_url_required", "source_url is required.")
    parsed_url = urlparse(source_url)
    if parsed_url.scheme not in ("http", "https") or not parsed_url.netloc:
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

    data_source = lookups.data_source(host)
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

    try:
        year = _parse_int(row.get("year"))
    except (ValueError, OverflowError):
        raise RowFailure("year_invalid", "year must be an integer.") from None
    if not MIN_YEAR <= year <= max_year:
        raise RowFailure("year_out_of_range", f"year must be between {MIN_YEAR} and {max_year}.")

    system_code = _cell_text(row, "admission_system")
    if not system_code:
        raise RowFailure("admission_system_required", "admission_system is required.")
    system = lookups.admission_system(system_code)
    if system is None:
        raise RowFailure(
            "admission_system_unknown", f"Admission system '{system_code}' does not exist."
        )

    examination_code = _cell_text(row, "examination")
    if not examination_code:
        raise RowFailure("examination_required", "examination is required.")
    examination = lookups.examination(system.id, examination_code)
    if examination is None:
        raise RowFailure(
            "examination_unknown",
            f"Examination '{examination_code}' does not exist for '{system_code}'.",
        )

    college_code = _cell_text(row, "college")
    college = lookups.college(college_code) if college_code else None
    if college is None:
        raise RowFailure("college_unknown", f"College '{college_code}' does not exist.")
    course_code = _cell_text(row, "course")
    course = lookups.course(college.id, course_code) if course_code else None
    if course is None:
        raise RowFailure(
            "course_unknown", f"Course '{course_code}' does not exist for college '{college_code}'."
        )

    metric_text = _cell_text(row, "metric_type")
    try:
        metric_type = MetricType(metric_text)
    except ValueError:
        allowed = ", ".join(member.value for member in MetricType)
        raise RowFailure("metric_type_invalid", f"metric_type must be one of: {allowed}.") from None

    round_code = _require_code(row, "round_code")
    quota_code = _require_code(row, "quota_code")
    category_code = _require_code(row, "category_code")

    try:
        opening_value = _parse_decimal(row.get("opening_value"))
        closing_value = _parse_decimal(row.get("closing_value"))
    except (InvalidOperation, ValueError):
        raise RowFailure(
            "value_invalid", "opening_value and closing_value must be finite numbers."
        ) from None
    if (opening_value is not None and opening_value < 0) or (
        closing_value is not None and closing_value < 0
    ):
        raise RowFailure("value_invalid", "opening_value and closing_value must be >= 0.")
    if opening_value is None and closing_value is None:
        raise RowFailure(
            "measured_value_required",
            "At least one of opening_value or closing_value is required.",
        )
    opening_value = _quantise_decimal(
        opening_value,
        column="opening_value",
        places=MEASURED_DECIMAL_PLACES,
        maximum=MAX_MEASURED_VALUE,
    )
    closing_value = _quantise_decimal(
        closing_value,
        column="closing_value",
        places=MEASURED_DECIMAL_PLACES,
        maximum=MAX_MEASURED_VALUE,
    )

    seat_count: int | None = None
    if not _empty_cell(row.get("seat_count")):
        try:
            seat_count = _parse_int(row.get("seat_count"))
        except (ValueError, OverflowError):
            raise RowFailure("seat_count_invalid", "seat_count must be an integer >= 0.") from None
        if seat_count < 0 or seat_count > MAX_SEAT_COUNT:
            raise RowFailure(
                "seat_count_invalid",
                f"seat_count must be an integer between 0 and {MAX_SEAT_COUNT}.",
            )

    confidence: Decimal | None = None
    if not _empty_cell(row.get("confidence")):
        try:
            confidence = _parse_decimal(row.get("confidence"))
        except (InvalidOperation, ValueError):
            raise RowFailure(
                "confidence_invalid", "confidence must be a number between 0 and 1."
            ) from None
        if confidence is None or confidence < 0 or confidence > 1:
            raise RowFailure("confidence_invalid", "confidence must be a number between 0 and 1.")
        confidence = _quantise_decimal(
            confidence, column="confidence", places=4, maximum=Decimal(1)
        )

    key = AdmissionRecordKey(
        admission_system=system.code,
        examination=examination.code,
        examination_year=year,
        round_code=round_code,
        quota_code=quota_code,
        category_code=category_code,
        college=college.code,
        course=course.code,
        metric_type=metric_type.value,
    )
    return _ParsedRow(
        key=key,
        admission_system_id=system.id,
        examination_id=examination.id,
        college_id=college.id,
        course_id=course.id,
        metric_type=metric_type,
        examination_year=year,
        round_code=round_code,
        round_raw_label=_optional_text(row, "round_raw_label", max_length=255),
        quota_code=quota_code,
        quota_raw_label=_raw_label(row, "quota_raw_label", quota_code),
        category_code=category_code,
        category_raw_label=_raw_label(row, "category_raw_label", category_code),
        opening_value=opening_value,
        closing_value=closing_value,
        seat_count=seat_count,
        confidence=confidence,
        source_url=source_url,
        source_page=_optional_text(row, "source_page", max_length=64),
        source_table_reference=_optional_text(row, "source_table_reference", max_length=255),
        data_source_id=data_source.id,
    )


def _snapshots_for(db: Session, natural_key: str) -> list[_RecordSnapshot]:
    rows = db.execute(
        select(
            AdmissionRecord.id,
            AdmissionRecord.content_hash,
            AdmissionRecord.source_document_id,
            AdmissionRecord.opening_value,
            AdmissionRecord.closing_value,
            AdmissionRecord.seat_count,
        ).where(AdmissionRecord.natural_key_hash == natural_key)
    ).all()
    return [_RecordSnapshot(*row) for row in rows]


def _summary_value(value: Any) -> Any:
    """Render a compared value for the conflict summary, keeping decimals canonical."""
    if isinstance(value, Decimal):
        return canonical_decimal(value)
    return json_safe(value)


def _ensure_conflict(db: Session, *, new: AdmissionRecord, other: _RecordSnapshot) -> None:
    """Open one DataConflict for a record pair, unless it already exists."""
    # Only stored snapshots reach this function: a dry run never writes conflicts.
    other_id = cast(uuid.UUID, other.id)
    first, second = sorted((new.id, other_id), key=str)
    existing = db.execute(
        select(DataConflict.id).where(
            DataConflict.admission_record_id == first,
            DataConflict.conflicting_record_id == second,
        )
    ).first()
    if existing is not None:
        return
    summary: dict[str, Any] = {}
    for column in ("opening_value", "closing_value", "seat_count"):
        new_value = getattr(new, column)
        other_value = getattr(other, column)
        if new_value != other_value:
            summary[column] = {
                "new": _summary_value(new_value),
                "existing": _summary_value(other_value),
            }
    db.add(
        DataConflict(
            natural_key_hash=new.natural_key_hash,
            admission_record_id=first,
            conflicting_record_id=second,
            field_summary=summary,
            status=ConflictStatus.OPEN,
        )
    )
    db.flush()


def import_admission_records(
    db: Session,
    *,
    actor: User,
    filename: str,
    content: bytes,
    content_type: str | None,
    dry_run: bool,
) -> ImportReport:
    """Validate an upload and (unless ``dry_run``) store its admission records."""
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

    lookups = _Lookups(db)
    max_year = datetime.now(UTC).year + 1
    file_hash = hashlib.sha256(content).hexdigest()
    mime_type = (content_type or "").strip() or MIME_TYPES.get(
        Path(filename).suffix.lower(), FALLBACK_MIME_TYPE
    )
    if len(mime_type) > MAX_MIME_TYPE_LENGTH:
        mime_type = mime_type[:MAX_MIME_TYPE_LENGTH]

    # One SourceDocument per (data source, URL, content hash). Re-uploading a
    # different file for the same URL creates a new row so the provenance of
    # earlier records is never rewritten. In a dry run a missing document is
    # cached as None and never created.
    documents: dict[tuple[uuid.UUID, str], SourceDocument | None] = {}

    def resolve_document(data_source_id: uuid.UUID, url: str) -> SourceDocument | None:
        cache_key = (data_source_id, url)
        if cache_key in documents:
            return documents[cache_key]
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
        if document is None and not dry_run:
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
        documents[cache_key] = document
        return document

    errors: list[RowError] = []
    imported = duplicates = conflicts = rejected = 0
    seen: set[tuple[str, str, str]] = set()
    simulated: dict[str, list[_RecordSnapshot]] = {}

    for table_row in table.rows:
        row_number = table_row.row_number
        row = table_row.values
        try:
            parsed = _validate_row(row, lookups=lookups, max_year=max_year)
        except RowFailure as failure:
            rejected += 1
            errors.append(RowError(row=row_number, code=failure.code, message=failure.message))
            continue

        natural = natural_key_hash(parsed.key)
        measured = content_hash(
            parsed.key,
            opening_value=parsed.opening_value,
            closing_value=parsed.closing_value,
            seat_count=parsed.seat_count,
        )
        document = resolve_document(parsed.data_source_id, parsed.source_url)
        document_id = document.id if document is not None else None
        identity = (
            str(document_id)
            if document_id is not None
            else (f"new:{parsed.data_source_id}:{parsed.source_url}")
        )
        seen_key = (natural, measured, identity)
        if seen_key in seen:
            duplicates += 1
            continue
        seen.add(seen_key)

        known = _snapshots_for(db, natural)
        if dry_run:
            known += simulated.get(natural, [])
        if document_id is not None and any(
            snapshot.content_hash == measured and snapshot.source_document_id == document_id
            for snapshot in known
        ):
            duplicates += 1
            continue

        conflicting = [snapshot for snapshot in known if snapshot.content_hash != measured]

        if dry_run:
            if conflicting:
                conflicts += 1
            else:
                imported += 1
            simulated.setdefault(natural, []).append(
                _RecordSnapshot(
                    id=None,
                    content_hash=measured,
                    source_document_id=document_id,
                    opening_value=parsed.opening_value,
                    closing_value=parsed.closing_value,
                    seat_count=parsed.seat_count,
                )
            )
            continue

        if document is None:  # only a dry run can reach here, and it continues above
            rejected += 1
            errors.append(
                RowError(
                    row=row_number,
                    code="source_document_missing",
                    message="The source document for this row could not be resolved.",
                )
            )
            continue
        try:
            # One savepoint per row: a database-level rejection (value out of
            # range, constraint violation) rolls back only this row.
            with db.begin_nested():
                record = AdmissionRecord(
                    admission_system_id=parsed.admission_system_id,
                    examination_id=parsed.examination_id,
                    examination_year=parsed.examination_year,
                    college_id=parsed.college_id,
                    course_id=parsed.course_id,
                    round_code=parsed.round_code,
                    round_raw_label=parsed.round_raw_label,
                    quota_code=parsed.quota_code,
                    quota_raw_label=parsed.quota_raw_label,
                    category_code=parsed.category_code,
                    category_raw_label=parsed.category_raw_label,
                    metric_type=parsed.metric_type,
                    opening_value=parsed.opening_value,
                    closing_value=parsed.closing_value,
                    seat_count=parsed.seat_count,
                    source_document_id=document.id,
                    source_page=parsed.source_page,
                    source_table_reference=parsed.source_table_reference,
                    extraction_method=ExtractionMethod.MANUAL,
                    confidence=parsed.confidence,
                    verification_status=VerificationStatus.PENDING_REVIEW,
                    natural_key_hash=natural,
                    content_hash=measured,
                    raw_row=json_safe(dict(row)),
                )
                db.add(record)
                db.flush()
                db.add(
                    VerificationLog(
                        source_document_id=document.id,
                        admission_record_id=record.id,
                        actor_id=actor.id,
                        action=VerificationAction.IMPORT,
                        previous_status=None,
                        new_status=VerificationStatus.PENDING_REVIEW,
                        details={
                            "row": row_number,
                            "file_name": filename,
                            "batch_id": str(batch_id),
                            "natural_key_hash": natural,
                            "content_hash": measured,
                        },
                    )
                )
                if conflicting:
                    for snapshot in conflicting:
                        _ensure_conflict(db, new=record, other=snapshot)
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
        if conflicting:
            conflicts += 1
        else:
            imported += 1

    rows_total = len(table.rows)
    if not dry_run:
        record_admin_action(
            db,
            actor=actor,
            action="admission_records.imported",
            entity_type="admission_record_import",
            entity_id=batch_id,
            summary=(
                f"Imported admission records from '{filename}': {imported} imported, "
                f"{duplicates} duplicate(s), {conflicts} conflict(s), {rejected} rejected."
            ),
            after_state={
                "batch_id": str(batch_id),
                "file_name": filename,
                "file_sha256": file_hash,
                "rows_total": rows_total,
                "imported": imported,
                "duplicates": duplicates,
                "conflicts": conflicts,
                "rejected": rejected,
                "errors": [{"row": error.row, "code": error.code} for error in errors],
            },
        )
    return ImportReport(
        batch_id=batch_id,
        dry_run=dry_run,
        rows_total=rows_total,
        imported=imported,
        duplicates=duplicates,
        conflicts=conflicts,
        rejected=rejected,
        errors=errors,
    )
