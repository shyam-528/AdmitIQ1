"""CSV/XLSX admission-record importer: happy paths, rejections, dedupe and audit."""

from __future__ import annotations

import csv
import hashlib
import io
import zipfile
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import (
    AdminAuditLog,
    AdmissionRecord,
    DataConflict,
    DataSource,
    SourceDocument,
    VerificationLog,
)
from app.db.models.enums import (
    ConflictStatus,
    ExtractionMethod,
    SourceDocumentStatus,
    SourceType,
    VerificationAction,
    VerificationStatus,
)
from app.research.imports.service import REQUIRED_COLUMNS
from tests.factories import DataFactory

API = "/api/v1/admin/imports/admission-records"
DOMAIN = "imports.example.test"
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@dataclass(frozen=True)
class ImportContext:
    system_code: str
    examination_code: str
    college_code: str
    course_code: str
    domain: str


@pytest.fixture
def import_context(factory: DataFactory) -> ImportContext:
    """Synthetic reference rows every import needs."""
    system = factory.admission_system(code="TEST-SYS")
    factory.examination(system, code="TEST-EXAM")
    college = factory.college(code="TEST-COL")
    factory.course(college, code="TEST-CRS")
    factory.data_source(domain=DOMAIN)
    return ImportContext(
        system_code="TEST-SYS",
        examination_code="TEST-EXAM",
        college_code="TEST-COL",
        course_code="TEST-CRS",
        domain=DOMAIN,
    )


def _row(context: ImportContext, **overrides: str) -> dict[str, str]:
    row = {
        "source_url": f"https://{context.domain}/official/cutoffs.csv",
        "source_type": "official_authority",
        "year": "2025",
        "admission_system": context.system_code,
        "examination": context.examination_code,
        "college": context.college_code,
        "course": context.course_code,
        "round_code": "R1",
        "quota_code": "GQ",
        "category_code": "GEN",
        "metric_type": "TNEA_CUTOFF_MARK",
        "closing_value": "150.5",
    }
    row.update(overrides)
    return row


def _csv_bytes(rows: list[dict[str, str]], headers: list[str] | None = None) -> bytes:
    buffer = io.StringIO()
    writer = csv.DictWriter(
        buffer,
        fieldnames=(
            headers
            if headers is not None
            else list(dict.fromkeys(key for row in rows for key in row))
        ),
        extrasaction="ignore",
    )
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue().encode("utf-8")


def _xlsx_bytes(headers: list[str], rows: list[list[Any]]) -> bytes:
    workbook = Workbook()
    worksheet = workbook.active
    assert worksheet is not None
    worksheet.append(headers)
    for row in rows:
        worksheet.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    workbook.close()
    return buffer.getvalue()


def _post(
    client: TestClient,
    content: bytes,
    headers: dict[str, str],
    *,
    filename: str = "cutoffs.csv",
    dry_run: bool = False,
) -> Any:
    suffix = Path(filename).suffix
    content_type = XLSX_MIME if suffix == ".xlsx" else "text/csv"
    return client.post(
        API,
        files={"file": (filename, content, content_type)},
        data={"dry_run": "true"} if dry_run else None,
        headers=headers,
    )


def _count(db: Session, model: type[Any]) -> int:
    return db.execute(select(func.count()).select_from(model)).scalar_one()


def test_csv_happy_path_imports_pending_records(
    client: TestClient,
    db_session: Session,
    admin_headers: dict[str, str],
    import_context: ImportContext,
) -> None:
    rows = [
        _row(import_context, round_code="R1", closing_value="150.5"),
        _row(
            import_context,
            round_code="R2",
            opening_value="160.0",
            closing_value="140.0",
            seat_count="10",
            confidence="0.9",
        ),
    ]
    content = _csv_bytes(rows)

    response = _post(client, content, admin_headers)

    assert response.status_code == 200, response.text
    report = response.json()
    assert report["dry_run"] is False
    assert report["rows_total"] == 2
    assert report["imported"] == 2, report["errors"]
    assert report["duplicates"] == report["conflicts"] == report["rejected"] == 0
    assert report["errors"] == []
    assert report["batch_id"]

    records = (
        db_session.execute(select(AdmissionRecord).order_by(AdmissionRecord.created_at))
        .scalars()
        .all()
    )
    assert len(records) == 2
    for record in records:
        assert record.verification_status is VerificationStatus.PENDING_REVIEW
        assert record.extraction_method is ExtractionMethod.MANUAL
        assert record.verified_by_id is None
        assert record.verified_at is None
        assert len(record.natural_key_hash) == 64
        assert len(record.content_hash) == 64
    assert records[0].opening_value is None
    assert records[0].closing_value == Decimal("150.5000")
    assert records[0].raw_row["closing_value"] == "150.5"
    assert records[1].seat_count == 10

    document = db_session.execute(select(SourceDocument)).scalar_one()
    assert document.url == rows[0]["source_url"]
    assert document.status is SourceDocumentStatus.PENDING
    assert document.title == "cutoffs.csv"
    assert document.mime_type == "text/csv"
    assert document.content_hash == hashlib.sha256(content).hexdigest()
    assert document.storage_key is None

    logs = db_session.execute(select(VerificationLog)).scalars().all()
    assert len(logs) == 2
    for log in logs:
        assert log.action is VerificationAction.IMPORT
        assert log.previous_status is None
        assert log.new_status is VerificationStatus.PENDING_REVIEW
        assert log.source_document_id == document.id
        assert log.admission_record_id is not None
        assert log.actor_id is not None
        assert log.details["batch_id"] == report["batch_id"]
        assert log.details["file_name"] == "cutoffs.csv"
        assert log.details["row"] in (2, 3)
        assert len(log.details["natural_key_hash"]) == 64
        assert len(log.details["content_hash"]) == 64
    assert {log.details["row"] for log in logs} == {2, 3}

    audit = db_session.execute(
        select(AdminAuditLog).where(AdminAuditLog.action == "admission_records.imported")
    ).scalar_one()
    assert audit.actor_id is not None
    assert audit.entity_id is not None
    assert str(audit.entity_id) == report["batch_id"]
    assert audit.request_id
    assert audit.after_state is not None
    assert audit.after_state["imported"] == 2
    assert audit.after_state["rows_total"] == 2
    assert audit.after_state["errors"] == []


def test_xlsx_happy_path(
    client: TestClient,
    db_session: Session,
    admin_headers: dict[str, str],
    import_context: ImportContext,
) -> None:
    row = _row(import_context)
    headers = list(row)
    values: list[object] = [row[header] for header in headers]
    values[headers.index("year")] = 2025
    values[headers.index("closing_value")] = 150.5
    content = _xlsx_bytes(headers, [values])

    response = _post(client, content, admin_headers, filename="cutoffs.xlsx")

    assert response.status_code == 200, response.text
    report = response.json()
    assert report["rows_total"] == 1
    assert report["imported"] == 1
    assert report["errors"] == []

    record = db_session.execute(select(AdmissionRecord)).scalar_one()
    assert record.examination_year == 2025
    assert record.closing_value == Decimal("150.5")

    document = db_session.execute(select(SourceDocument)).scalar_one()
    assert document.mime_type == XLSX_MIME
    assert document.title == "cutoffs.xlsx"


def test_rejected_rows_report_each_reason_and_keep_the_valid_row(
    client: TestClient,
    db_session: Session,
    factory: DataFactory,
    admin_headers: dict[str, str],
    import_context: ImportContext,
) -> None:
    other_college = factory.college(code="TEST-OTHER-COL")
    factory.course(other_college, code="TEST-OTHER-CRS")
    cases = [
        (_row(import_context, source_url=""), "source_url_required"),
        (_row(import_context, source_url="not-a-url"), "source_url_invalid"),
        (_row(import_context, source_type=""), "source_type_required"),
        (_row(import_context, source_type="bogus"), "source_type_invalid"),
        (
            _row(import_context, source_url="https://unregistered.example.org/a.csv"),
            "source_domain_unregistered",
        ),
        (_row(import_context, source_type="institution"), "source_type_mismatch"),
        (_row(import_context, year=""), "year_invalid"),
        (_row(import_context, year="1800"), "year_out_of_range"),
        (_row(import_context, admission_system="NOPE"), "admission_system_unknown"),
        (_row(import_context, examination="NOPE"), "examination_unknown"),
        (_row(import_context, college="NOPE"), "college_unknown"),
        (_row(import_context, course="TEST-OTHER-CRS"), "course_unknown"),
        (_row(import_context, metric_type="NOPE"), "metric_type_invalid"),
        (_row(import_context, round_code=""), "missing_required_value"),
        (
            _row(import_context, opening_value="", closing_value=""),
            "measured_value_required",
        ),
        (_row(import_context, closing_value="-1"), "value_invalid"),
        (_row(import_context, closing_value="abc"), "value_invalid"),
        (_row(import_context, seat_count="-2"), "seat_count_invalid"),
        (_row(import_context, confidence="1.5"), "confidence_invalid"),
    ]
    rows = [case[0] for case in cases] + [_row(import_context, round_code="R9")]

    response = _post(client, _csv_bytes(rows), admin_headers)

    assert response.status_code == 200, response.text
    report = response.json()
    assert report["rows_total"] == len(rows)
    assert [error["code"] for error in report["errors"]] == [case[1] for case in cases]
    assert report["rejected"] == len(cases)
    assert report["imported"] == 1
    assert report["duplicates"] == 0
    assert report["conflicts"] == 0
    assert [error["row"] for error in report["errors"]] == list(range(2, len(cases) + 2))
    assert [error["code"] for error in report["errors"]] == [case[1] for case in cases]
    assert all(error["message"] for error in report["errors"])

    records = db_session.execute(select(AdmissionRecord)).scalars().all()
    assert len(records) == 1
    assert records[0].round_code == "R9"


def test_duplicate_reimport_is_skipped(
    client: TestClient,
    db_session: Session,
    admin_headers: dict[str, str],
    import_context: ImportContext,
) -> None:
    content = _csv_bytes([_row(import_context)])
    first = _post(client, content, admin_headers)
    assert first.json()["imported"] == 1

    second = _post(client, content, admin_headers)

    assert second.status_code == 200
    report = second.json()
    assert report["imported"] == 0
    assert report["duplicates"] == 1
    assert report["conflicts"] == 0
    assert report["rejected"] == 0
    assert report["batch_id"] != first.json()["batch_id"]
    assert _count(db_session, AdmissionRecord) == 1
    assert _count(db_session, SourceDocument) == 1
    assert _count(db_session, VerificationLog) == 1


def test_conflicting_values_keep_both_records_and_open_a_conflict(
    client: TestClient,
    db_session: Session,
    admin_headers: dict[str, str],
    import_context: ImportContext,
) -> None:
    first = _post(client, _csv_bytes([_row(import_context, closing_value="150.5")]), admin_headers)
    assert first.json()["imported"] == 1

    second = _post(client, _csv_bytes([_row(import_context, closing_value="160.0")]), admin_headers)

    assert second.status_code == 200
    report = second.json()
    assert report["imported"] == 0
    assert report["conflicts"] == 1
    assert report["duplicates"] == 0

    records = db_session.execute(select(AdmissionRecord)).scalars().all()
    assert len(records) == 2
    assert {record.natural_key_hash for record in records} == {records[0].natural_key_hash}
    assert len({record.content_hash for record in records}) == 2
    assert all(
        record.verification_status is VerificationStatus.PENDING_REVIEW for record in records
    )

    conflict = db_session.execute(select(DataConflict)).scalar_one()
    assert conflict.status is ConflictStatus.OPEN
    assert conflict.natural_key_hash == records[0].natural_key_hash
    assert {conflict.admission_record_id, conflict.conflicting_record_id} == {
        records[0].id,
        records[1].id,
    }
    assert conflict.field_summary["closing_value"] == {"new": "160", "existing": "150.5"}

    # Re-importing the same file is a duplicate, not another conflict.
    third = _post(client, _csv_bytes([_row(import_context, closing_value="160.0")]), admin_headers)
    assert third.json()["duplicates"] == 1
    assert third.json()["conflicts"] == 0
    assert _count(db_session, DataConflict) == 1


def test_dry_run_writes_nothing(
    client: TestClient,
    db_session: Session,
    admin_headers: dict[str, str],
    import_context: ImportContext,
) -> None:
    first = _post(client, _csv_bytes([_row(import_context, closing_value="150.5")]), admin_headers)
    assert first.json()["imported"] == 1
    tracked = (AdmissionRecord, SourceDocument, VerificationLog, DataConflict, AdminAuditLog)
    before = {model: _count(db_session, model) for model in tracked}

    response = _post(
        client,
        _csv_bytes(
            [
                _row(import_context, closing_value="160.0"),
                _row(
                    import_context,
                    round_code="R2",
                    source_url=f"https://{import_context.domain}/official/other.csv",
                ),
                _row(import_context, round_code="R3", college="NOPE"),
            ]
        ),
        admin_headers,
        dry_run=True,
    )

    assert response.status_code == 200, response.text
    report = response.json()
    assert report["dry_run"] is True
    assert report["rows_total"] == 3
    assert report["conflicts"] == 1
    assert report["imported"] == 1
    assert report["rejected"] == 1
    assert report["duplicates"] == 0

    after = {model: _count(db_session, model) for model in tracked}
    assert after == before


def test_import_requires_admin(
    client: TestClient,
    student_headers: dict[str, str],
    reviewer_headers: dict[str, str],
    import_context: ImportContext,
) -> None:
    content = _csv_bytes([_row(import_context)])

    assert _post(client, content, {}).status_code == 401
    assert _post(client, content, student_headers).status_code == 403
    assert _post(client, content, reviewer_headers).status_code == 403


@pytest.mark.parametrize("filename", ["cutoffs.xls", "cutoffs.txt", "cutoffs.json"])
def test_unsupported_extension_is_a_422_problem(
    client: TestClient,
    admin_headers: dict[str, str],
    import_context: ImportContext,
    filename: str,
) -> None:
    response = _post(client, _csv_bytes([_row(import_context)]), admin_headers, filename=filename)

    assert response.status_code == 422
    assert response.headers["content-type"].startswith("application/problem+json")
    body = response.json()
    assert body["type"] == "urn:admitiq:problem:unsupported-file-type"
    assert body["status"] == 422


def test_missing_headers_lists_every_missing_column(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    content = _csv_bytes(
        [{"source_url": "https://imports.example.test/a.csv"}], headers=["source_url"]
    )

    response = _post(client, content, admin_headers)

    assert response.status_code == 422
    body = response.json()
    assert body["type"] == "urn:admitiq:problem:missing-columns"
    assert body["missing_columns"] == [
        column for column in REQUIRED_COLUMNS if column != "source_url"
    ]
    assert all(column in body["detail"] for column in body["missing_columns"])


def test_unreadable_xlsx_is_a_422_problem(
    client: TestClient, admin_headers: dict[str, str]
) -> None:
    response = _post(client, b"not a workbook", admin_headers, filename="cutoffs.xlsx")

    assert response.status_code == 422
    assert response.json()["type"] == "urn:admitiq:problem:invalid-file"


def test_corrupt_xlsx_sheet_is_a_422_problem(
    client: TestClient,
    admin_headers: dict[str, str],
    import_context: ImportContext,
) -> None:
    row = _row(import_context)
    headers = list(row)
    content = _xlsx_bytes(headers, [[row[header] for header in headers]])
    # Keep the archive readable at load time but break a worksheet cell: the
    # failure then surfaces while streaming rows in read-only mode.
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        files = {name: archive.read(name) for name in archive.namelist()}
    sheet = next(name for name in files if name.startswith("xl/worksheets/sheet"))
    files[sheet] = files[sheet].replace(
        b"</sheetData>",
        b'<row r="999"><c r="A999" t="s"><v>999999</v></c></row></sheetData>',
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)

    response = _post(client, buffer.getvalue(), admin_headers, filename="cutoffs.xlsx")

    assert response.status_code == 422
    assert response.json()["type"] == "urn:admitiq:problem:invalid-file"


def test_file_size_limit(
    client: TestClient,
    admin_headers: dict[str, str],
    import_context: ImportContext,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.research.imports import service

    monkeypatch.setattr(service, "MAX_FILE_BYTES", 10)

    response = _post(client, _csv_bytes([_row(import_context)]), admin_headers)

    assert response.status_code == 413
    assert response.json()["type"] == "urn:admitiq:problem:file-too-large"


def test_row_limit(
    client: TestClient,
    admin_headers: dict[str, str],
    import_context: ImportContext,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.research.imports import service

    monkeypatch.setattr(service, "MAX_ROWS", 1)
    rows = [_row(import_context), _row(import_context, round_code="R2")]

    response = _post(client, _csv_bytes(rows), admin_headers)

    assert response.status_code == 422
    assert response.json()["type"] == "urn:admitiq:problem:too-many-rows"


def test_imported_records_are_admin_only_and_pending(
    client: TestClient,
    db_session: Session,
    admin_headers: dict[str, str],
    import_context: ImportContext,
) -> None:
    assert _post(client, _csv_bytes([_row(import_context)]), admin_headers).json()["imported"] == 1

    record = db_session.execute(select(AdmissionRecord)).scalar_one()
    # No public admission-record endpoint exists yet; students must never see
    # pending rows once one is added.
    assert record.verification_status is VerificationStatus.PENDING_REVIEW
    assert record.verification_status not in (
        VerificationStatus.AUTO_VERIFIED,
        VerificationStatus.APPROVED,
    )


def test_registry_source_type_comes_from_database_not_file(
    client: TestClient,
    factory: DataFactory,
    admin_headers: dict[str, str],
    import_context: ImportContext,
) -> None:
    factory.data_source(domain="secondary.example.test", source_type=SourceType.SECONDARY)
    rows = [
        _row(
            import_context,
            source_url="https://secondary.example.test/a.csv",
            source_type="secondary",
        ),
        _row(
            import_context,
            source_url="https://secondary.example.test/b.csv",
            source_type="official_authority",
        ),
    ]

    response = _post(client, _csv_bytes(rows), admin_headers)

    report = response.json()
    assert report["imported"] == 1
    assert report["rejected"] == 1
    assert report["errors"][0]["code"] == "source_type_mismatch"
    assert report["errors"][0]["row"] == 3


def test_unstorable_values_reject_only_their_rows(
    client: TestClient,
    db_session: Session,
    admin_headers: dict[str, str],
    import_context: ImportContext,
) -> None:
    rows = [
        _row(import_context, round_code="R1"),
        _row(import_context, round_code="R2", closing_value="10000000000"),
        _row(import_context, round_code="R3", round_raw_label="bad\u0000label"),
        _row(import_context, round_code="R4", seat_count="2147483648"),
        _row(import_context, round_code="R5"),
    ]

    response = _post(client, _csv_bytes(rows), admin_headers)

    assert response.status_code == 200, response.text
    report = response.json()
    assert report["imported"] == 2
    assert report["rejected"] == 3
    assert [error["code"] for error in report["errors"]] == [
        "value_out_of_range",
        "invalid_character",
        "seat_count_invalid",
    ]
    assert [error["row"] for error in report["errors"]] == [3, 4, 5]
    assert _count(db_session, AdmissionRecord) == 2


def test_database_failure_rejects_only_that_row(
    client: TestClient,
    db_session: Session,
    admin_headers: dict[str, str],
    import_context: ImportContext,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from sqlalchemy.exc import IntegrityError

    from app.research.imports import service

    seeded = _post(client, _csv_bytes([_row(import_context, closing_value="150.5")]), admin_headers)
    assert seeded.json()["imported"] == 1

    def exploding_conflict(db: Session, *, new: object, other: object) -> None:
        raise IntegrityError("simulated", {}, Exception("simulated constraint violation"))

    monkeypatch.setattr(service, "_ensure_conflict", exploding_conflict)

    response = _post(
        client,
        _csv_bytes(
            [
                _row(import_context, closing_value="160.0"),
                _row(import_context, round_code="R2"),
            ]
        ),
        admin_headers,
    )

    assert response.status_code == 200, response.text
    report = response.json()
    assert report["rejected"] == 1
    assert report["imported"] == 1
    assert report["errors"][0]["code"] == "database_rejected"
    assert report["errors"][0]["row"] == 2
    # The failed row was rolled back to its savepoint; the good row persisted.
    assert _count(db_session, AdmissionRecord) == 2


def test_inactive_data_source_is_rejected(
    client: TestClient,
    db_session: Session,
    admin_headers: dict[str, str],
    import_context: ImportContext,
) -> None:
    source = db_session.execute(
        select(DataSource).where(DataSource.domain == import_context.domain)
    ).scalar_one()
    source.is_active = False
    db_session.flush()

    response = _post(client, _csv_bytes([_row(import_context)]), admin_headers)

    report = response.json()
    assert report["rejected"] == 1
    assert report["errors"][0]["code"] == "source_inactive"
    assert _count(db_session, AdmissionRecord) == 0


def test_reupload_with_changed_content_creates_a_new_source_document(
    client: TestClient,
    db_session: Session,
    admin_headers: dict[str, str],
    import_context: ImportContext,
) -> None:
    content_a = _csv_bytes([_row(import_context, closing_value="150.5")])
    content_b = _csv_bytes([_row(import_context, closing_value="160.0")])

    first = _post(client, content_a, admin_headers)
    assert first.json()["imported"] == 1
    second = _post(client, content_b, admin_headers)
    assert second.json()["conflicts"] == 1

    documents = db_session.execute(select(SourceDocument)).scalars().all()
    assert len(documents) == 2
    assert {document.content_hash for document in documents} == {
        hashlib.sha256(content_a).hexdigest(),
        hashlib.sha256(content_b).hexdigest(),
    }
    assert len({document.url for document in documents}) == 1


def test_blank_rows_do_not_shift_reported_row_numbers(
    client: TestClient,
    admin_headers: dict[str, str],
    import_context: ImportContext,
) -> None:
    good = _row(import_context)
    bad = _row(import_context, round_code="R2", college="NOPE")
    headers = list(good)
    lines = [
        ",".join(headers),
        ",".join(str(good[header]) for header in headers),
        "",
        ",".join(str(bad[header]) for header in headers),
    ]

    response = _post(client, ("\n".join(lines) + "\n").encode("utf-8"), admin_headers)

    report = response.json()
    assert report["rows_total"] == 2
    assert report["errors"][0]["row"] == 4  # header=1, good=2, blank=3, bad=4


def test_xlsx_row_limit_is_enforced_while_streaming(
    client: TestClient,
    admin_headers: dict[str, str],
    import_context: ImportContext,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.research.imports import service

    monkeypatch.setattr(service, "MAX_ROWS", 2)
    row = _row(import_context)
    headers = list(row)
    values = [row[header] for header in headers]
    content = _xlsx_bytes(headers, [values, values, values])

    response = _post(client, content, admin_headers, filename="cutoffs.xlsx")

    assert response.status_code == 422
    assert response.json()["type"] == "urn:admitiq:problem:too-many-rows"


def test_xlsx_decompressed_size_is_bounded(
    client: TestClient,
    admin_headers: dict[str, str],
    import_context: ImportContext,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.research.imports import reader

    monkeypatch.setattr(reader, "MAX_XLSX_DECOMPRESSED_BYTES", 10)
    row = _row(import_context)
    headers = list(row)
    content = _xlsx_bytes(headers, [[row[header] for header in headers]])

    response = _post(client, content, admin_headers, filename="cutoffs.xlsx")

    assert response.status_code == 422
    assert response.json()["type"] == "urn:admitiq:problem:invalid-file"
